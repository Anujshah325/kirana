# Smart Local Commerce & Shadow Ledger — Backend

FastAPI backend powering the Smart Local Commerce Seller platform, featuring Amazon Bedrock AI integrations for instantaneous store onboarding, cataloging, speech recognition, and shadow ledger transaction parsing. Built on top of an asynchronous **MongoDB** document architecture using **Motor** and **Beanie ODM**.

## Project Structure

```
smart-commerce-backend/
├── app/
│   ├── main.py                    # FastAPI application entrypoint with MongoDB lifespan initialization
│   ├── core/                      # Cross-cutting infrastructure & configs
│   │   ├── config.py              # Settings & environment variable mapping (MONGODB_URL, DATABASE_NAME)
│   │   ├── database.py            # Async Motor MongoDB engine & Beanie Document initialization
│   │   ├── security.py            # JWT tokens & cryptographic OTP generation
│   │   ├── kv_store.py            # Expiring key/value store in MongoDB (login codes, counters)
│   │   ├── rate_limit.py          # Per-phone / per-user / per-IP limits (429 + Retry-After)
│   │   ├── exceptions.py          # Custom exception classes and HTTP handlers
│   │   └── logging_config.py
│   ├── api/
│   │   ├── deps.py                # Dependency injection: current user/seller/buyer lookups via Beanie
│   │   └── v1/                    # Module routers
│   │       ├── router.py          # Aggregator for all v1 endpoints
│   │       ├── prospects.py       # Instant AI Onboarding & Draft Preview mode (Signboard/Voice/QR)
│   │       ├── auth.py            # OTP authentication & Prospect-to-User conversion
│   │       ├── users.py           # User profiles & QR identification
│   │       ├── shops.py           # Storefront management & Payment QR standees
│   │       ├── catalog.py         # AI-powered product label scanning & inventory CRUD
│   │       ├── orders.py          # Buyer ordering (Catalog / Text / Conversational Voice)
│   │       ├── billing.py         # Atomic invoicing and inventory stock deduction
│   │       ├── payments.py        # Razorpay webhooks & OTC cash payment logging
│   │       ├── ledger.py          # Itemized revenue and sales tracking
│   │       ├── fallbacks.py       # Voice-assisted cash logs & physical pad OCR bills
│   │       ├── shadow_ledger.py   # Udhar/Credit tracking & WhatsApp verification loops
│   │       └── notifications.py   # WebSocket order push notification handlers
│   ├── models/                    # Beanie Document models (User, Shop, ShopProspect, Product, Order, etc.)
│   ├── schemas/                   # Pydantic data validation and API schemas
│   ├── services/                  # Core business logic & AI/external integrations
│   │   ├── vision_ai_service.py   # Bedrock vision — signboard banners & product packaging
│   │   ├── speech_service.py      # Bedrock text model — parsing spoken/typed orders and sales
│   │   ├── ocr_service.py         # Bedrock vision — physical ledger pad bill OCR
│   │   ├── storage_service.py     # Local media file storage & AWS S3 cloud persistence
│   │   ├── sms_service.py         # Fast2SMS API — SMS OTP delivery (with dev-fallback)
│   │   ├── payment_service.py     # Razorpay gateway integration + webhook signature check
│   │   ├── billing_service.py     # One-time billing with atomic stock deduction
│   │   ├── inventory_service.py   # Atomic, never-negative stock deduction
│   │   ├── whatsapp_service.py    # Meta WhatsApp Cloud API — Shadow ledger invitations
│   │   └── qr_service.py          # Cryptographic signed merchant QR tokens
│   ├── workers/                   # Plain async functions run via FastAPI BackgroundTasks
│   │   ├── whatsapp_tasks.py      # WhatsApp invite delivery (skipped when not configured)
│   │   └── reconciliation_tasks.py# Claims shadow transactions for a number on first OTP verify
│   ├── websockets/
│   │   └── order_socket.py        # Real-time WebSocket connection manager per shop
│   └── utils/
├── tests/                         # End-to-end pytest verification suite (with in-memory MongoMock)
├── pyproject.toml                 # Package configuration managed by uv
├── uv.lock
├── .env.example
└── README.md
```

## AI & ML Integrations (Amazon Bedrock)

All AI runs on **Amazon Bedrock** (the only provider), through Bedrock's OpenAI-compatible **bedrock-mantle** endpoint (`https://bedrock-mantle.<AWS_REGION>.api.aws/v1`) in `AWS_REGION` (default `ap-south-1`, Mumbai) with a Bedrock API key (`AWS_BEARER_TOKEN_BEDROCK`):

1. **Vision (`VISION_MODEL`, default `moonshotai.kimi-k2.5`)**:
   - **Store Signboard Scan**: reads storefront banners and visiting cards during onboarding (`POST /api/v1/prospects/scan-banner`) to extract Shop Name, GSTIN and Address.
   - **Cataloging**: reads photos of packaged goods to extract brand, product name and weight.
   - **Bill OCR**: reads physical billing pads into line items and a total.
2. **Text understanding (`BEDROCK_MODEL`, default `nvidia.nemotron-super-3-120b`)**:
   - Turns spoken or typed Hindi/English (Hinglish) text into structured data: order items, cash and udhar sales, expenses and shop details.
3. **Speech-to-text: not available yet.** Bedrock has no speech model, so uploaded voice recordings get a clear "please type it instead" message. Screens that turn speech into text in the browser (for example logging a sale) still work, because only the text is sent. Adding a speech service such as Amazon Transcribe is a separate step.

> **Check your models:** `uv run python -m evals.probe` calls each configured model once. Providers retire models, and every AI feature fails with a 502 when its model is gone. **Kimi K2.5 is "Legacy" on Bedrock with end of life on 2027-04-25**, so choose a newer vision model before then; changing `VISION_MODEL` in `.env` is all it takes.

### The AI layer (`app/ai/`)

Every AI feature goes through one shared layer:

- **One client** (`client.py`) for Amazon Bedrock, with SDK-level retries for timeouts / 429 / 5xx (`AI_MAX_RETRIES`).
- **Versioned prompts** (`prompts/<name>.v1.txt`): changing a prompt means a new version file, and every call records which version it used.
- **Validated output** (`structured.py`, `schemas.py`): replies are parsed as JSON and checked against a Pydantic schema; if the shape is wrong the model is asked **once** to correct itself, then the call fails with a 502 (the apps already show a clear message). `temperature` is 0 for extraction.
- **Every call is recorded** in the `ai_calls` collection (feature, model, prompt version, latency, tokens, parse result, retries, error) and expires after 90 days. Audio and images are stored only as a hash and size, never as content, and 10-digit numbers in transcripts are masked. AI responses include an `ai_call_id`, and voice orders keep their `transcript` and `ai_call_id`; this is what later lets a seller's correction be linked to what the AI said. Set `AI_CALL_LOGGING=false` to turn it off.

Roadmap and rationale: [docs/AI_IMPLEMENTATION_PLAN.md](docs/AI_IMPLEMENTATION_PLAN.md).

## Key Architectural Features

- **MongoDB Document Store & String UUIDs**: All core domain entities (`User`, `Shop`, `ShopProspect`, `Product`, `Order`, `Payment`, `LedgerEntry`, `PendingTransaction`) are structured as **Beanie Documents** backed by **Motor** asynchronous drivers. Document IDs remain stringified standard UUIDs (`uuid.uuid4()`), guaranteeing total backward compatibility with existing Progressive Web App (PWA) clients and offline caching logic without requiring hexadecimal object IDs.
- **Embedded Document Design**: Child entities such as line items within customer transactions are embedded directly into parent order documents (`OrderItem` models inside `Order`), eliminating complex multi-table SQL joins and ensuring atomic document reads and writes.
- **Instant Onboarding & Draft Preview Flow**: Merchants can create interactive draft storefronts (`ShopProspect`) using AI Voice or Signboard scanning without entering an OTP or logging in first. They can test adding real inventory items to their draft catalog; upon eventual OTP agreement and verification, all shop details, payment QR stickers, and created items transition atomically into their permanent verified account.
- **In-process Background Tasks**: Slow side effects (WhatsApp invites, Shadow Ledger reconciliation) run through FastAPI `BackgroundTasks` after the response is sent. There is no Celery worker, broker or Redis server.
- **Login codes & limits in MongoDB**: OTP codes, wrong-guess counters, resend cooldowns and rate-limit counters live in the `kv_store` collection (TTL index on `expires_at`), not process memory. Codes survive a restart, and several workers/containers can run side by side. Codes are stored **encrypted** (key derived from `JWT_SECRET_KEY`; rotating it just invalidates codes still pending).
- **Lock-out resistant login**: a code that is still valid is re-sent, not replaced (keeping its expiry and wrong-guess count), and the resend wait and the stricter hourly cap apply per number *and* IP. Someone else requesting codes for your number therefore can't invalidate the code you're typing or use up your allowance; the looser overall per-number cap only bounds SMS cost.
- **One account per phone number**: `users.phone_number` has a unique index. On first start after upgrading, numbers saved in old formats (`9876543210`, `98765-43210`) are rewritten to `+919876543210` (also in pending udhar records), and the old non-unique index is replaced. Accounts are never merged automatically: if two accounts turn out to share a number, the app refuses to start, changes nothing, and lists them; merge or delete the extras, then restart.
- **Rate limits** (all configurable in `.env`, `RATE_LIMIT_ENABLED=false` turns them off; over the limit returns 429 with `Retry-After`):

  | What | Default |
  |---|---|
  | Login codes per phone number, from one IP | 5 / hour (plus a 30 s resend wait) |
  | Login codes per phone number, overall | 30 / hour |
  | Login code requests per IP | 60 / hour |
  | Code checks per IP | 60 / 15 min (each code is also burned after 5 wrong guesses) |
  | AI calls per signed-in user (voice order, voice log, bill scan, voice sale) | 30 / 10 min |
  | AI calls per IP before login (label scan, banner/voice onboarding) | 60 / 10 min |

  Per-IP limits are generous because many mobile users share one IP. Behind a reverse proxy set `TRUST_PROXY_HEADERS=true` (done in `docker-compose.prod.yml`) and have the proxy send `X-Forwarded-For`, or every visitor counts as one IP. A ready nginx site is in [`deploy/nginx/priceback.conf`](deploy/nginx/priceback.conf) (forwarded IP, WebSockets, 16 MB uploads, no tokens in access logs).
- **Checking against a real MongoDB**: `uv run python scripts/check_real_mongo.py <mongodb-url> [--wait-ttl]` runs the upgrade migration, uniqueness, concurrency (code used once, counters exact), login/rate-limit and TTL checks in its own scratch database, which it drops afterwards. Run it against a copy of production before upgrading.

## Setup & Execution (Native Execution — No Docker Required)

This backend runs cleanly on standard servers (e.g., AWS EC2 Linux instances) or local workstations without requiring Docker containers, leveraging **`uv`** for lightning-fast Python dependency management and execution.

### 1. Prerequisites & Environment Setup

You need **MongoDB** (6.0+ recommended, local or Atlas) and [uv](https://docs.astral.sh/uv/). Nothing else — no Redis, no Celery.

```bash
cp .env.example .env
```

Then edit `.env`. At minimum set `MONGODB_URL`, and either `DEBUG=true` (local dev: OTPs are printed in the server log when SMS/email isn't configured) or a strong `JWT_SECRET_KEY` (the server refuses to start with `DEBUG=false` and a weak secret). Blank values use the defaults in `app/core/config.py`. Add `AWS_BEARER_TOKEN_BEDROCK` (a Bedrock API key) for the AI features — without it those endpoints return 502.

### 2. Install Dependencies via uv

```bash
uv sync
```

### 3. Run the API Server

*Note: Database collections and MongoDB indexes are initialized automatically by Beanie during application startup — no manual migration scripts are needed!*

```bash
uv run python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Or with Docker: `docker compose up --build` (development) / `docker compose -f docker-compose.prod.yml up -d --build` (production, behind Nginx). The API uses the `MONGODB_URL` from `.env`; the compose files also include a MongoDB service (`mongodb://db:27017`) if you want to use it.

### 4. Running Automated Verification Tests

The pytest suite uses an in-memory **MongoMock** driver (`mongomock-motor`) and never calls real SMS, email, AI, WhatsApp, S3 or Firebase services, whatever is in `.env`:

```bash
uv run --extra dev pytest -q
```

Interactive API documentation and testing UI are automatically available at **`http://localhost:8000/docs`**, featuring organized tags with **Prospects** (Onboarding) prioritized at the top of the interface and fully wired JWT Bearer authorization.
