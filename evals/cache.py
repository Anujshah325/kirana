"""Caches model outputs by input, model and prompt version, so re-scoring
or re-running a report costs nothing and only changed things call the API."""
import hashlib
import json
from pathlib import Path

CACHE_DIR = Path(__file__).parent / ".cache"


def file_hash(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:40]


def get(k: str):
    path = CACHE_DIR / f"{k}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def put(k: str, value: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    (CACHE_DIR / f"{k}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
