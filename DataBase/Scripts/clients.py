"""Supabase and Chroma connection factories configured by the project .env."""

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

import chromadb
import httpx
from chromadb.api import ClientAPI
from dotenv import load_dotenv
from supabase import Client, ClientOptions, create_client

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ConfigurationError(ValueError):
    """Missing or invalid .env/process settings. An operator problem, not user input."""


def _load_settings() -> None:
    # Existing process environment variables take priority over .env.
    load_dotenv(PROJECT_ROOT / ".env", override=False)


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value or value.startswith("your-"):
        raise ConfigurationError(f"Set {name} in the project .env or process environment.")
    return value


def get_supabase_client(*, timeout: float | None = None) -> Client:
    """Create an independent client; do not share mutable auth across users.

    Client construction alone does not verify remote access or table permissions.
    timeout (seconds) applies to database queries and Storage requests. Omit it to
    keep the library defaults (120 s and 20 s), e.g. for bulk image uploads.
    """
    _load_settings()
    url = _required("SUPABASE_URL")
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise ConfigurationError("SUPABASE_URL must be a valid http(s) project URL.")
    options = None
    if timeout is not None:
        # Supabase deprecates per-service timeout options; configure the shared http client.
        options = ClientOptions(httpx_client=httpx.Client(timeout=timeout))
    return create_client(url, _required("SUPABASE_KEY"), options=options)


@lru_cache(maxsize=1)
def get_chroma_client() -> ClientAPI:
    """Reuse one Chroma client per process. Restart after changing settings."""
    _load_settings()
    mode = os.getenv("CHROMA_MODE", "persistent").strip().lower()
    if mode == "persistent":
        path = Path(os.getenv("CHROMA_PATH", "./database/chroma_data"))
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return chromadb.PersistentClient(path=str(path.resolve()))
    if mode == "http":
        host = _required("CHROMA_HOST")
        try:
            port = int(os.getenv("CHROMA_PORT", "8000"))
        except ValueError:
            raise ConfigurationError("CHROMA_PORT must be an integer.") from None
        if not 1 <= port <= 65535:
            raise ConfigurationError("CHROMA_PORT must be between 1 and 65535.")
        ssl = os.getenv("CHROMA_SSL", "false").strip().lower()
        if ssl not in {"true", "false"}:
            raise ConfigurationError("CHROMA_SSL must be true or false.")
        return chromadb.HttpClient(host=host, port=port, ssl=ssl == "true")
    raise ConfigurationError("CHROMA_MODE must be persistent or http.")
