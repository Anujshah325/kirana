# Eval: voice_order / dev / smoke-synthetic-poolside_laguna-xs-2.1

- **When:** 2026-12-07 09:35   **Code:** 4ee8111 (+uncommitted changes)
- **Samples:** 10   **Model call failures:** 0 (0.0%)
- **Latency (per sample):** p50 565 ms, p95 4323 ms
- **Served from cache:** 0 of 10
- **Versions:** speech_model=openai/whisper-large-v3, text_model=poolside/laguna-xs-2.1, prompt=voice_order.v1, guided_json=False

## Results

| Metric | Value |
|---|---|
| **exact_order** | 40.0% |
| item_precision | 100.0% |
| item_recall | 100.0% |
| item_f1 | 100.0% |
| quantity_accuracy_on_matched | 68.4% |

## By tag (exact_order)

| Tag | Samples | Score |
|---|---|---|
| english | 2 | 50.0% |
| hindi | 1 | 0.0% |
| hindi_numbers | 2 | 0.0% |
| hinglish | 7 | 42.9% |
| synthetic | 10 | 40.0% |
| text-only | 10 | 40.0% |

## Failures (6 of 10; worst first, max 15)

**ex-vo-01**  _synthetic, text-only, hinglish_
```
expected: Parle-G x2; sugar x1
     got: Parle-G packet x1; cheeni x1
```
**ex-vo-05**  _synthetic, text-only, hinglish, hindi_numbers_
```
expected: tea x5; wheat flour x1.5
     got: chai patti x5; atta x0.5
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
**ex-vo-09**  _synthetic, text-only, hindi_
```
expected: sugar x2.5; salt x1
     got: चीनी x0.5; नमक x1
```
