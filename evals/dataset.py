"""Loading and validating the labelled datasets.

Layout:  <data_dir>/<feature>/<split>/labels.jsonl  plus the files it
references (audio/..., images/...) next to it. Splits are "dev" (use while
improving) and "test" (only for final numbers)."""
import json
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DATA_DIR = Path(__file__).parent / "data"
SPLITS = ("dev", "test")

# feature -> (required label fields, file field or None, recommended minimum samples per split)
SPEC = {
    "voice_order": (("transcript", "items"), "audio", 50),
    "voice_log": (("transcript", "amount"), "audio", 25),
    "voice_sale": (("transcript",), "audio", 25),
    "label": (("product_name",), "image", 50),
    "banner": (("shop_name",), "image", 20),
    "bill": (("line_items", "total_amount"), "image", 15),
}
SPEECH_FEATURES = ("voice_order", "voice_log", "voice_sale")


@dataclass
class Sample:
    id: str
    feature: str
    split: str
    label: dict
    base_dir: Path
    tags: list[str] = field(default_factory=list)

    @property
    def file(self) -> Path | None:
        key = SPEC.get(self.feature, (None, None, None))[1]
        name = self.label.get(key) if key else None
        return self.base_dir / name if name else None


def labels_path(data_dir: Path, feature: str, split: str) -> Path:
    return Path(data_dir) / feature / split / "labels.jsonl"


def read_labels(path: Path) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{n}: not valid JSON ({exc})") from exc
    return rows


def load(data_dir: Path, feature: str, split: str) -> list[Sample]:
    """`stt` is not a dataset of its own: it scores the speech-to-text
    step on every speech sample that has audio and a reference transcript."""
    if feature == "stt":
        out = []
        for f in SPEECH_FEATURES:
            try:
                out += [s for s in load(data_dir, f, split) if s.file and s.label.get("transcript")]
            except FileNotFoundError:
                continue
        return out
    path = labels_path(data_dir, feature, split)
    if not path.exists():
        raise FileNotFoundError(f"No labels at {path}")
    return [
        Sample(id=str(r["id"]), feature=feature, split=split, label=r, base_dir=path.parent, tags=r.get("tags") or [])
        for r in read_labels(path)
    ]


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    counts: dict = field(default_factory=dict)


def check(data_dir: Path, require_consent: bool = True) -> Report:
    """Finds problems that would make the numbers wrong or the data unusable."""
    rep = Report()
    speakers: dict[tuple[str, str], set[str]] = {}
    seen_ids: dict[str, str] = {}
    for feature, (required, file_key, minimum) in SPEC.items():
        for split in SPLITS:
            path = labels_path(data_dir, feature, split)
            if not path.exists():
                rep.counts[(feature, split)] = 0
                continue
            try:
                rows = read_labels(path)
            except ValueError as exc:
                rep.errors.append(str(exc))
                continue
            rep.counts[(feature, split)] = len(rows)
            for r in rows:
                where = f"{feature}/{split}/{r.get('id', '?')}"
                if "id" not in r:
                    rep.errors.append(f"{path}: a row has no id")
                    continue
                key = f"{feature}:{split}:{r['id']}"
                if key in seen_ids:
                    rep.errors.append(f"{where}: duplicate id")
                seen_ids[key] = path.name
                for f in required:
                    if r.get(f) in (None, "", []):
                        rep.errors.append(f"{where}: missing '{f}'")
                if file_key:
                    name = r.get(file_key)
                    if not name:
                        if feature not in SPEECH_FEATURES:
                            rep.errors.append(f"{where}: missing '{file_key}'")
                    elif not (path.parent / name).exists():
                        rep.errors.append(f"{where}: file not found: {name}")
                if require_consent and r.get(file_key or "") and r.get("consent") is not True:
                    rep.errors.append(f"{where}: no consent (set \"consent\": true only if the person agreed in writing)")
                if r.get("speaker"):
                    speakers.setdefault((feature, r["speaker"]), set()).add(split)
            if len(rows) < minimum:
                rep.warnings.append(f"{feature}/{split}: {len(rows)} samples, recommended at least {minimum}")
    for (feature, speaker), splits in speakers.items():
        if len(splits) > 1:
            rep.errors.append(
                f"{feature}: speaker '{speaker}' is in both dev and test; a model tuned on their voice "
                "would look better on test than it really is. Keep each speaker in one split."
            )
    return rep
