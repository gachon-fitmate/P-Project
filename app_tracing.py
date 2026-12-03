"""Shared Langfuse and LangSmith tracing with redacted inputs and outputs."""

import atexit
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from langfuse import Langfuse
from langfuse import observe as observe
from langfuse import propagate_attributes as propagate_attributes
from langfuse.openai import OpenAI as LangfuseOpenAI
from langfuse.types import MaskOtelSpansResult, OtelSpanPatch
from langsmith import Client as LangSmithClient
from langsmith.wrappers import wrap_openai
from pydantic import BaseModel, SecretBytes, SecretStr

load_dotenv(Path(__file__).resolve().parent / ".env", override=False)

_PRIVATE_KEYS = {
    "access_token",
    "authorization",
    "api_key",
    "secret_key",
    "password",
    "photo_url",
    "signedurl",
    "signed_url",
    "image_url",
    "image_path",
    "image_bucket",
    "storage_location",
}
_SECRETS = tuple(
    value
    for key, value in os.environ.items()
    if any(part in key.upper() for part in ("KEY", "TOKEN", "PASSWORD", "SECRET"))
    and len(value) >= 8
)


def redact(data):
    """Remove credentials and private media without mutating application state."""
    if isinstance(data, (SecretStr, SecretBytes, bytes)):
        return "[REDACTED]"
    if isinstance(data, BaseModel):
        data = data.model_dump(mode="python")
    if isinstance(data, dict):
        return {
            str(key): "[REDACTED]" if str(key).lower() in _PRIVATE_KEYS else redact(value)
            for key, value in data.items()
        }
    if isinstance(data, (list, tuple)):
        return [redact(value) for value in data]
    if isinstance(data, str):
        # SDK integrations sometimes provide serialized JSON instead of objects.
        try:
            decoded = json.loads(data)
        except ValueError, TypeError:
            decoded = None
        if isinstance(decoded, (dict, list)):
            return json.dumps(redact(decoded), ensure_ascii=False, default=str)
        for secret in _SECRETS:
            data = data.replace(secret, "[REDACTED]")
        data = re.sub(r"Bearer\s+[^\s\"']+", "Bearer [REDACTED]", data, flags=re.I)
        data = re.sub(r"data:image/[^\s\"']+", "[REDACTED IMAGE]", data)
        data = re.sub(r"https?://[^\s\"']*[?&]token=[^\s\"']+", "[REDACTED URL]", data)
        return data
    return data


def _mask(*, data, **kwargs):
    # Creation-time masking also prevents automatic uploads of private media.
    return redact(data)


def _mask_spans(*, params):
    return MaskOtelSpansResult(
        span_patches={
            identifier: OtelSpanPatch(
                set_attributes={
                    key: redact(value)
                    for key, value in span.attributes.items()
                    if isinstance(value, str)
                }
            )
            for identifier, span in params.spans.items()
        }
    )


TRACING_ENABLED = os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() not in {
    "false",
    "0",
    "no",
} and all(
    os.getenv(key, "").strip()
    for key in (
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "LANGFUSE_BASE_URL",
    )
)
langfuse = Langfuse(
    public_key=os.getenv("LANGFUSE_PUBLIC_KEY") or "disabled",
    secret_key=os.getenv("LANGFUSE_SECRET_KEY") or "disabled",
    tracing_enabled=TRACING_ENABLED,
    mask=_mask,
    mask_otel_spans=_mask_spans,
)

LANGSMITH_ENABLED = os.getenv("LANGSMITH_TRACING", "false").strip().lower() in {
    "true",
    "1",
    "yes",
} and bool(os.getenv("LANGSMITH_API_KEY", "").strip())

langsmith_client = (
    LangSmithClient(
        hide_inputs=redact,
        hide_outputs=redact,
        hide_metadata=redact,
    )
    if LANGSMITH_ENABLED
    else None
)


def create_openai_client(**kwargs):
    client = LangfuseOpenAI(**kwargs)

    if langsmith_client is not None:
        client = wrap_openai(
            client,
            tracing_extra={"client": langsmith_client},
        )

    return client


# 기존 파일의 `from app_tracing import OpenAI`와 호환
OpenAI = create_openai_client


def flush_traces():
    try:
        langfuse.flush()
    finally:
        if langsmith_client is not None:
            langsmith_client.flush()


atexit.register(flush_traces)


def graph_config():
    callbacks = []

    if TRACING_ENABLED:
        from langfuse.langchain import CallbackHandler

        callbacks.append(CallbackHandler())

    if langsmith_client is not None:
        from langchain_core.tracers.langchain import LangChainTracer

        callbacks.append(LangChainTracer(client=langsmith_client))

    config = {
        "run_name": "recommend-outfits-graph",
        "tags": ["p-project", "recommendation"],
    }
    if callbacks:
        config["callbacks"] = callbacks
    return config
