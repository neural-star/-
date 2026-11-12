"""Local-only runtime credentials. No endpoint returns or persists key material."""

from typing import Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, SecretStr

from . import providers
from .credentials import clear_session_groq_key, groq_key_status, set_groq_key

router = APIRouter(prefix="/api/credentials", tags=["Local credentials"])


class GroqKeyIn(BaseModel):
    api_key: SecretStr


class GroqKeyStatus(BaseModel):
    configured: bool
    source: Literal["environment", "session", "missing"]
    persistence: Literal["process"]
    applies_to: Literal["real"]
    connection_verified: Literal[False]


class GroqConnectionStatus(BaseModel):
    status: Literal["connected"]
    model: str
    model_available: Literal[True]
    checked_at: str
    scope: Literal["models_only"]


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/groq", response_model=GroqKeyStatus)
def read_groq_key(response: Response):
    no_store(response)
    return groq_key_status()


@router.post("/groq", response_model=GroqKeyStatus)
def configure_groq_key(item: GroqKeyIn, response: Response):
    no_store(response)
    return set_groq_key(item.api_key)


@router.post("/groq/clear", response_model=GroqKeyStatus)
def clear_groq_key(response: Response):
    no_store(response)
    return clear_session_groq_key()


@router.post("/groq/check", response_model=GroqConnectionStatus)
def check_groq_key(response: Response):
    no_store(response)
    return providers.check_groq_connection()
