"""Pure scoring helpers (no network, no database)."""
import math
import re
import unicodedata
from difflib import SequenceMatcher

def norm_text(text) -> str:
    """Lowercase, NFC, punctuation removed, spaces collapsed. Letters,
    digits and combining marks are kept: Devanagari vowel signs are marks,
    and Python's \w does NOT match them, so a regex would corrupt Hindi."""
    text = unicodedata.normalize("NFC", str(text or "")).lower().replace("-", " ")
    kept = "".join(c if (unicodedata.category(c)[0] in "LNM" or c.isspace() or c == ".") else " " for c in text)
    return re.sub(r"\s+", " ", kept).strip(" .")


def has_devanagari(text: str) -> bool:
    letters = [c for c in str(text or "") if c.isalpha()]
    if not letters:
        return False
    deva = sum(1 for c in letters if "ऀ" <= c <= "ॿ")
    return deva / len(letters) > 0.5


def edit_distance(a: list, b: list) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def wer_counts(ref: str, hyp: str) -> tuple[int, int]:
    """(word errors, reference words)"""
    r, h = norm_text(ref).split(), norm_text(hyp).split()
    return edit_distance(r, h), len(r)


def cer_counts(ref: str, hyp: str) -> tuple[int, int]:
    """(character errors, reference characters), spaces ignored"""
    r, h = list(norm_text(ref).replace(" ", "")), list(norm_text(hyp).replace(" ", ""))
    return edit_distance(r, h), len(r)


def similarity(a, b) -> float:
    return SequenceMatcher(None, norm_text(a), norm_text(b)).ratio()


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, math.ceil(pct / 100 * len(ordered)) - 1))
    return ordered[k]


# ---------- order items ----------

_UNIT_WORDS = {
    "kg", "kgs", "kilo", "kilos", "kilogram", "gm", "gms", "gram", "grams", "ltr", "litre",
    "liter", "litres", "liters", "ml", "packet", "packets", "pack", "packs", "pkt", "piece", "pieces", "pc",
    "pcs", "dozen", "box", "boxes", "bottle", "bottles", "of", "ka", "ki", "ke", "ek", "do", "teen", "char",
    "chaar", "paanch", "aadha", "dedh", "dhai", "किलो", "ग्राम", "लीटर", "पैकेट", "दर्जन", "पीस", "बोतल", "का", "की",
    "के", "एक", "दो", "तीन", "चार", "पाँच", "पांच", "आधा", "डेढ़", "ढाई", "और", "aur",
}


def item_core(name) -> str:
    """An item name without quantities, units and filler words, so
    "1 kg sugar", "sugar" and "शक्कर kilo" compare on the product alone."""
    words = [w for w in norm_text(name).split() if not re.fullmatch(r"[\d.]+", w) and w not in _UNIT_WORDS]
    return " ".join(words)


def name_matches(pred_name, gold_names, threshold: float = 0.8) -> float:
    """Best similarity of a predicted item to any accepted gold spelling."""
    pred = item_core(pred_name)
    best = 0.0
    for gold in gold_names:
        g = item_core(gold)
        if not pred or not g:
            continue
        if pred == g:
            return 1.0
        best = max(best, similarity(pred, g))
    return best if best >= threshold else 0.0


def match_items(pred: list[dict], gold: list[dict], threshold: float = 0.8) -> list[tuple[int, int, float]]:
    """Greedy one-to-one matching of predicted to gold items by name.
    Returns (pred_index, gold_index, similarity), best matches first."""
    pairs = []
    for i, p in enumerate(pred):
        for j, g in enumerate(gold):
            score = name_matches(p.get("requested_name") or p.get("name") or "", gold_names(g), threshold)
            if score:
                pairs.append((score, i, j))
    pairs.sort(reverse=True)
    used_p, used_g, out = set(), set(), []
    for score, i, j in pairs:
        if i in used_p or j in used_g:
            continue
        used_p.add(i)
        used_g.add(j)
        out.append((i, j, score))
    return out


def gold_names(item: dict) -> list[str]:
    names = item.get("names") or [item.get("name")]
    extra = [item.get("name_deva")] if item.get("name_deva") else []
    return [n for n in [*names, *extra] if n]


def to_number(value) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(str(value).replace(",", "").replace("₹", "").strip())
    except ValueError:
        return None


def same_number(a, b, tol: float = 0.01) -> bool:
    x, y = to_number(a), to_number(b)
    return x is not None and y is not None and abs(x - y) <= tol


def digits(value) -> str:
    return re.sub(r"\D", "", str(value or ""))


def same_phone(a, b) -> bool:
    x, y = digits(a)[-10:], digits(b)[-10:]
    return bool(x) and x == y


def field_match(pred, gold, fuzzy: float = 0.9) -> tuple[bool, bool]:
    """(exact after normalisation, fuzzy match). A missing gold value means
    the model should have returned nothing."""
    p, g = norm_text(pred).replace(" ", ""), norm_text(gold).replace(" ", "")
    if not g:
        return (not p, not p)
    exact = p == g
    return exact, exact or similarity(pred, gold) >= fuzzy


_GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def valid_gstin(value) -> bool:
    return bool(_GSTIN.match(str(value or "").strip().upper()))
