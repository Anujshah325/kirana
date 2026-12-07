"""Turns (labelled sample, model output) into numbers.

score_<feature>(sample, out) returns:
  metrics: per-sample 0/1 (or 0-1) values, averaged in the report
  counts:  tallies that are summed across samples (micro-averages)
  detail:  short expected-vs-got text for the failure list
`out` is None when the model call failed (every metric then scores 0)."""
from evals import metrics as m


def _result(metrics, counts=None, detail=""):
    return {"metrics": metrics, "counts": counts or {}, "detail": detail}


# ---------- speech to text ----------

def score_stt(sample, out):
    """WER/CER against the reference transcript. If the model wrote
    Devanagari the Devanagari reference is used, otherwise the Roman one,
    so a script difference is not counted as a word error."""
    if out is None:
        return _result({"wer_ok": 0.0}, {"fail": 1})
    hyp = out["transcript"]
    ref = sample.get("transcript_devanagari") if m.has_devanagari(hyp) and sample.get("transcript_devanagari") \
        else sample.get("transcript") or ""
    we, wn = m.wer_counts(ref, hyp)
    ce, cn = m.cer_counts(ref, hyp)
    return _result(
        {"wer_ok": float(we == 0)},
        {"word_errors": we, "words": wn, "char_errors": ce, "chars": cn},
        f"ref: {ref}\n got: {hyp}",
    )


# ---------- voice order ----------

def score_voice_order(sample, out):
    gold = sample["items"]
    if out is None:
        return _result({"exact_order": 0.0}, {"fn": len(gold), "fail": 1})
    pred = out["items"]
    pairs = m.match_items(pred, gold)
    tp = len(pairs)
    qty_ok = sum(1 for i, j, _ in pairs if m.same_number(pred[i].get("quantity"), gold[j].get("quantity", 1)))
    fp, fn = len(pred) - tp, len(gold) - tp
    exact = fp == 0 and fn == 0 and qty_ok == tp
    fmt = lambda items, key: "; ".join(f"{(i.get('requested_name') or (m.gold_names(i) or ['?'])[0])} x{i.get('quantity', 1)}" for i in items)
    return _result(
        {"exact_order": float(exact)},
        {"tp": tp, "fp": fp, "fn": fn, "qty_ok": qty_ok},
        f"expected: {fmt(gold, 'n')}\n     got: {fmt(pred, 'r')}",
    )


# ---------- voice expense ----------

def score_voice_log(sample, out):
    if out is None:
        return _result({"amount_exact": 0.0}, {"fail": 1})
    ok = m.same_number(out["amount"], sample["amount"])
    metrics = {"amount_exact": float(ok)}
    if sample.get("category"):
        metrics["category_match"] = float(m.similarity(out["category"], sample["category"]) >= 0.8)
    return _result(metrics, detail=f"expected amount {sample['amount']}, got {out['amount']} ({out['category']})")


# ---------- voice sale ----------

def score_voice_sale(sample, out):
    if out is None:
        return _result({"phone_exact": 0.0, "amount_exact": 0.0, "name_match": 0.0}, {"fail": 1})
    gp, gn, ga = sample.get("phone"), sample.get("name"), sample.get("amount")
    phone = m.same_phone(out["counterparty_phone"], gp) if gp else not m.digits(out["counterparty_phone"])
    amount = m.same_number(out["amount"], ga) if ga is not None else out["amount"] in (None, "", 0)
    name = m.field_match(out["counterparty_name"], gn, fuzzy=0.85)[1]
    return _result(
        {"phone_exact": float(bool(phone)), "amount_exact": float(bool(amount)), "name_match": float(name)},
        detail=f"expected {gp} / {gn} / {ga}; got {out['counterparty_phone']} / {out['counterparty_name']} / {out['amount']}",
    )


# ---------- label & banner scans ----------

def _score_fields(sample, out, fields):
    if out is None:
        return _result({"all_fields_exact": 0.0}, {"fail": 1})
    metrics, wrong = {}, []
    all_ok = True
    for f in fields:
        exact, fuzzy = m.field_match(out.get(f), sample.get(f))
        metrics[f"{f}_exact"] = float(exact)
        metrics[f"{f}_fuzzy"] = float(fuzzy)
        if not fuzzy:
            all_ok = False
            wrong.append(f"{f}: expected {sample.get(f)!r}, got {out.get(f)!r}")
    metrics["all_fields_exact"] = float(all_ok)
    return metrics, wrong


def score_label(sample, out):
    r = _score_fields(sample, out, ("brand_name", "product_name", "net_weight"))
    if out is None:
        return r
    metrics, wrong = r
    return _result(metrics, detail="; ".join(wrong))


def score_banner(sample, out):
    r = _score_fields(sample, out, ("shop_name", "address", "phone_number", "gst_number"))
    if out is None:
        return r
    metrics, wrong = r
    if out.get("gst_number"):
        metrics["gstin_format_valid"] = float(m.valid_gstin(out["gst_number"]))
    return _result(metrics, detail="; ".join(wrong))


# ---------- handwritten bill ----------

def score_bill(sample, out):
    gold = sample["line_items"]
    if out is None:
        return _result({"total_exact": 0.0}, {"fn": len(gold), "fail": 1})
    pred = [{"requested_name": i["item_name"], **i} for i in out["line_items"]]
    pairs = m.match_items(pred, [{"name": g["item_name"], **g} for g in gold], threshold=0.7)
    amount_ok = sum(1 for i, j, _ in pairs if m.same_number(pred[i]["amount"], gold[j]["amount"]))
    tp = len(pairs)
    return _result(
        {"total_exact": float(m.same_number(out["total_amount"], sample["total_amount"]))},
        {"tp": tp, "fp": len(pred) - tp, "fn": len(gold) - tp, "amount_ok": amount_ok},
        f"expected total {sample['total_amount']} ({len(gold)} lines), got {out['total_amount']} ({len(pred)} lines)",
    )


SCORERS = {
    "stt": score_stt, "voice_order": score_voice_order, "voice_log": score_voice_log,
    "voice_sale": score_voice_sale, "label": score_label, "banner": score_banner, "bill": score_bill,
}

# The one number that matters most per feature (used for the failure list and tag breakdown).
MAIN_METRIC = {
    "stt": "wer_ok", "voice_order": "exact_order", "voice_log": "amount_exact", "voice_sale": "amount_exact",
    "label": "all_fields_exact", "banner": "all_fields_exact", "bill": "total_exact",
}


def aggregate(feature: str, rows: list[dict]) -> dict:
    """Averages the per-sample metrics and derives micro-averaged
    precision/recall/F1 and corpus WER/CER from the summed counts."""
    summary: dict[str, float] = {}
    scored = [r for r in rows if r["score"]]
    keys = sorted({k for r in scored for k in r["score"]["metrics"]})
    for k in keys:
        vals = [r["score"]["metrics"][k] for r in scored if k in r["score"]["metrics"]]
        summary[k] = sum(vals) / len(vals) if vals else 0.0

    total = {}
    for r in scored:
        for k, v in r["score"]["counts"].items():
            total[k] = total.get(k, 0) + v
    if "tp" in total or "fn" in total:
        tp, fp, fn = total.get("tp", 0), total.get("fp", 0), total.get("fn", 0)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        summary["item_precision"] = precision
        summary["item_recall"] = recall
        summary["item_f1"] = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        if "qty_ok" in total:
            summary["quantity_accuracy_on_matched"] = total["qty_ok"] / tp if tp else 0.0
        if "amount_ok" in total:
            summary["amount_accuracy_on_matched"] = total["amount_ok"] / tp if tp else 0.0
    if total.get("words"):
        summary["WER"] = total["word_errors"] / total["words"]
        summary["CER"] = total["char_errors"] / total["chars"] if total.get("chars") else 0.0
    return summary
