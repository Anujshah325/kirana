import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import ConnectionFailure as PyMongoConnectionFailure
from fastapi.staticfiles import StaticFiles
from app.core.config import settings
from app.core.logging_config import get_logger, setup_logging
from app.core.exceptions import AppException, app_exception_handler
from app.api.v1.router import api_router
from app.core.database import init_db

setup_logging(settings.DEBUG)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    # Auth is a Bearer header, not cookies — and browsers reject
    # credentials with a "*" origin anyway.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.add_exception_handler(AppException, app_exception_handler)


@app.exception_handler(PyMongoConnectionFailure)
async def database_unavailable_handler(request: Request, exc: PyMongoConnectionFailure):
    """Database unreachable (network blip, failover, outage): a clear,
    retryable 503 instead of an opaque 500. The apps already show
    "try again" for 503."""
    logger.error("Database unavailable for %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "The service is temporarily unavailable. Please try again in a moment."},
    )
app.include_router(api_router, prefix=settings.API_V1_PREFIX)

# Serves product photos saved by storage_service.py's local dev
# fallback. In production with real S3 configured, this directory
# stays empty and photos are served straight from S3 instead.
os.makedirs(settings.MEDIA_ROOT, exist_ok=True)
app.mount(settings.MEDIA_URL_PREFIX, StaticFiles(directory=settings.MEDIA_ROOT), name="media")


@app.get("/health")
async def health_check():
    return {"status": "ok"}
