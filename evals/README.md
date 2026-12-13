# Evaluating the AI features

This folder answers one question with numbers: **how often is the AI right, on real Indian
shop data?** Every later change (prompt, model, matching) is judged by it.

```text
evals/
  data/            YOUR labelled recordings and photos   (git-ignored: personal data)
  examples/        small synthetic text-only sets to try the tools   (committed)
  reports/         results of each run (numbers only)    (committed)
  .cache/          saved model outputs, so re-runs are free   (git-ignored)
  run.py check.py make_sheet.py   the three commands
```

## 0. Are the models still there?

```bash
uv run python -m evals.probe --list
```

Calls each configured model once and lists what your key can see. Do this first: a retired
model fails every sample, and the runner will stop and show the provider's reason instead of
writing a report of zeros.

## 1. Try it in two minutes (no recordings needed)

```bash
uv run python -m evals.check --data-dir evals/examples --no-consent
uv run python -m evals.run --feature voice_order --split dev --data-dir evals/examples --mode text
```

This needs `AWS_BEARER_TOKEN_BEDROCK` (a Bedrock API key) in `.env` (never printed) and runs the 10 synthetic example sentences
through the real parsing model. The examples are **only to see the tools work**: they were
written by hand, so never quote their numbers as results. Reports whose label starts with
`smoke-synthetic` come from them and are not results.

## 2. Collect real data

Targets per feature (half in `dev`, half in `test`), with who/what must be covered:

| Feature | Samples | Must include |
|---|---|---|
| Voice order (`voice_order`) | 100 | Hindi, Hinglish, English; 1–6 items; number words (ek, do, dedh, dhai, aadha); units (kilo, packet, litre, dozen); brand names; shop/street noise; **5+ different speakers**; cheap Android phones |
| Voice expense (`voice_log`) | 50 | amounts as digits and words ("do sau pachas"), "rupaye", "₹" |
| Voice sale (`voice_sale`) | 50 | a name, a 10-digit number said in groups, an amount |
| Product label (`label`) | 100 photos | Indian packs, Hindi + English text, glare, tilted, partly hidden |
| Shop banner (`banner`) | 40 photos | Hindi/English/regional script, GSTIN visible and not visible |
| Handwritten bill (`bill`) | 30 photos | real kirana bill pads |

Speech-to-text (`stt`) needs no data of its own: it reuses every voice recording above. Bedrock has no speech model yet, so run voice features with `--mode text` (parsing only) until a speech service is added.

**Rules that keep the numbers honest**

1. **One speaker, one split.** Everyone who speaks in `test` must not appear in `dev`
   (`check.py` and `make_sheet.py` enforce this). Otherwise the model looks better on `test`
   than it will for new users.
2. **Never tune on `test`.** `run.py` refuses to run it without `--final`, and logs every run to
   `reports/test-runs.log`. Use `dev` while improving; run `test` once for the final numbers.
3. **Mix scripted and natural.** Scripted sheets are quick and come pre-labelled, but people read
   more clearly than they speak. At least a third of voice samples should be real, unscripted
   orders that you label by hand; tag them `natural`.
4. **Consent first** (section 5). `"consent": true` is only set after the person agreed in writing.

### Scripted voice sheets (pre-labelled)

```bash
uv run python -m evals.make_sheet --feature voice_order --split dev --speaker asha --count 30
```

This writes `data/voice_order/dev/labels.jsonl` (answers already filled in) and
`sheet-asha.md` (the sentences to read: English, Hinglish and Devanagari Hindi in turn). The
speaker records each line and saves it under the file name shown, in `audio/`. After they have
signed the consent form, set `"consent": true` on their rows (or pass `--consent` when
generating). Then check what is still missing:

```bash
uv run python -m evals.check
```

### Photos and natural speech (labelled by hand)

Create `data/<feature>/<split>/labels.jsonl` with one JSON object per line and put the files
beside it (`images/…`, `audio/…`). Fields per feature:

```jsonc
// voice_order  (names: every acceptable spelling; quantity: the number as spoken)
{"id":"vo-nat-001","speaker":"ravi","audio":"audio/vo-nat-001.m4a","consent":true,"tags":["natural","noisy"],
 "transcript":"bhaiya do packet Parle-G aur ek kilo cheeni",
 "transcript_devanagari":"भैया दो पैकेट पारले जी और एक किलो चीनी",
 "items":[{"names":["Parle-G","Parle-G biscuit","पारले जी"],"quantity":2,"unit":"packet"},
          {"names":["sugar","cheeni","चीनी"],"quantity":1,"unit":"kilo"}]}
// voice_log
{"id":"vl-001","audio":"audio/vl-001.m4a","consent":true,"transcript":"sabzi pe 85 rupaye kharch kiye","amount":85,"category":"groceries"}
// voice_sale   (use null for something the speaker did not say)
{"id":"vs-001","audio":"audio/vs-001.m4a","consent":true,"transcript":"Rahul 9876543210 ne 450 ka saman liya","phone":"9876543210","name":"Rahul","amount":450}
// label
{"id":"lb-001","image":"images/lb-001.jpg","consent":true,"brand_name":"Parle","product_name":"Parle-G","net_weight":"100 g"}
// banner
{"id":"bn-001","image":"images/bn-001.jpg","consent":true,"shop_name":"Gupta Sweets","address":"Kamal Market, Dehradun","phone_number":"9876543210","gst_number":null}
// bill
{"id":"bl-001","image":"images/bl-001.jpg","consent":true,"line_items":[{"item_name":"Atta","quantity":5,"amount":200}],"total_amount":200}
```

`tags` are free text; the report breaks the main score down per tag (e.g. `hindi`, `noisy`,
`natural`, `hindi_numbers`, `glare`), which shows *where* the model is weak.

### Labelling guide (so two people label the same way)

- **Item name:** the product as the customer says it, without the quantity or unit. "do kilo
  cheeni" → name `cheeni`. List every spelling you'd accept in `names` (English, romanised
  Hindi, Devanagari); the scorer accepts any.
- **Quantity:** the number said. "dedh kilo" → 1.5, "aadha" → 0.5, "dhai" → 2.5, "ek dozen" → 1.
  The unit goes in `unit` and is **not** scored yet (how the app should treat "1.5 kilo" is a
  product decision for a later phase).
- **Brand only if said:** "Parle-G", not "Parle-G biscuit 100 g", unless the speaker said it.
- **Transcript:** exactly what was said, no corrections. Add `transcript_devanagari` for Hindi
  speech: a speech service may answer in either script and the scorer picks the matching one.
- **Missing values:** `null` when the speaker did not say it (never guess).
- **Photos:** copy text exactly as printed; `null` if not visible. Ambiguous? Drop the photo,
  don't guess.
- If you cannot decide a label, leave the sample out: a wrong label is worse than no label.

## 3. Run evaluations

```bash
uv run python -m evals.run --feature voice_order --split dev --label baseline
uv run python -m evals.run --feature stt         --split dev
uv run python -m evals.run --feature voice_order --split dev --mode text   # parsing only, from the labelled transcript
uv run python -m evals.run --feature label       --split dev --limit 20
```

`--mode full` (default for recordings) = recording → speech-to-text → parsing, which is what
users experience. `--mode text` isolates the parsing model, which tells you whether an error
came from hearing or from understanding. Results are cached by input, model and prompt version.

### What the numbers mean

| Feature | Main metric | Also reported |
|---|---|---|
| `stt` | `wer_ok` (sentences with zero word errors) | **WER**, **CER** (character error rate; fairer for Hindi) |
| `voice_order` | `exact_order`: every item, no extras, right quantities | item precision / recall / F1, quantity accuracy on matched items |
| `voice_log` | `amount_exact` | category match |
| `voice_sale` | `amount_exact` | phone exact, name match; a phone number the speaker never said counts as wrong |
| `label` / `banner` | `all_fields_exact` | each field exact and fuzzy; GSTIN format validity |
| `bill` | `total_exact` | line-item precision / recall, amount accuracy |

Also in every report: **model failure rate**, **latency p50/p95**, versions (models, prompt,
code commit), results **by tag**, and the 15 worst failures with expected vs got. Read the
failures: they show what to fix.

## 4. Workflow for a change

1. `evals.run … --split dev --label baseline` before touching anything; commit the report.
2. Change one thing (a prompt version, a model, a setting).
3. Re-run on `dev` with a new `--label`; compare with the baseline.
4. Keep it only if the main metric improves without making failure rate or latency worse.
5. When you have a candidate you will ship, run `--split test --final` **once** and record it.

Cost: each uncached sample is one to two model calls; a 100-sample voice-order run is about 200
calls. Repeat runs are free until something changes.

## 5. Consent (use before recording anyone)

Keep a signed or messaged-and-saved copy per person. Suggested wording (have it reviewed
before large-scale collection):

> **Voice and photo sample consent.** I agree that my voice recording(s) / photo(s) may be used
> by **\<your business name\>** only to test and improve the ordering and cataloguing features of
> the Priceback app. The files will be processed by an AI service (Amazon Bedrock) to measure accuracy,
> stored on **\<where\>** with limited access, and not sold or shared for any other purpose.
> I can ask for my samples to be deleted at any time by contacting **\<contact\>**. I am
> participating voluntarily.
> Name: ______  Phone: ______  Date: ______  Signature: ______

Photos of shopfronts and bills can show other people's details (phone numbers, names): get the
shopkeeper's consent, and crop or skip anything that is not needed. Never put real recordings
or photos into git (`data/` is ignored) or into a shared drive without access control.

## 6. Known limits (so you don't over-read the numbers)

- 100 samples gives roughly ±8–10 percentage points of uncertainty; treat differences under ~5
  points as noise. More data narrows it.
- Scripted sentences are easier than real speech; report scripted and natural results
  separately (use the tags).
- Quantity semantics ("1.5 kilo" vs "3 half-kilo packs") are not scored beyond the number.
- Catalogue matching (linking "cheeni" to the shop's "Sugar 1 kg") is Phase 3 and has its own
  evaluation there.
- Judges of correctness are the labels; two labellers disagreeing means the guide needs a rule.
