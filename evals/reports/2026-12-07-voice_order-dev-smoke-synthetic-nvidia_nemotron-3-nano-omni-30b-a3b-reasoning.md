# Eval: voice_order / dev / smoke-synthetic-nvidia_nemotron-3-nano-omni-30b-a3b-reasoning

- **When:** 2026-12-07 09:38   **Code:** 4ee8111 (+uncommitted changes)
- **Samples:** 10   **Model call failures:** 0 (0.0%)
- **Latency (per sample):** p50 2343 ms, p95 3927 ms
- **Served from cache:** 0 of 10
- **Versions:** speech_model=openai/whisper-large-v3, text_model=nvidia/nemotron-3-nano-omni-30b-a3b-reasoning, prompt=voice_order.v1, guided_json=False

## Results

| Metric | Value |
|---|---|
| **exact_order** | 80.0% |
| item_precision | 100.0% |
| item_recall | 100.0% |
| item_f1 | 100.0% |
| quantity_accuracy_on_matched | 89.5% |

## By tag (exact_order)

| Tag | Samples | Score |
|---|---|---|
| english | 2 | 50.0% |
| hindi | 1 | 100.0% |
| hindi_numbers | 2 | 0.0% |
| hinglish | 7 | 85.7% |
| synthetic | 10 | 80.0% |
| text-only | 10 | 80.0% |

## Failures (2 of 10; worst first, max 15)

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
