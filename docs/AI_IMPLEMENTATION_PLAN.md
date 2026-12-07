# Priceback — AI Implementation Plan

**Goal:** turn Priceback from "an app that calls AI APIs" into an AI product whose quality is
**measured, improving, and explainable**, so you can truthfully say something like:

> "Voice orders in Hindi/Hinglish are matched to the shop's catalogue with X% accuracy
> (up from Y%), measured on N real recordings, and every seller correction makes it better."

Everything below is ordered so that each step makes the next one possible. The single most
important idea: **measure first, then improve.** Without numbers, no change to a prompt or model
can be called an improvement.

Estimates assume one developer working full-time. They are rough.

---

## 1. Where the AI stands today

### 1.1 The seven AI features

| # | Feature | Endpoint | Models (NVIDIA NIM) | Output | Who checks the AI's work |
|---|---|---|---|---|---|
| 1 | Buyer voice order | `POST /orders/voice` | Whisper large-v3 → Llama 3.1 8B | list of `{requested_name, quantity}` | **Seller only**, after the order is already placed |
| 2 | Buyer voice expense | `POST /fallbacks/voice-log` | Whisper → Llama 3.1 8B | `{amount, category, description, confidence}` | Buyer (form is pre-filled) |
| 3 | Seller voice sale (udhar) | `POST /shadow-ledger/parse-voice` | Whisper → Llama 3.1 8B (+ regex fallback) | phone, name, amount, description + matched products | Seller (preview before saving) |
| 4 | Voice shop onboarding | `POST /prospects/scan-voice` | Whisper → Llama 3.1 8B | shop name, address, phone, GST | Shopkeeper (draft shop) |
| 5 | Product label scan | `POST /catalog/extract` | Llama 3.2 11B Vision | brand, product name, weight, confidence | Seller (form is pre-filled) |
| 6 | Shop banner scan | `POST /prospects/scan-banner` | Llama 3.2 11B Vision | shop name, address, phone, GST | Shopkeeper (draft shop) |
| 7 | Handwritten bill OCR | `POST /fallbacks/bill-ocr` | Llama 3.2 11B Vision | line items | User |

What's already right: the AI produces **drafts** that a person confirms (except #1, see below),
failures return a clear 502 and the manual path still works, and there are rate limits on every
AI endpoint.

### 1.2 Gaps found in the code

| Gap | Where | Why it matters |
|---|---|---|
| **No evaluation at all.** All tests run with AI switched off. | `tests/` | Nobody knows the accuracy. Any prompt/model change is a guess. |
| **Voice orders are never linked to catalogue products.** `create_order` keeps `product_id=None` for every voice item. | [order_service.py](../app/services/order_service.py), [orders.py](../app/api/v1/orders.py) | The seller has to match every line by hand. This is the biggest missed AI win. |
| **The buyer never sees what the AI understood.** The recording goes straight to an order. | buyer `ShopScreen.jsx` → `createVoiceOrder` | A wrong transcription becomes a wrong order on the seller's screen. |
| **Product matching for voice sales is substring/regex.** | `match_products_in_text` in [shadow_ledger.py](../app/api/v1/shadow_ledger.py) | "Parle G", "parle-ji", "पारले जी" all miss "Parle-G Biscuits". |
| **No structured output.** JSON is pulled out of free text with regexes. | `_parse_json` in all three service files | Random parse failures turn into 502s for the user. |
| **The same client and parser are copied three times.** | `speech_service.py`, `vision_ai_service.py`, `ocr_service.py` | Fixes must be made in three places; no central logging. |
| **Prompts are minimal.** No system prompt, no examples, no mention of Hinglish, Hindi number words or units; text-model calls don't set `temperature`. | [speech_service.py](../app/services/speech_service.py) | Small models need examples to be reliable, especially on mixed-language input. |
| **Whisper gets no hints.** No language, no vocabulary (shop's product names). | `transcribe_audio` | Brand names are the words most likely to be mis-heard. |
| **Nothing is recorded about AI calls.** No transcript, raw output, latency, model or prompt version is saved (the order doesn't even keep its transcript). | everywhere | Impossible to debug a bad order, compute cost, or build a dataset. |
| **Corrections are thrown away.** When a seller fixes an AI draft, the difference is lost. | all confirm flows | Free, perfectly labelled training/evaluation data is discarded. |
| **"Confidence" comes from the model itself.** | label/banner/voice-log prompts | LLM self-reported confidence is poorly calibrated; it shouldn't drive decisions alone. |
| **No consent/privacy notice for voice and photos.** | both apps | Required under India's DPDP Act 2023, and builds trust. |

Correction to an earlier statement: recordings are **not** stored today. `upload_audio()` exists in
`storage_service.py` but nothing calls it. Banner photos and product photos are stored.

---

## 2. Principles (why the plan is ordered this way)

1. **Measure before improving.** Build the evaluation set first, record the baseline, and judge
   every later change by it.
2. **AI drafts, humans decide.** Keep the person in control everywhere money, stock or a customer's
   record changes. Extend this to the one place it's missing (buyer voice orders).
3. **Every correction is data.** Store what the AI said next to what the human finally saved.
   This gives live accuracy numbers for free and, later, training data.
4. **Cheap and simple before big and clever.** Better prompts, structured output and smart
   matching usually beat a bigger model or fine-tuning, at a fraction of the cost. Only move up
   when the numbers say so.
5. **Decide with numbers, written down.** Each phase has a metric and a target; each model choice
   has a decision rule.

---

## 3. The plan

### Phase 0 — Foundations: one AI layer, structured output, call logging (≈1 week) — ✅ DONE

> **Status: implemented** in `app/ai/` (client, versioned prompts, schema-validated output with one repair retry, `AICall` records, `ai_call_id` on every AI response, transcript + call id kept on voice orders). 126 backend tests pass; verified on a real MongoDB 6.0.
>
> Two deliberate changes from the text below:
> 1. **Retries:** the OpenAI client already retries timeouts, 429 and 5xx with backoff, so retries are configured (`NVIDIA_MAX_RETRIES`, default 1) instead of hand-written. Our own code only does the one *repair* retry for invalid output.
> 2. **Guided JSON** is built but **off by default** (`NVIDIA_GUIDED_JSON=false`): support differs per hosted model and an unsupported parameter is an error, so it must be tried against the real endpoint with the Phase 1 eval runner first.
> 3. **Prompts are unchanged** (v1 = the exact text used before), so the Phase 1 baseline measures the original behaviour. Only `temperature=0` for text calls and output validation changed.

**What**

1. Create `app/ai/` and move the shared pieces there:
   - `client.py` — the single NVIDIA NIM client (today copied three times).
   - `structured.py` — `complete_json(prompt, schema, ...)`: asks for structured output, validates
     the result with a **Pydantic model**, retries once on a parse/validation failure with the
     error message included, and only then fails.
   - `prompts/` — every prompt as a versioned file, e.g. `voice_order.v2.txt`, with the version
     recorded on every call.
2. **Structured output:** request JSON-schema-constrained output from NIM (guided decoding via
   `extra_body={"nvext": {"guided_json": schema}}` on models that support it — verify on the hosted
   endpoint for each model). Keep the current tolerant parser as a fallback, then validate with
   Pydantic either way.
3. Set `temperature=0` (or 0.1) on every extraction call. Extraction should be repeatable.
4. **Retries with backoff** for timeouts / 429 / 5xx from NIM (max 2 retries, jittered), so short
   provider hiccups don't reach users as 502s.
5. **Log every AI call** to a new `ai_calls` collection:

   ```text
   AICall {
     id, feature ("voice_order" | "voice_log" | ...), user_id, shop_id,
     model, prompt_version, input_ref (transcript text / image hash, never raw audio),
     raw_output (truncated), parsed_output, parse_ok, error,
     latency_ms, tokens_in, tokens_out, created_at  (TTL: e.g. 90 days)
   }
   ```

   Return its `ai_call_id` in every AI response so later steps can link corrections to it.
6. Save the **transcript on the order** (`Order.transcript`, `Order.ai_call_id`) so a seller-facing
   bug report can be investigated.

**Why:** every later phase needs a single place to change prompts/models, reliable parsing, and
records of what the AI did. Logging is also what makes cost and latency visible.

**Why not the alternatives**

- *LangChain / LlamaIndex:* they add a large dependency and abstraction for what is a handful of
  single-shot calls. Plain code plus Pydantic is easier to read, test and debug here.
- *A hosted tracing tool (Langfuse, Helicone, etc.) right away:* good tools, and worth adding later,
  but a MongoDB collection you already run costs nothing, keeps user data in your own database,
  and is enough until traffic grows. The `AICall` shape maps cleanly onto those tools if you
  switch later.

**Done when:** all seven features go through `app/ai/`; parse failures are retried; every call
appears in `ai_calls`; existing tests still pass with AI off, plus new unit tests for the
structured-output fallback and retries (with a fake client).

---

### Phase 1 — Evaluation: golden datasets and an eval runner (≈1–2 weeks, mostly data collection) — 🟡 TOOLING DONE, DATA NEEDED

> **Status:** the tooling is built and tested (`evals/`: `run`, `check`, `make_sheet`, `probe`; scoring for all 7 features; caching; dev/test discipline; guide in `evals/README.md`). **Still needed from you:** the real recordings/photos and the baseline run.
>
> **Blocking discovery (2026-12-07):** running the tool against the live API showed that **all three default models are gone** — `meta/llama-3.1-8b-instruct` (retired 2026-08-26), `meta/llama-3.2-11b-vision-instruct` (retired 2026-11-05), and `openai/whisper-large-v3` (404; no speech model is served on that endpoint). Every AI feature currently fails with a 502. Smoke tests (10 synthetic sentences / 1 synthetic label — **not** results) of what the key can use: text `nvidia/nemotron-3.5-bolt-e4b` (~0.6 s, 60% exact orders, weak on "do/dedh"), `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning` (~2.3 s, 80%, a *reasoning* model that needs a larger `max_tokens`), `poolside/laguna-xs-2.1` (40%); vision `bolt-e4b` read a clean label correctly in 1 s (the 120B vision model took 40 s); Gemma models are listed but return 404 for this account. A model must be picked, and a speech provider chosen, before the baseline can be taken.

**What**

1. **Collect real examples** (with written consent from the people recorded):

   | Feature | Minimum set | Must cover |
   |---|---|---|
   | Voice order | 100 recordings | Hindi, Hinglish, English; 1–6 items; Hindi number words ("do", "dhai", "sava"); units (kg, packet, litre, "pao"); brand names; background noise (shop, street); 5+ different speakers; cheap Android phones |
   | Voice expense | 50 | amount spoken as words and digits; "₹", "rupaye", "sau", "hazaar" |
   | Voice sale | 50 | names, 10-digit numbers spoken in groups, amounts, items |
   | Label scan | 100 photos | Indian FMCG packs, Hindi + English text, glare, tilted, partial |
   | Banner scan | 40 | Hindi/English/regional scripts, GSTIN visible/not |
   | Bill OCR | 30 | real handwritten kirana pads |

   Sources: record yourself and friends first (fast), then 3–5 real shopkeepers. A shop's own
   catalogue is needed for the voice-order set (use a realistic 200–500-item kirana catalogue).

2. **Label them** in simple files under `evals/data/<feature>/` (audio/images + one
   `labels.jsonl`). Write a one-page labelling guide (e.g. "1 kg sugar" → item "sugar",
   quantity 1, unit kg; brand only if spoken).
3. **Split** into `dev` (use while improving) and `test` (only for final numbers). Never tune on
   `test`, or the numbers become fake.
4. **Metrics per feature:**

   | Feature | Metrics |
   |---|---|
   | Speech-to-text | WER and CER (character error rate is fairer for Hindi) |
   | Voice order parsing | item precision / recall / F1; quantity accuracy on matched items; **whole-order exact match** (the number that matters to users) |
   | Catalogue matching (Phase 3) | top-1 accuracy, top-3 accuracy, "correctly left unmatched" rate |
   | Voice expense / sale | amount exact-match, phone exact-match, name match, category accuracy |
   | Label / banner scan | per-field exact match after normalisation; GSTIN valid-format rate |
   | All | p50/p95 latency, parse-failure rate, cost per call |

5. **Eval runner:** `uv run python -m evals.run --feature voice_order --split dev` calls the real
   models (needs `NVIDIA_API_KEY`), saves raw outputs, and writes `evals/reports/<date>-<feature>.md`
   with metrics and the worst failures. Cache model outputs by input hash so re-scoring is free.
6. **Record the baseline** for the current prompts/models before changing anything.

**Why:** this is the gap an AI reviewer will notice first. It's also the only way to compare
prompts and models fairly and to catch regressions.

**Why not the alternatives**

- *LLM-as-judge:* useful for open-ended text, but every output here is structured (items,
  amounts, fields), so exact comparisons are cheaper, faster and more trustworthy. Use a judge
  only for free-text fields like `description` if needed.
- *Public benchmarks (e.g. general Hindi ASR sets):* they don't contain kirana vocabulary, shop
  noise or Hinglish ordering phrases, so they can't predict accuracy here. Your own small set
  beats a large unrelated one.
- *Running evals in CI on every push:* costs API money and needs the key in CI. Run them
  manually before merging AI changes; add a small nightly run later if wanted.

**Done when:** datasets exist with a dev/test split; the runner produces a report for all seven
features; baseline numbers are recorded in `evals/BASELINE.md`.

---

### Phase 2 — Learn from every correction (≈1 week)

**What**

1. New collection `ai_feedback`:

   ```text
   AIFeedback { ai_call_id, feature, ai_draft (parsed output), final (what the human saved),
                diff (per field / per item), outcome ("accepted" | "edited" | "rejected"),
                user_id, shop_id, created_at }
   ```

2. Capture it where people already confirm AI drafts (the frontend sends back `ai_call_id`
   with the final submission):
   - seller marks voice-order items available / not available, links products, sets prices;
   - seller edits the voice-sale preview before saving;
   - seller edits the scanned label before creating the product;
   - shopkeeper edits a scanned/voice draft shop before claiming it;
   - buyer edits a voice expense before saving.
3. **Live accuracy:** a script (later a small admin page) computing, per feature and per week,
   "accepted without edits" %, average fields edited, and the most common corrections.
4. Corrections that pass review can be **promoted into the eval set** (with consent), so the
   test data keeps matching real usage.

**Why:** it turns normal use into a continuous measurement, and every correction is a perfectly
labelled example. This "data flywheel" is the strongest signal of a real AI product.

**Why not the alternatives**

- *Thumbs-up / thumbs-down buttons:* people rarely press them, and they don't say *what* was
  wrong. The edit itself is richer and costs the user nothing extra.
- *Storing raw audio for everything:* heavier on privacy and storage. Transcripts + diffs are
  enough for most improvements; keep audio only with explicit opt-in (Phase 8).

**Done when:** all five confirm flows record feedback; the weekly report runs.

---

### Phase 3 — Match voice orders to the shop's catalogue (≈2 weeks) — biggest user-visible win

**What**

A shared `app/ai/matching.py` used by voice orders **and** voice sales (replacing
`match_products_in_text`):

1. **Normalise** the requested text: lowercase; strip units and quantities into separate fields;
   Hindi number words → numbers ("do" → 2, "dhai" → 2.5, "pao" → 0.25 kg); common spelling
   variants; **transliterate Devanagari to Latin** (Whisper often writes Hindi in Devanagari,
   while catalogues are usually in English).
2. **Find candidates** in the shop's catalogue, combining:
   - fuzzy string similarity (e.g. `rapidfuzz` token-set ratio) on name, brand and weight;
   - **per-shop aliases** learned from corrections (Phase 2: if a seller links "cheeni" to
     "Sugar 1kg" once, remember it);
   - **multilingual embeddings** of product names (a NIM embedding model, cached per product in
     MongoDB, recomputed when a product changes).
3. **Score and decide:**
   - high confidence → link `product_id` automatically (price and stock shown immediately);
   - medium → store the top 3 suggestions on the item; the seller taps one;
   - low → leave unmatched (today's behaviour).
   Thresholds are tuned on the Phase 1 dev set.
4. **Optional LLM tie-breaker** only when the top candidates are close: give the model the
   request plus 3–5 candidates and ask it to pick one or "none".
5. **Seller app:** show suggestions on each order line; the seller's choice becomes an alias
   and a feedback record.

**Why:** today every voice-order line is matched by hand, which makes voice ordering slower for
the seller than a typed order. Automatic matching makes the feature useful, enables real stock
checks and prices at order time, and is easy to show in a demo.

**Why not the alternatives**

- *Put the whole catalogue in the LLM prompt and let it choose:* slow and costly for 500+ items,
  breaks as catalogues grow, and the model can invent products. Used only as a tie-breaker on
  3–5 candidates, it's cheap and safe.
- *A vector database service (Atlas Vector Search, Pinecone, etc.):* a kirana catalogue is a few
  hundred to a few thousand items. Comparing a cached embedding against that list in memory takes
  milliseconds. A separate service adds cost and operations work for no gain at this size.
  Revisit if a shop has more than ~50k products.
- *Fine-tuning a model for matching:* there's no labelled data yet. Phase 2 creates it; consider
  fine-tuning after a few thousand corrections.

**Done when:** on the voice-order dev set, top-1 accuracy and "correctly left unmatched" meet
the targets in section 5 and beat the baseline; voice sales use the same matcher.

---

### Phase 4 — Better understanding of Hindi/Hinglish (≈1–2 weeks, guided by eval numbers)

> **Note from the first live runs:** "reasoning" models spend `max_tokens` on thinking and can return empty text with the current 300–500 token limits; give them a larger budget or disable thinking. Hindi number words ("do", "dedh") and "ek dozen" (1 or 12?) are the real error sources, so the few-shot examples should target them.

**What**

1. **Prompts:** add a system prompt that describes the domain (kirana shop in India, mixed
   Hindi/English, units, Hindi number words), **5–8 few-shot examples** taken from the dev set,
   and explicit rules (one item per product, don't invent items, keep brand names as spoken).
   Put the transcript inside clear delimiters and say it is data, not instructions.
2. **Whisper hints:** pass the language when known and, if the hosted endpoint supports it, a
   short `prompt` containing the shop's most-sold product names (vocabulary biasing). Measure WER
   with and without.
3. **Compare models on the eval set**, cheapest first:
   - text: current Llama 3.1 8B vs a 70B-class model (and any strong Indic-tuned model on NIM);
   - speech: current Whisper large-v3 vs Indian-language speech models (e.g. AI4Bharat
     IndicConformer, Sarvam's speech-to-text).
   **Decision rule:** choose the cheapest option within 2 points of the best on whole-order
   accuracy, with p95 latency under 6 s for the full voice-order pipeline.
4. **Two-step alternative** if parsing stays weak: first rewrite the transcript into clean
   English ("2 packet Parle-G, 1 kg sugar"), then parse. Keep it only if the eval improves.

**Why:** small models do well on extraction when given examples and constraints; that is far
cheaper than moving to a big model blindly. Comparing models on your own data is the only honest
way to pick one.

**Why not the alternatives**

- *Switching to a big general model straight away (e.g. a frontier model through another
  provider):* likely more accurate, but slower, costlier per call, and it moves user data to
  another vendor. Let the eval decide whether the gain is worth it.
- *Fine-tuning now (LoRA on a small model):* the right move later (with roughly 1–2k corrected
  examples from Phase 2), not before there's data.
- *Building or self-hosting your own speech model:* GPU servers and ML operations are a big
  ongoing cost; hosted APIs are the right choice at this stage.

**Done when:** a report shows baseline vs new on the **test** split for every changed feature,
and the chosen prompt/model versions are recorded.

---

### Phase 5 — Buyer confirms the voice order before it's sent (≈3–4 days)

**What**

1. New endpoint `POST /orders/voice/parse` (same rate limit): audio → transcript → items →
   catalogue matches → returns a **draft** with `ai_call_id`; it does not create an order.
2. Buyer app: after recording, show "Here's what we understood": items with matched product,
   price and stock; edit / remove / add; then **Place order** uses the normal order endpoint
   with the confirmed items (and `ai_call_id`).
3. Keep `POST /orders/voice` working for older app versions for a while, then remove it.

**Why:** today the AI's guess goes straight to the seller, which is the one place in the app
where nobody checks the AI before it matters. Confirmation fixes trust, removes wrong orders and
adds a second source of corrections (the buyer's edits).

**Why not the alternative:** *auto-placing with "undo"* is faster but lets wrong orders reach the
seller and the live socket before the buyer notices.

---

### Phase 6 — Confidence you can trust, and safety (≈1 week)

**What**

1. **Computed confidence** instead of (or combined with) the model's own number, from signals
   such as: match score, structured-output validity, whether numbers in the output appear in the
   transcript, transcript length/WER proxies. Calibrate on the dev set (the 0.8-confidence group
   should be right about 80% of the time).
2. **Use it in the apps:** high → pre-fill; low → highlight fields and ask the user to check.
3. **Safety checks on outputs:** amounts within sane bounds (e.g. a voice expense over ₹50,000
   asks for confirmation); phone numbers and GSTIN validated by format (GSTIN checksum);
   quantities capped (already partly done); never trust a product ID the model writes, only IDs
   from the matcher.
4. **Prompt-injection hygiene:** transcripts and OCR text are treated as data (delimited, never
   followed as instructions); outputs are schema-validated; the AI can never trigger an action by
   itself — a person always confirms (already true, keep it that way).

**Why:** uncalibrated confidence either annoys users with needless checks or hides real mistakes.
Bounds and validation stop the rare but costly errors (a wrong amount on someone's udhar).

---

### Phase 7 — Monitoring, cost and latency (≈3–4 days)

**What**

1. Aggregations over `ai_calls` and `ai_feedback`: per feature per day — calls, failure rate,
   parse-retry rate, p50/p95 latency, tokens and estimated cost, correction rate.
2. Expose them on a small admin-only endpoint, or connect a free dashboard (Metabase / Grafana)
   to MongoDB.
3. Alerts (log-based or a daily email/WhatsApp to you): failure rate above 5%, p95 latency above
   8 s, daily spend above a budget you set.

**Why:** once real users arrive, quality and cost drift (new products, new accents, provider
changes). Without monitoring you find out from angry shopkeepers.

**Why not the alternative:** *a full observability stack (Prometheus + Grafana + tracing)* is
heavy for one server; MongoDB aggregations cover the need now.

---

### Phase 8 — Privacy and consent (DPDP Act 2023) (≈3–4 days, plus a legal review)

**What**

1. **Consent before first use** of the microphone or AI photo scan: a short screen saying what is
   sent, to whom (NVIDIA's API), why, and how long it's kept. Store the consent (version + time)
   on the user.
2. **Retention:** keep transcripts and AI outputs for a limited time (e.g. 90 days, TTL index);
   **don't store audio** unless the user opts in to "help improve voice ordering"; delete a
   user's AI records when the account is deleted.
3. **Minimise:** mask phone numbers in logs; never send more than needed to the provider (images
   are already resized).
4. **Vendor check:** read NVIDIA's API data-use terms (whether inputs are retained or used for
   training) and mention it in the privacy notice.
5. **Eval data:** only from people who consented; store it outside the production database.

**Why:** voice and bill photos are personal data under India's DPDP Act 2023. A clear consent
step is a legal need and also increases trust and adoption.

---

### Phase 9 — Make it visible (≈2–3 days)

**What**

1. README "AI system" section: architecture diagram (recording → speech-to-text → parsing →
   catalogue matching → human confirmation → feedback → evaluation), models used, and **the eval
   results table** (baseline vs current on the test split).
2. A short **model card** per feature: purpose, model + prompt version, eval data description,
   metrics, known weaknesses (e.g. "heavy street noise", "regional languages other than Hindi").
3. A 2-minute demo video: Hinglish voice order → auto-matched items → seller accepts → correction
   becomes an alias → the next order matches automatically.
4. A short write-up of 2–3 decisions and what the data said (e.g. "few-shot prompts on the 8B
   model beat the 70B model's zero-shot accuracy at a quarter of the cost").

**Why:** reviewers, investors and interviewers judge AI projects on evidence: numbers,
trade-offs and an improvement loop, not on which model is called.

---

## 4. Timeline

| Weeks | Phase | Main output |
|---|---|---|
| 1 | 0 — Foundations | `app/ai/` layer, structured output, `ai_calls` logging |
| 1–3 | 1 — Evaluation (data collection runs in parallel with Phase 0) | datasets, eval runner, **baseline** |
| 3–4 | 2 — Corrections | `ai_feedback` in all confirm flows, weekly accuracy report |
| 4–6 | 3 — Catalogue matching | auto-linked voice orders, suggestions, aliases |
| 6–7 | 4 — Hinglish quality | better prompts, model comparison, chosen versions |
| 7 | 5 — Buyer confirmation | draft-then-place voice orders |
| 8 | 6 — Confidence & safety | calibrated confidence, output checks |
| 8 | 7 — Monitoring | cost / latency / accuracy dashboard + alerts |
| 8–9 | 8 — Privacy | consent screen, retention, vendor check |
| 9 | 9 — Showcase | README AI section, model cards, demo |

**Why this order:** foundations and evaluation come first because every other phase is judged by
them. Corrections come next because they start collecting data immediately and feed matching
(aliases) and later fine-tuning. Matching comes before model upgrades because it is the biggest
user-visible gain at the lowest cost. Privacy is listed late for engineering order only: if real
users' voices are being collected **before** week 8, do Phase 8's consent screen first.

**If time is short, do at least:** Phase 0 (logging + structured output), Phase 1 (baseline),
Phase 3 (matching) and Phase 9 (show the numbers). That is about four weeks and already makes it a
credible AI project.

---

## 5. Targets

Set the real targets after the baseline; these are starting guesses, not measurements.

| Metric (test split) | Starting target |
|---|---|
| Voice order: whole-order exact match | ≥ 70% |
| Voice order: item F1 | ≥ 0.85 |
| Catalogue matching: top-1 / top-3 | ≥ 80% / ≥ 95% |
| Matching: wrong auto-links | ≤ 2% (wrong is worse than unmatched) |
| Voice expense: amount exact match | ≥ 95% |
| Label scan: product name match | ≥ 85% |
| Parse failures (after retry) | ≤ 1% |
| Voice order pipeline p95 latency | ≤ 6 s |
| Live "accepted without edits" (from Phase 2) | rising month over month |

---

## 6. Risks

| Risk | Mitigation |
|---|---|
| Not enough real recordings | Start with your own and friends' voices; pay or incentivise a few shopkeepers; Phase 2 adds data from real use |
| Overfitting prompts to the dev set | Keep the test split untouched; refresh it with new real examples every few months |
| Provider changes or removes a model | Model name and prompt version are recorded per call; re-run evals before switching; keep the eval set provider-neutral |
| Cost growth | Rate limits (already in place), cost dashboard, cheapest-model-within-2-points rule, caching of embeddings |
| Wrong auto-matches hurt trust | Conservative high-confidence threshold; seller always sees and can change the match |
| Privacy complaint | Consent, retention limits and opt-in audio storage before scaling to real users |

---

## 7. Deliberately not recommended now, and why

| Idea | Why not now |
|---|---|
| Chatbot / "AI agent" for shopkeepers | Adds risk and cost without solving the core job (fast ordering and record-keeping). Shopkeepers need fewer taps, not a conversation. |
| RAG over the ledger ("ask your sales") | Nice demo, low daily value; simple charts answer the same questions more reliably. Revisit after the core features are measured. |
| LangChain / agent frameworks | The calls are simple and single-shot; frameworks would hide the logic you need to debug. |
| Fine-tuning today | No labelled data yet. Phase 2 collects it; reconsider at roughly 1–2k corrected examples. |
| Self-hosting models on GPUs | Large fixed cost and operations work for a product that hasn't found its volume yet. |
| A separate vector database | Catalogues are small; in-memory similarity over cached embeddings is enough. |

---

## 8. Decisions needed from you

1. **Budget:** monthly AI spend limit (for alerts and the model decision rule).
2. **Data collection:** who records the eval set, and the consent form wording.
3. **Audio retention:** never store, or store with opt-in for improvement?
4. **Provider openness:** stay NVIDIA-only, or allow comparing other providers (e.g. Indic speech
   models) in Phase 4?
5. **Regional languages:** Hindi/Hinglish only at first, or also e.g. Marathi, Gujarati, Tamil?
   (This changes the dataset and the speech-model choice.)
