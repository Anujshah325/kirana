import json
import subprocess
from datetime import datetime
from pathlib import Path

from evals import metrics as m
from evals.scoring import MAIN_METRIC

REPORT_DIR = Path(__file__).parent / "reports"
PCT = {"wer_ok", "exact_order", "amount_exact", "phone_exact", "name_match", "category_match", "all_fields_exact",
       "total_exact", "item_precision", "item_recall", "item_f1", "quantity_accuracy_on_matched",
       "amount_accuracy_on_matched", "WER", "CER", "gstin_format_valid"}


def git_version() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, timeout=5).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, timeout=5).stdout.strip()
        return f"{sha}{' (+uncommitted changes)' if dirty else ''}" if sha else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _fmt(key: str, value: float) -> str:
    return f"{value * 100:.1f}%" if key in PCT or key.endswith(("_exact", "_fuzzy")) else f"{value:.3f}"


def build(feature: str, split: str, rows: list[dict], summary: dict, versions: dict, label: str | None) -> tuple[str, dict]:
    n = len(rows)
    failed = [r for r in rows if r["error"]]
    latencies = [r["latency_ms"] for r in rows if not r["error"]]
    main = MAIN_METRIC[feature]
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [f"# Eval: {feature} / {split}{f' / {label}' if label else ''}", "",
             f"- **When:** {now}   **Code:** {git_version()}",
             f"- **Samples:** {n}   **Model call failures:** {len(failed)} ({len(failed) / n * 100:.1f}%)" if n else "- no samples",
             f"- **Latency (per sample):** p50 {m.percentile(latencies, 50) or 0:.0f} ms, p95 {m.percentile(latencies, 95) or 0:.0f} ms",
             f"- **Served from cache:** {sum(r['cached'] for r in rows)} of {n}",
             f"- **Versions:** " + ", ".join(f"{k}={v}" for k, v in versions.items()), "",
             "## Results", "", "| Metric | Value |", "|---|---|"]
    for k, v in summary.items():
        lines.append(f"| {'**' + k + '**' if k == main else k} | {_fmt(k, v)} |")

    tags = sorted({t for r in rows for t in r["tags"]})
    if tags:
        lines += ["", f"## By tag ({main})", "", "| Tag | Samples | Score |", "|---|---|---|"]
        for t in tags:
            sel = [r for r in rows if t in r["tags"] and r["score"]]
            if sel:
                avg = sum(r["score"]["metrics"].get(main, 0) for r in sel) / len(sel)
                lines.append(f"| {t} | {len(sel)} | {avg * 100:.1f}% |")

    bad = [r for r in rows if r["error"] or (r["score"] and r["score"]["metrics"].get(main, 1) < 1)]
    lines += ["", f"## Failures ({len(bad)} of {n}; worst first, max 15)", ""]
    for r in sorted(bad, key=lambda r: (r["score"]["metrics"].get(main, 0) if r["score"] else -1))[:15]:
        why = f"MODEL ERROR: {r['error']}" if r["error"] else r["score"]["detail"]
        lines += [f"**{r['id']}**" + (f"  _{', '.join(r['tags'])}_" if r["tags"] else ""), "```", why, "```"]

    data = {"feature": feature, "split": split, "label": label, "when": now, "code": git_version(),
            "versions": versions, "n": n, "failures": len(failed), "summary": summary,
            "latency_ms": {"p50": m.percentile(latencies, 50), "p95": m.percentile(latencies, 95)},
            "samples": [{"id": r["id"], "tags": r["tags"], "error": r["error"], "cached": r["cached"],
                         "latency_ms": r["latency_ms"], "output": r["output"], "score": r["score"]} for r in rows]}
    return "\n".join(lines) + "\n", data


def write(feature: str, split: str, label: str | None, markdown: str, data: dict) -> Path:
    REPORT_DIR.mkdir(exist_ok=True)
    stem = f"{datetime.now():%Y-%m-%d}-{feature}-{split}" + (f"-{label}" if label else "")
    (REPORT_DIR / f"{stem}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    path = REPORT_DIR / f"{stem}.md"
    path.write_text(markdown, encoding="utf-8")
    return path
