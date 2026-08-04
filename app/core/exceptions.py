from fastapi import Request
from fastapi.responses import JSONResponse


class AppException(Exception):
    """Raise this anywhere in the service layer for a controlled,
    client-facing error instead of letting a raw exception bubble up."""

    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail


async def app_exception_handler(request: Request, exc: AppException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
