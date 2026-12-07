"""Generate a recording sheet: sentences for a person to read aloud, with
the correct answers written to labels.jsonl automatically.

    uv run python -m evals.make_sheet --feature voice_order --split dev --speaker anuj --count 30
    uv run python -m evals.make_sheet --feature voice_log --split dev --speaker anuj --count 15

Then the speaker records each sentence and saves it as the file named in
the sheet (e.g. evals/data/voice_order/dev/audio/vo-dev-anuj-001.webm).
Run `python -m evals.check` to see which recordings are still missing.

IMPORTANT: scripted reading is cleaner than real speech. Also collect real,
unscripted orders (and label them by hand) and tag them "natural"; scripted
numbers alone will look better than reality."""
import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals import dataset, vocab  # noqa: E402

STYLES = ("english", "hinglish", "hindi")


def _num(q, style):
    en, ro, de = vocab.NUMBERS[q]
    return {"english": (en, en), "hinglish": (ro, ro), "hindi": (ro, de)}[style] if style != "english" else (en, en)


def _item_phrase(rng, style):
    en, ro, de, units = rng.choice(vocab.ITEMS)
    unit = rng.choice(units)
    pool = [1, 2, 3, 4, 5, 6, 10] + ([0.5, 1.5, 2.5] if unit in ("kilo", "litre") else [])
    q = rng.choice(pool)
    u_en, u_en_pl, u_ro, u_de = vocab.UNITS[unit]
    n_ro, n_de = (vocab.NUMBERS[q][1], vocab.NUMBERS[q][2])
    if style == "english":
        words = vocab.NUMBERS[q][0]
        plural = u_en_pl if q > 1 else u_en
        if rng.random() < 0.3:  # digits sometimes
            words = str(int(q)) if q == int(q) else str(q)
        text = f"{words} {plural} {en}" if unit in ("kilo", "litre") else f"{words} {plural} of {en}"
        return text, text, q, unit, (en, ro, de)
    # Mixed Hindi/English word order, e.g. "do packet Parle-G" / "do kilo cheeni"
    name_ro = en if style == "hinglish" and rng.random() < 0.4 else ro
    roman = f"{n_ro} {u_ro} {name_ro}"
    deva = f"{n_de} {u_de} {de}"
    return roman, deva, q, unit, (en, ro, de)


def make_order(rng, style):
    k = rng.choice([1, 2, 2, 3, 3, 4])
    phrases, items, seen = [], [], set()
    while len(items) < k:
        roman, deva, q, unit, names = _item_phrase(rng, style)
        if names[0] in seen:
            continue
        seen.add(names[0])
        phrases.append((roman, deva))
        items.append({"names": [names[0], names[1], names[2]], "quantity": q, "unit": unit})
    joiner = ("and", "and") if style == "english" else vocab.AND
    pre = rng.choice(vocab.PREFIX) if style != "english" else ("", "")
    suf = rng.choice(vocab.SUFFIX) if style != "english" else ("", "")
    roman = " ".join(filter(None, [pre[0], f" {joiner[0]} ".join(p[0] for p in phrases), suf[0]]))
    deva = " ".join(filter(None, [pre[1], f" {joiner[1]} ".join(p[1] for p in phrases), suf[1]]))
    return roman, deva, {"items": items}


def make_log(rng, style):
    amount = rng.choice([40, 60, 85, 120, 150, 200, 250, 340, 500, 750, 1200])
    what = rng.choice([("vegetables", "sabzi", "सब्ज़ी", "groceries"), ("auto fare", "auto ka kiraya", "ऑटो का किराया", "transport"),
                       ("electricity bill", "bijli ka bill", "बिजली का बिल", "utilities"), ("milk", "doodh", "दूध", "groceries"),
                       ("mobile recharge", "mobile recharge", "मोबाइल रिचार्ज", "utilities")])
    if style == "english":
        text = f"I spent {amount} rupees on {what[0]}"
        return text, text, {"amount": amount, "category": what[3]}
    return (f"{what[1]} pe {amount} rupaye kharch kiye", f"{what[2]} पर {amount} रुपये खर्च किए",
            {"amount": amount, "category": what[3]})


GENERATORS = {"voice_order": make_order, "voice_log": make_log}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--feature", required=True, choices=sorted(GENERATORS))
    ap.add_argument("--split", required=True, choices=dataset.SPLITS)
    ap.add_argument("--speaker", required=True, help="short name, one speaker per split (see README)")
    ap.add_argument("--count", type=int, default=30)
    ap.add_argument("--audio-ext", default="webm")
    ap.add_argument("--data-dir", type=Path, default=dataset.DEFAULT_DATA_DIR)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--consent", action="store_true",
                    help="mark these recordings as consented (only after the speaker signed the consent form)")
    args = ap.parse_args(argv)

    folder = args.data_dir / args.feature / args.split
    labels = folder / "labels.jsonl"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "audio").mkdir(exist_ok=True)
    existing = dataset.read_labels(labels) if labels.exists() else []
    if any(r.get("speaker") == args.speaker for r in existing):
        print(f"Speaker '{args.speaker}' already has a sheet in {args.feature}/{args.split}.")
        return 2
    other = "test" if args.split == "dev" else "dev"
    other_path = args.data_dir / args.feature / other / "labels.jsonl"
    if other_path.exists() and any(r.get("speaker") == args.speaker for r in dataset.read_labels(other_path)):
        print(f"Speaker '{args.speaker}' is already in the {other} split; use a different person for {args.split}.")
        return 2

    rng = random.Random(f"{args.seed}-{args.speaker}-{args.feature}")
    prefix = {"voice_order": "vo", "voice_log": "vl"}[args.feature]
    rows, sheet = [], [f"# Recording sheet: {args.feature} / {args.split} / {args.speaker}", "",
                       "Read each line naturally, as a customer would say it at a shop counter. "
                       "Record one file per line and save it under the file name shown.", ""]
    for i in range(args.count):
        style = STYLES[i % 3]
        roman, deva, gold = GENERATORS[args.feature](rng, style)
        sid = f"{prefix}-{args.split}-{args.speaker}-{i + 1:03d}"
        name = f"audio/{sid}.{args.audio_ext}"
        rows.append({"id": sid, "speaker": args.speaker, "audio": name, "transcript": roman,
                     "transcript_devanagari": deva, "tags": ["scripted", style], "consent": bool(args.consent), **gold})
        sheet.append(f"{i + 1}. **{sid}** ({style})  \n   {deva if style == 'hindi' else roman}  \n   _file: {name}_")
    with open(labels, "a", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    sheet_path = folder / f"sheet-{args.speaker}.md"
    sheet_path.write_text("\n".join(sheet) + "\n", encoding="utf-8")
    print(f"Wrote {len(rows)} labels to {labels}\nSheet to read from: {sheet_path}")
    if not args.consent:
        print("Consent is set to false: after the speaker signs the consent form, set it to true "
              "(re-run with --consent on a fresh folder, or edit the \"consent\" fields).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
