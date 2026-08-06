# Smart Local Commerce & Shadow Ledger — Backend

FastAPI backend server and background job processor powering the Smart Local Commerce Seller platform, featuring state-of-the-art NVIDIA NIM AI integrations for instantaneous store onboarding, cataloging, speech recognition, and shadow ledger transaction parsing. Built on top of an asynchronous **MongoDB** document architecture using **Motor** and **Beanie ODM**.

## Project Structure

```
smart-commerce-backend/
├── app/
│   ├── main.py                    # FastAPI application entrypoint with MongoDB lifespan initialization
│   ├── core/                      # Cross-cutting infrastructure & configs
│   │   ├── config.py              # Settings & environment variable mapping (MONGODB_URL, DATABASE_NAME)
│   │   ├── database.py            # Async Motor MongoDB engine & Beanie Document initialization
│   │   ├── security.py            # JWT tokens & cryptographic OTP generation
│   │   ├── redis_client.py        # Redis connection management (OTP cache & worker queue)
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
│   │   ├── vision_ai_service.py   # NVIDIA NIM Vision — signboard banners & product packaging
│   │   ├── speech_service.py      # NVIDIA NIM Whisper STT + Llama 3.1 NLU parsing
│   │   ├── ocr_service.py         # NVIDIA NIM Vision — physical ledger pad bill OCR
│   │   ├── storage_service.py     # Local media file storage & AWS S3 cloud persistence
│   │   ├── sms_service.py         # Fast2SMS API — SMS OTP delivery (with dev-fallback)
│   │   ├── payment_service.py     # Razorpay gateway integration
│   │   ├── whatsapp_service.py    # Meta WhatsApp Cloud API — Shadow ledger invitations
│   │   └── qr_service.py          # Cryptographic signed merchant QR tokens
│   ├── workers/                   # Async Celery background worker queues
│   │   ├── celery_app.py          # Celery configuration and module discovery
│   │   ├── whatsapp_tasks.py      # Background WhatsApp notification delivery
│   │   └── reconciliation_tasks.py# Automatically claims shadow transactions via MongoDB on OTP verify
│   ├── websockets/
│   │   └── order_socket.py        # Real-time WebSocket connection manager per shop
│   └── utils/
├── tests/                         # End-to-end pytest verification suite (with in-memory MongoMock)
├── pyproject.toml                 # Package configuration managed by uv
├── uv.lock
├── .env.example
└── README.md
```

## AI & ML Integrations (Powered by NVIDIA NIM)

The platform utilizes three specialized **NVIDIA NIM (NVIDIA Inference Microservices)** models sharing an OpenAI-compatible interface via a single API key:

1. **Vision & OCR AI (`meta/llama-3.2-11b-vision-instruct`)**:
   - **Store Signboard Scan**: Automatically reads storefront banners, posters, and visiting cards during initial onboarding (`POST /api/v1/prospects/scan-banner`) to instantly extract Shop Name, GSTIN, and Address.
   - **Proactive Cataloging**: Scans photos of packaged goods and store shelves to extract brand names, quantities, and pricing for automated catalog entry.
   - **Receipt & Pad OCR**: Parses handwritten physical billing pads into structured digital line items.
2. **Speech-to-Text Transcription (`openai/whisper-large-v3`)**:
   - **Voice Dictation Onboarding**: Transcribes spoken merchant store introductions (`POST /api/v1/prospects/scan-voice`). Highly optimized for Indian dialects and Hindi/English code-switching (Hinglish).
   - **Voice Cash & Udhar Sales**: Transcribes conversational daily trade logging.
3. **Natural Language Understanding & Parsing (`meta/llama-3.1-8b-instruct`)**:
   - Converts colloquial transcribed text into strict Pydantic database schemas (extracting shop name, mobile numbers, items sold, and credit amounts).

## Key Architectural Features

- **MongoDB Document Store & String UUIDs**: All core domain entities (`User`, `Shop`, `ShopProspect`, `Product`, `Order`, `Payment`, `LedgerEntry`, `PendingTransaction`) are structured as **Beanie Documents** backed by **Motor** asynchronous drivers. Document IDs remain stringified standard UUIDs (`uuid.uuid4()`), guaranteeing total backward compatibility with existing Progressive Web App (PWA) clients and offline caching logic without requiring hexadecimal object IDs.
- **Embedded Document Design**: Child entities such as line items within customer transactions are embedded directly into parent order documents (`OrderItem` models inside `Order`), eliminating complex multi-table SQL joins and ensuring atomic document reads and writes.
- **Instant Onboarding & Draft Preview Flow**: Merchants can create interactive draft storefronts (`ShopProspect`) using AI Voice or Signboard scanning without entering an OTP or logging in first. They can test adding real inventory items to their draft catalog; upon eventual OTP agreement and verification, all shop details, payment QR stickers, and created items transition atomically into their permanent verified account.
- **Asynchronous Background Processing**: External API calls (WhatsApp Cloud API, SMS delivery, Shadow Ledger claims) are offloaded to asynchronous background worker processes so user-facing REST endpoints respond instantly.

## Setup & Execution (Native Execution — No Docker Required)

This backend runs cleanly on standard servers (e.g., AWS EC2 Linux instances) or local workstations without requiring Docker containers, leveraging **`uv`** for lightning-fast Python dependency management and execution.

### 1. Prerequisites & Environment Setup

Ensure you have **MongoDB** (6.0+ recommended) and (optionally) Redis installed natively on your OS or server.

```bash
cp .env.example .env   # Configure your MONGODB_URL, REDIS_URL, and NVIDIA_API_KEY
```

### 2. Install Dependencies via uv

```bash
uv sync
```

### 3. Run the Application Servers (In Terminal / Server Process Manager)

*Note: Database collections and MongoDB indexes are initialized automatically by Beanie during application startup — no manual migration scripts are needed!*

**Terminal 1 — Start the FastAPI Backend Server:**
```bash
uv run python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 2 — Start the Celery Background Worker:**
```bash
uv run python -m celery -A app.workers.celery_app worker --loglevel=info --pool=solo
```

### 4. Running Automated Verification Tests

The pytest suite leverages an in-memory **MongoMock** driver (`mongomock-motor`), allowing the entire 100% test suite to execute in under 1 second without modifying real database files:

```bash
uv run --extra dev pytest tests/ -v
```

Interactive API documentation and testing UI are automatically available at **`http://localhost:8000/docs`**, featuring organized tags with **Prospects** (Onboarding) prioritized at the top of the interface and fully wired JWT Bearer authorization.
