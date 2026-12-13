"""Run an evaluation against the real models.

    uv run python -m evals.run --feature voice_order --split dev
    uv run python -m evals.run --feature stt --split dev --limit 20
    uv run python -m evals.run --feature voice_order --split dev --mode text      # parsing only
    uv run python -m evals.run --feature label --split test --final               # final numbers only
    uv run python -m evals.run --feature voice_order --split dev --data-dir evals/examples

Needs AWS_BEARER_TOKEN_BEDROCK (a Bedrock API key) in .env; the key is never printed.
Bedrock has no speech model, so for voice features use --mode text (parsing only). Results are cached
in evals/.cache, so repeating a run costs nothing unless a model, prompt or
input changed. Reports go to evals/reports/."""
import argparse
import asyncio
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ai.prompts import load_prompt  # noqa: E402
from app.core.config import settings  # noqa: E402
from evals import dataset, report, runners  # noqa: E402
from evals.scoring import SCORERS, aggregate  # noqa: E402

FEATURES = ["stt", "voice_order", "voice_log", "voice_sale", "label", "banner", "bill"]


def versions_for(feature: str) -> dict:
    v = {}
    if feature in ("stt", "voice_order", "voice_log", "voice_sale"):
        v["speech_model"] = "none (no speech service)"
    if feature in ("voice_order", "voice_log", "voice_sale"):
        v["text_model"] = settings.BEDROCK_MODEL
    if feature in ("label", "banner", "bill"):
        v["vision_model"] = settings.VISION_MODEL
    if feature in runners.PROMPT:
        v["prompt"] = load_prompt(runners.PROMPT[feature]).id
    return v


async def evaluate(feature, samples, mode, concurrency, use_cache, on_progress=None):
    sem = asyncio.Semaphore(concurrency)
    rows = []

    async def one(sample):
        async with sem:
            res = await runners.run_sample(feature, sample, mode, use_cache)
        score = SCORERS[feature](sample.label, res["output"])
        rows.append({"id": sample.id, "tags": sample.tags, "score": score, **res})
        if on_progress:
            on_progress(len(rows), len(samples))

    await asyncio.gather(*(one(s) for s in samples))
    rows.sort(key=lambda r: r["id"])
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--feature", required=True, choices=FEATURES)
    ap.add_argument("--split", default="dev", choices=dataset.SPLITS)
    ap.add_argument("--data-dir", type=Path, default=dataset.DEFAULT_DATA_DIR)
    ap.add_argument("--mode", choices=["auto", "text", "full"], default="auto",
                    help="voice features: 'full' = recording -> speech-to-text -> parsing, 'text' = parse the labelled "
                         "transcript only, 'auto' = full when a recording exists")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--label", help="name for this run, e.g. baseline or prompt-v2")
    ap.add_argument("--final", action="store_true", help="required to run the test split")
    args = ap.parse_args(argv)

    if args.split == "test" and not args.final:
        print("The test split is for FINAL numbers only: every run you tune against it makes it less honest.\n"
              "Run on dev while improving; add --final when you really want the test numbers.")
        return 2

    settings.AI_CALL_LOGGING = False  # no database needed
    try:
        samples = dataset.load(args.data_dir, args.feature, args.split)
    except FileNotFoundError as exc:
        print(f"{exc}\nSee evals/README.md for how to collect and label data (or try --data-dir evals/examples).")
        return 2
    if args.limit:
        samples = samples[: args.limit]
    if not samples:
        print("No samples to run.")
        return 2
    if not settings.AWS_BEARER_TOKEN_BEDROCK:
        print("AWS_BEARER_TOKEN_BEDROCK is not set in .env: only results already in evals/.cache can be used.")

    mode = {"auto": "full", "text": "text", "full": "full"}[args.mode]
    print(f"{args.feature} / {args.split}: {len(samples)} samples, mode={args.mode}, "
          f"models: {', '.join(f'{k}={v}' for k, v in versions_for(args.feature).items())}")
    rows = asyncio.run(evaluate(
        args.feature, samples, mode, args.concurrency, not args.no_cache,
        on_progress=lambda i, n: print(f"\r  {i}/{n}", end="", flush=True),
    ))
    print()

    if all(r["error"] for r in rows):
        # A report of 100% failures would only look like "the model scored 0".
        print("Every call failed, so no report was written. First error:")
        print("  " + str(rows[0]["error"]))
        if not settings.AWS_BEARER_TOKEN_BEDROCK:
            print("AWS_BEARER_TOKEN_BEDROCK is not configured.")
        return 2

    summary = aggregate(args.feature, rows)
    markdown, data = report.build(args.feature, args.split, rows, summary, versions_for(args.feature), args.label)
    path = report.write(args.feature, args.split, args.label, markdown, data)
    if args.split == "test":
        with open(report.REPORT_DIR / "test-runs.log", "a", encoding="utf-8") as log:
            log.write(f"{datetime.now():%Y-%m-%d %H:%M} {args.feature} {args.label or ''} -> {path.name}\n")
    print(markdown.split("## Failures")[0])
    print(f"Report: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
