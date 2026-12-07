"""Validate the datasets before running anything.

    uv run python -m evals.check                    # evals/data
    uv run python -m evals.check --data-dir evals/examples --no-consent
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evals import dataset  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", type=Path, default=dataset.DEFAULT_DATA_DIR)
    ap.add_argument("--no-consent", action="store_true", help="don't require consent (synthetic data only)")
    args = ap.parse_args(argv)

    if not args.data_dir.exists():
        print(f"{args.data_dir} does not exist yet. See evals/README.md.")
        return 2
    rep = dataset.check(args.data_dir, require_consent=not args.no_consent)
    print("Samples:")
    for (feature, split), n in sorted(rep.counts.items()):
        if n:
            print(f"  {feature:12} {split:5} {n}")
    for w in rep.warnings:
        print(f"WARNING  {w}")
    for e in rep.errors:
        print(f"ERROR    {e}")
    print(f"\n{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    return 1 if rep.errors else 0


if __name__ == "__main__":
    sys.exit(main())
