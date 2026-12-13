"""The evaluation tooling: metrics, scoring, dataset checks, sheet generator
and the runner (with a fake model, no network)."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.ai import client as ai_client
from app.core.config import settings
from evals import cache, dataset, make_sheet, report, run
from evals import metrics as m
from evals import runners
from evals.scoring import aggregate, score_bill, score_banner, score_label, score_stt, score_voice_log, \
    score_voice_order, score_voice_sale

EXAMPLES = Path(__file__).resolve().parents[1] / "evals" / "examples"


# ---------- metrics ----------

def test_wer_and_cer():
    assert m.wer_counts("two packets of sugar", "two packets of sugar") == (0, 4)
    assert m.wer_counts("two packets of sugar", "to packets sugar") == (2, 4)  # 1 substitution + 1 deletion
    assert m.cer_counts("cheeni", "chini") == (2, 6)  # e->i and one e dropped
    assert m.wer_counts("", "anything")[1] == 0


def test_text_normalisation_keeps_devanagari():
    assert m.norm_text("  Parle-G,  Biscuits! ") == "parle g biscuits"
    assert m.norm_text("चीनी, दो किलो।") == "चीनी दो किलो"
    assert m.has_devanagari("दो किलो चीनी") and not m.has_devanagari("do kilo cheeni")


def test_item_core_strips_quantities_and_units():
    assert m.item_core("2 packets of Parle-G") == "parle g"
    assert m.item_core("1 kg sugar") == "sugar"
    assert m.item_core("दो किलो चीनी") == "चीनी"


def test_item_matching_is_one_to_one_and_accepts_any_spelling():
    gold = [{"names": ["sugar", "cheeni", "चीनी"], "quantity": 1}, {"names": ["salt", "namak"], "quantity": 1}]
    pred = [{"requested_name": "Cheeni"}, {"requested_name": "namak packet"}, {"requested_name": "sugar"}]
    pairs = m.match_items(pred, gold)
    assert len(pairs) == 2  # the third prediction has no gold left to match
    assert {j for _, j, _ in pairs} == {0, 1}
    assert m.match_items([{"requested_name": "soap"}], gold) == []


def test_numbers_phones_and_fields():
    assert m.same_number("1,200", 1200.0) and not m.same_number(None, 0) and not m.same_number("abc", 1)
    assert m.same_phone("+91 98765 43210", "9876543210") and not m.same_phone("", "")
    assert m.field_match("Parle G", "Parle-G") == (True, True)
    assert m.field_match("Parle Gold", "Parle-G")[0] is False
    assert m.field_match(None, None) == (True, True)       # nothing expected, nothing returned
    assert m.field_match("something", None) == (False, False)  # invented a value
    assert m.valid_gstin("27AAPFU0939F1ZV") and not m.valid_gstin("27AAPFU0939F1")


def test_percentile():
    assert m.percentile([], 95) is None
    assert m.percentile([10, 20, 30, 40], 50) == 20
    assert m.percentile([10, 20, 30, 40], 95) == 40


# ---------- scoring ----------

GOLD_ORDER = {"items": [{"names": ["sugar", "cheeni"], "quantity": 1}, {"names": ["Parle-G"], "quantity": 2}]}


def test_voice_order_exact_and_error_cases():
    ok = score_voice_order(GOLD_ORDER, {"items": [{"requested_name": "Parle-G", "quantity": 2},
                                                 {"requested_name": "cheeni", "quantity": 1}]})
    assert ok["metrics"]["exact_order"] == 1.0

    wrong_qty = score_voice_order(GOLD_ORDER, {"items": [{"requested_name": "Parle-G", "quantity": 3},
                                                        {"requested_name": "sugar", "quantity": 1}]})
    assert wrong_qty["metrics"]["exact_order"] == 0.0 and wrong_qty["counts"]["qty_ok"] == 1

    extra = score_voice_order(GOLD_ORDER, {"items": [{"requested_name": "Parle-G", "quantity": 2},
                                                    {"requested_name": "sugar", "quantity": 1},
                                                    {"requested_name": "soap", "quantity": 1}]})
    assert extra["metrics"]["exact_order"] == 0.0 and extra["counts"]["fp"] == 1

    failed = score_voice_order(GOLD_ORDER, None)
    assert failed["metrics"]["exact_order"] == 0.0 and failed["counts"] == {"fn": 2, "fail": 1}


def test_micro_f1_across_samples():
    rows = [
        {"score": score_voice_order(GOLD_ORDER, {"items": [{"requested_name": "sugar", "quantity": 1}]})},
        {"score": score_voice_order(GOLD_ORDER, {"items": [{"requested_name": "Parle-G", "quantity": 2},
                                                         {"requested_name": "sugar", "quantity": 1}]})},
    ]
    s = aggregate("voice_order", rows)
    assert s["item_precision"] == 1.0 and s["item_recall"] == 0.75 and round(s["item_f1"], 3) == 0.857
    assert s["exact_order"] == 0.5 and s["quantity_accuracy_on_matched"] == 1.0


def test_stt_uses_the_reference_in_the_script_the_model_wrote():
    sample = {"transcript": "do kilo cheeni", "transcript_devanagari": "दो किलो चीनी"}
    assert score_stt(sample, {"transcript": "दो किलो चीनी"})["counts"]["word_errors"] == 0
    assert score_stt(sample, {"transcript": "do kilo cheeni"})["counts"]["word_errors"] == 0
    assert score_stt(sample, {"transcript": "do kilo chini"})["counts"]["word_errors"] == 1
    s = aggregate("stt", [{"score": score_stt(sample, {"transcript": "do kilo chini"})}])
    assert round(s["WER"], 2) == 0.33 and s["CER"] > 0


def test_voice_log_and_sale_scoring():
    log = score_voice_log({"amount": 120, "category": "groceries"}, {"amount": 120.0, "category": "Groceries"})
    assert log["metrics"] == {"amount_exact": 1.0, "category_match": 1.0}
    assert score_voice_log({"amount": 120}, {"amount": 0, "category": "other"})["metrics"]["amount_exact"] == 0.0

    gold = {"phone": "9876543210", "name": "Rahul", "amount": 450}
    good = score_voice_sale(gold, {"counterparty_phone": "+919876543210", "counterparty_name": "rahul", "amount": 450.0})
    assert good["metrics"] == {"phone_exact": 1.0, "amount_exact": 1.0, "name_match": 1.0}
    invented = score_voice_sale({"phone": None, "name": "Anuj", "amount": 75},
                                {"counterparty_phone": "9999999999", "counterparty_name": "Anuj", "amount": 75})
    assert invented["metrics"]["phone_exact"] == 0.0  # a phone number the speaker never said


def test_label_banner_and_bill_scoring():
    gold = {"brand_name": "Parle", "product_name": "Parle-G", "net_weight": "100 g"}
    s = score_label(gold, {"brand_name": "Parle", "product_name": "Parle G", "net_weight": "100g"})
    assert s["metrics"]["all_fields_exact"] == 1.0
    bad = score_label(gold, {"brand_name": None, "product_name": "Parle-G", "net_weight": "100 g"})
    assert bad["metrics"]["all_fields_exact"] == 0.0 and "brand_name" in bad["detail"]

    b = score_banner({"shop_name": "Gupta Sweets", "gst_number": "27AAPFU0939F1ZV"},
                     {"shop_name": "Gupta Sweets", "address": None, "phone_number": None, "gst_number": "27AAPFU0939F1ZV"})
    assert b["metrics"]["gstin_format_valid"] == 1.0 and b["metrics"]["all_fields_exact"] == 1.0

    bill = score_bill({"line_items": [{"item_name": "Atta", "amount": 200}, {"item_name": "Sugar", "amount": 90}],
                       "total_amount": 290},
                      {"line_items": [{"item_name": "atta", "amount": 200, "quantity": None}], "total_amount": 200})
    assert bill["metrics"]["total_exact"] == 0.0 and bill["counts"] == {"tp": 1, "fp": 0, "fn": 1, "amount_ok": 1}


# ---------- dataset checks ----------

def write_labels(root: Path, feature: str, split: str, rows: list[dict], files: tuple[str, ...] = ()):
    folder = root / feature / split
    (folder / "audio").mkdir(parents=True, exist_ok=True)
    for f in files:
        (folder / f).write_bytes(b"x")
    (folder / "labels.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def vo(sid, **kw):
    return {"id": sid, "transcript": "ek kilo cheeni", "items": [{"names": ["sugar"], "quantity": 1}], **kw}


def test_check_accepts_a_clean_dataset(tmp_path):
    write_labels(tmp_path, "voice_order", "dev", [vo("a", audio="audio/a.webm", speaker="s1", consent=True)], ("audio/a.webm",))
    write_labels(tmp_path, "voice_order", "test", [vo("b", audio="audio/b.webm", speaker="s2", consent=True)], ("audio/b.webm",))
    rep = dataset.check(tmp_path)
    assert rep.errors == []


def test_check_finds_the_problems_that_would_ruin_results(tmp_path):
    write_labels(tmp_path, "voice_order", "dev", [
        vo("a", audio="audio/a.webm", speaker="s1", consent=True),
        vo("a", audio="audio/a.webm", speaker="s1", consent=True),          # duplicate id
        vo("c", audio="audio/missing.webm", speaker="s1", consent=True),    # file missing
        vo("d", audio="audio/a.webm", speaker="s1"),                        # no consent
        {"id": "e", "transcript": "x"},                                     # no items
    ], ("audio/a.webm",))
    write_labels(tmp_path, "voice_order", "test", [vo("z", audio="audio/z.webm", speaker="s1", consent=True)], ("audio/z.webm",))
    errors = "\n".join(dataset.check(tmp_path).errors)
    for needle in ("duplicate id", "file not found", "no consent", "missing 'items'", "speaker 's1' is in both"):
        assert needle in errors, needle


def test_text_only_samples_need_no_consent_or_files(tmp_path):
    write_labels(tmp_path, "voice_order", "dev", [vo("t1")])
    assert dataset.check(tmp_path).errors == []


def test_stt_dataset_is_every_speech_sample_with_audio(tmp_path):
    write_labels(tmp_path, "voice_order", "dev", [vo("a", audio="audio/a.webm"), vo("text-only")], ("audio/a.webm",))
    write_labels(tmp_path, "voice_log", "dev", [{"id": "l", "transcript": "x", "amount": 5, "audio": "audio/l.webm"}],
                 ("audio/l.webm",))
    assert sorted(s.id for s in dataset.load(tmp_path, "stt", "dev")) == ["a", "l"]


# ---------- recording sheets ----------

def test_sheet_generator_writes_correct_labels_and_is_repeatable(tmp_path):
    args = ["--feature", "voice_order", "--split", "dev", "--speaker", "asha", "--count", "9", "--data-dir", str(tmp_path)]
    assert make_sheet.main(args) == 0
    rows = dataset.read_labels(tmp_path / "voice_order" / "dev" / "labels.jsonl")
    assert len(rows) == 9 and {r["tags"][1] for r in rows} == {"english", "hinglish", "hindi"}
    assert all(r["consent"] is False and r["speaker"] == "asha" and r["items"] for r in rows)
    first = rows[0]
    assert first["id"] == "vo-dev-asha-001" and first["audio"].endswith("vo-dev-asha-001.webm")
    for r in rows:  # the written sentence mentions every item it says it contains
        assert 1 <= len(r["items"]) <= 4
    assert (tmp_path / "voice_order" / "dev" / "sheet-asha.md").exists()

    again = tmp_path / "again"
    make_sheet.main(["--feature", "voice_order", "--split", "dev", "--speaker", "asha", "--count", "9", "--data-dir", str(again)])
    assert dataset.read_labels(again / "voice_order" / "dev" / "labels.jsonl") == rows  # same seed, same sheet


def test_sheet_generator_keeps_a_speaker_in_one_split(tmp_path):
    base = ["--feature", "voice_log", "--count", "3", "--data-dir", str(tmp_path)]
    assert make_sheet.main([*base, "--split", "dev", "--speaker", "ravi"]) == 0
    assert make_sheet.main([*base, "--split", "dev", "--speaker", "ravi"]) == 2   # already has a sheet
    assert make_sheet.main([*base, "--split", "test", "--speaker", "ravi"]) == 2  # would leak into test
    assert make_sheet.main([*base, "--split", "test", "--speaker", "meena"]) == 0


# ---------- runner ----------

ORDER_REPLIES = {
    "do packet Parle-G aur ek kilo cheeni": [{"requested_name": "Parle-G", "quantity": 2}, {"requested_name": "cheeni", "quantity": 1}],
    "two packets of Maggi and one litre milk": [{"requested_name": "Maggi", "quantity": 2}],  # misses the milk
}


class FakeNIM:
    def __init__(self):
        self.calls = 0
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._chat))

    async def _chat(self, **kw):
        self.calls += 1
        prompt = kw["messages"][0]["content"]  # the original ask (a repair retry appends later messages)
        items = next((v for k, v in ORDER_REPLIES.items() if f'"{k}"' in prompt), [])
        if "Convert this transcribed grocery order" in prompt:
            reply = json.dumps({"items": items})
        elif "spoken note by a store shopkeeper" in prompt:
            reply = "I cannot do that"  # always fails validation -> AI failure, not a regex result
        else:
            reply = json.dumps({"amount": 120, "category": "groceries", "description": "x", "confidence": 0.9})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
                               usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1))


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = FakeNIM()
    monkeypatch.setattr(ai_client, "get_client", lambda: f)
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(settings, "AI_CALL_LOGGING", False)
    return f


def run_eval(feature, samples, **kw):
    return asyncio.run(run.evaluate(feature, samples, "text", 2, kw.get("use_cache", True)))


def test_voice_order_eval_end_to_end_with_a_fake_model(fake):
    samples = dataset.load(EXAMPLES, "voice_order", "dev")[:2]
    rows = run_eval("voice_order", samples)
    by_id = {r["id"]: r for r in rows}
    assert by_id["ex-vo-01"]["score"]["metrics"]["exact_order"] == 1.0
    assert by_id["ex-vo-02"]["score"]["metrics"]["exact_order"] == 0.0          # the model missed the milk
    s = aggregate("voice_order", rows)
    assert s["item_precision"] == 1.0 and s["item_recall"] == 0.75


def test_results_are_cached_by_input_model_and_prompt(fake, monkeypatch):
    samples = dataset.load(EXAMPLES, "voice_order", "dev")[:2]
    run_eval("voice_order", samples)
    first = fake.calls
    rows = run_eval("voice_order", samples)
    assert fake.calls == first and all(r["cached"] for r in rows)
    monkeypatch.setattr(settings, "BEDROCK_MODEL", "some/other-model")      # a different model must re-run
    run_eval("voice_order", samples)
    assert fake.calls == first + 2
    run_eval("voice_order", samples, use_cache=False)
    assert fake.calls == first + 4


def test_a_failed_model_call_is_a_scored_miss_not_a_crash(fake):
    samples = dataset.load(EXAMPLES, "voice_sale", "dev")[:1]
    rows = run_eval("voice_sale", samples)
    assert rows[0]["error"] and rows[0]["output"] is None  # no silent regex fallback in evals
    assert rows[0]["score"]["metrics"]["amount_exact"] == 0.0
    md, data = report.build("voice_sale", "dev", rows, aggregate("voice_sale", rows), {"text_model": "x"}, None)
    assert data["failures"] == 1 and "MODEL ERROR" in md


def test_report_has_summary_tags_and_failures(fake):
    rows = run_eval("voice_order", dataset.load(EXAMPLES, "voice_order", "dev")[:2])
    md, data = report.build("voice_order", "dev", rows, aggregate("voice_order", rows), {"prompt": "voice_order.v1"}, "baseline")
    assert "# Eval: voice_order / dev / baseline" in md and "| **exact_order** | 50.0% |" in md
    assert "## By tag" in md and "ex-vo-02" in md and "expected:" in md
    assert data["n"] == 2 and data["latency_ms"]["p95"] is not None


def test_test_split_needs_final_flag(capsys):
    assert run.main(["--feature", "voice_order", "--split", "test"]) == 2
    assert "FINAL numbers only" in capsys.readouterr().out


def test_cli_explains_missing_data(tmp_path, capsys):
    assert run.main(["--feature", "label", "--split", "dev", "--data-dir", str(tmp_path)]) == 2
    assert "evals/README.md" in capsys.readouterr().out


def test_cli_full_run_writes_report(fake, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(report, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(settings, "AWS_BEARER_TOKEN_BEDROCK", "test-key-not-real")
    code = run.main(["--feature", "voice_order", "--split", "dev", "--data-dir", str(EXAMPLES), "--mode", "text",
                     "--limit", "2", "--label", "t"])
    assert code == 0
    assert (tmp_path / "reports" / f"{__import__('datetime').date.today()}-voice_order-dev-t.md").exists()
    assert "exact_order" in capsys.readouterr().out


def test_cli_without_a_key_does_not_pretend(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(report, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(settings, "AWS_BEARER_TOKEN_BEDROCK", "")
    code = run.main(["--feature", "voice_order", "--split", "dev", "--data-dir", str(EXAMPLES), "--mode", "text", "--limit", "2"])
    assert code == 2 and not (tmp_path / "reports").exists()
    out = capsys.readouterr().out
    assert "AWS_BEARER_TOKEN_BEDROCK" in out and "Every call failed" in out


def test_cli_does_not_write_a_report_when_the_model_is_gone(tmp_path, monkeypatch, capsys):
    class Gone(Exception):
        status_code = 410

    async def dead(**kw):
        raise Gone("model has reached end of life")

    monkeypatch.setattr(ai_client, "get_client",
                        lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=dead))))
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(report, "REPORT_DIR", tmp_path / "reports")
    monkeypatch.setattr(settings, "AWS_BEARER_TOKEN_BEDROCK", "test-key-not-real")
    code = run.main(["--feature", "voice_order", "--split", "dev", "--data-dir", str(EXAMPLES), "--mode", "text", "--limit", "2"])
    assert code == 2 and not (tmp_path / "reports").exists()
    assert "end of life" in capsys.readouterr().out
