# Smart Local Commerce & Shadow Ledger — Backend

FastAPI backend scaffold, structured so each of the 8 modules from the
product plan maps to a clear set of files.

## Project Structure

```
smart-commerce-backend/
├── app/
│   ├── main.py                    # FastAPI app entrypoint
│   ├── core/                      # Cross-cutting infrastructure
│   │   ├── config.py               # Settings (env vars)
│   │   ├── database.py             # Async SQLAlchemy engine/session
│   │   ├── security.py             # JWT + OTP generation
│   │   ├── redis_client.py         # Redis connection (OTP cache, Celery broker)
│   │   ├── exceptions.py           # Custom exception + handler
│   │   └── logging_config.py
│   ├── api/
│   │   ├── deps.py                 # get_db, get_current_user/seller/buyer
│   │   └── v1/                     # One router file per module
│   │       ├── router.py           # Aggregates all routers
│   │       ├── auth.py             # Module 1 — OTP auth
│   │       ├── users.py            # Module 1 — profiles
│   │       ├── shops.py            # Module 1 — shop + QR
│   │       ├── catalog.py          # Module 2 — AI cataloging
│   │       ├── orders.py           # Module 4/5 — ordering + Bucket System
│   │       ├── billing.py          # Module 5 — invoice + stock deduction
│   │       ├── payments.py         # Module 6 — Razorpay + cash
│   │       ├── ledger.py           # Module 6 — Sales/Expense Track
│   │       ├── fallbacks.py        # Module 7 — voice log, bill OCR
│   │       ├── shadow_ledger.py    # Module 7 — WhatsApp shadow ledger
│   │       └── notifications.py    # Module 8 — WebSocket order push
│   ├── models/                    # SQLAlchemy ORM (one file per entity)
│   ├── schemas/                   # Pydantic request/response contracts
│   ├── services/                  # Business logic + 3rd-party integrations
│   │   ├── vision_ai_service.py    # NVIDIA NIM Vision — product label extraction
│   │   ├── speech_service.py       # NVIDIA NIM Whisper STT + Llama 3.1 NLU
│   │   ├── ocr_service.py          # NVIDIA NIM Vision — handwritten bill OCR
│   │   ├── sms_service.py          # Fast2SMS Dev API — OTP delivery
│   │   ├── payment_service.py      # Razorpay
│   │   ├── whatsapp_service.py     # Meta Cloud API
│   │   └── qr_service.py           # Signed QR token generation
│   ├── workers/                   # Celery background jobs
│   │   ├── whatsapp_tasks.py       # Async WhatsApp send
│   │   └── reconciliation_tasks.py # Claims pending Shadow Ledger records
│   ├── websockets/
│   │   └── order_socket.py         # Per-shop connection manager
│   └── utils/
├── alembic/                       # DB migrations
├── tests/
├── pyproject.toml                 # Dependencies managed by uv
├── uv.lock
├── .env.example
├── Dockerfile
└── docker-compose.yml
```

## Module → Code Mapping

| Plan Module | Backend Location |
|---|---|
| 1. Onboarding & Identity | `models/user.py`, `models/shop.py`, `api/v1/auth.py`, `api/v1/shops.py`, `services/qr_service.py` |
| 2. AI-Powered Cataloging | `models/catalog.py`, `api/v1/catalog.py`, `services/vision_ai_service.py` |
| 3. Buyer Ordering | `api/v1/orders.py` (place_order, place_voice_order), `services/speech_service.py` |
| 4. Fulfillment & Billing | `api/v1/orders.py` (Bucket System), `api/v1/billing.py`, `services/billing_service.py` |
| 5. Payments & Ledger | `api/v1/payments.py`, `api/v1/ledger.py`, `models/ledger.py` |
| 6. Fallbacks (voice/OCR) | `api/v1/fallbacks.py`, `services/ocr_service.py` |
| 7. WhatsApp Shadow Ledger | `models/shadow_ledger.py`, `api/v1/shadow_ledger.py`, `services/whatsapp_service.py`, `workers/reconciliation_tasks.py` |
| 8. Real-time Notifications | `websockets/order_socket.py`, `api/v1/notifications.py` |

## Architecture Notes

- **Layering**: routers (`api/v1/`) stay thin — they handle HTTP concerns
  and call into `services/` for business logic. `services/` never imports
  from `api/`, so logic stays testable and reusable (e.g. a future admin
  tool or CLI can reuse the same service functions).
- **Atomicity**: `billing_service.finalize_bill_and_deduct_stock` uses a
  DB savepoint so bill calculation + stock deduction happen together —
  this matters if two buyers order the last unit of something at once.
- **Async throughout**: SQLAlchemy 2.0 async engine + `asyncpg`, matching
  FastAPI's async request handling.
- **Background jobs are separate from the request/response cycle**: the
  WhatsApp send and Shadow Ledger reconciliation both run via Celery so
  a slow external API call never blocks a user-facing request.

## What's real vs. what's a stub

**Fully wired**: auth (OTP + JWT), shop/QR generation and scanning,
catalog CRUD + AI extraction call, order placement (catalog/text/voice),
the Bucket System, atomic billing + stock deduction, Razorpay order
creation + webhook verification, cash payment marking, ledger read/write,
Shadow Ledger staging + WhatsApp trigger + auto-reconciliation on OTP
verify, WebSocket order push.

**Configured Integrations & Providers**:
- **AI & ML (NVIDIA NIM)**: Uses `meta/llama-3.2-11b-vision-instruct` for product package label extraction and handwritten pad bill OCR, `meta/llama-3.1-8b-instruct` for conversational NLU order/ledger parsing, and `openai/whisper-large-v3` for Hinglish speech-to-text audio transcription.
- **SMS / OTP Delivery**: Integrated with Fast2SMS Dev API OTP route (with automatic fallback logging when running locally without keys).
- **Push Notifications**: Firebase Cloud Messaging setup (`notification_service.py` stub ready for `firebase-admin`).

## Setup & Execution (via uv)

This project relies on **`uv`** for lightning-fast Python virtual environment and dependency management.

```bash
cp .env.example .env   # Fill in your NVIDIA_API_KEY, Fast2SMS key, etc.

# 1. Sync and install all dependencies into .venv
uv sync

# 2. Start local Postgres + Redis via Docker Compose
docker compose up -d db redis

# 3. Apply database schema migrations (Alembic)
uv run python -m alembic upgrade head

# 4. Start the FastAPI backend server
uv run python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 5. Start the Celery worker (in a separate terminal window)
uv run python -m celery -A app.workers.celery_app worker --loglevel=info --pool=solo

# 6. Run automated test suite
uv run pytest tests/ -v
```

Or run everything, including the API and worker, via Docker:

```bash
docker-compose up --build
```

API docs are auto-generated at `http://localhost:8000/docs` (featuring interactive JWT Bearer authorization with an 'Authorize' padlock button enabled via `HTTPBearer`).

## Before you build on this

1. **WhatsApp compliance**: `services/whatsapp_service.py` assumes a
   pre-approved Meta template (`shadow_ledger_invite`). Get this
   reviewed with your WhatsApp BSP (Gupshup/Twilio/Interakt) before
   relying on the Shadow Ledger as a growth loop — cold outbound to
   non-opted-in numbers isn't allowed.
2. **Dispute handling**: `mark_paid_cash` and the Bucket System's
   `AVAILABLE`/`NOT_AVAILABLE` marking are both self-reported by the
   seller with no buyer confirmation step. Decide on a dispute flow
   before launch.
3. **AI accuracy**: test `vision_ai_service.py` (label extraction) and
   `speech_service.py` (Hinglish STT) against real store photos/audio
   early — these are the two highest-uncertainty pieces of the whole
   system.
