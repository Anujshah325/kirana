"""Per-request AI bookkeeping: who is calling, and which AICall records
this request produced (so an endpoint can return/attach `ai_call_id`).

Set up by the AI rate-limit dependencies (app.core.rate_limit), which run
on every AI endpoint, in the same task as the endpoint itself."""
import uuid
from contextvars import ContextVar

_state: ContextVar[dict | None] = ContextVar("ai_state", default=None)


def begin(user_id: uuid.UUID | None = None) -> None:
    _state.set({"user_id": user_id, "call_ids": []})


def _get() -> dict:
    state = _state.get()
    if state is None:  # scripts / evals: no request
        state = {"user_id": None, "call_ids": []}
        _state.set(state)
    return state


def user_id() -> uuid.UUID | None:
    return _get()["user_id"]


def add_call(call_id: uuid.UUID) -> None:
    _get()["call_ids"].append(call_id)


def last_call_id() -> uuid.UUID | None:
    ids = _get()["call_ids"]
    return ids[-1] if ids else None
