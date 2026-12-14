# Eval: voice_order / dev / mantle-check

- **When:** 2026-12-14 16:55   **Code:** 837b54d (+uncommitted changes)
- **Samples:** 10   **Model call failures:** 0 (0.0%)
- **Latency (per sample):** p50 1042 ms, p95 6219 ms
- **Served from cache:** 0 of 10
- **Versions:** speech_model=none (no speech service), text_model=nvidia.nemotron-super-3-120b, prompt=voice_order.v1

## Results

| Metric | Value |
|---|---|
| **exact_order** | 60.0% |
| item_precision | 100.0% |
| item_recall | 100.0% |
| item_f1 | 100.0% |
| quantity_accuracy_on_matched | 78.9% |

## By tag (exact_order)

| Tag | Samples | Score |
|---|---|---|
| english | 2 | 50.0% |
| hindi | 1 | 100.0% |
| hindi_numbers | 2 | 50.0% |
| hinglish | 7 | 57.1% |
| synthetic | 10 | 60.0% |
| text-only | 10 | 60.0% |

## Failures (4 of 10; worst first, max 15)

**ex-vo-01**  _synthetic, text-only, hinglish_
```
expected: Parle-G x2; sugar x1
     got: Parle-G x1; cheeni x1
```
**ex-vo-06**  _synthetic, text-only, english, hindi_numbers_
```
expected: paneer x0.5; eggs x1
     got: paneer x0.5; eggs x12
```
**ex-vo-07**  _synthetic, text-only, hinglish_
```
expected: rice x2; mustard oil x1
     got: rice x1; sarson ka tel x1
```
**ex-vo-08**  _synthetic, text-only, hinglish_
```
expected: toothpaste x3; shampoo x2
     got: teen toothpaste x1; shampoo x2
```
