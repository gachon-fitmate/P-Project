"""Synthetic tracing audit: real Langfuse export, mocked OpenAI and graph services.

Run from the repository root: python -m scripts.check_langfuse
No OpenAI charges or wardrobe reads/writes. Prints only audit results and a trace URL.
"""

import json
import time
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import httpx
from pydantic import SecretStr

from app_tracing import TRACING_ENABLED, OpenAI, langfuse
from Recommendation.graph import _STEPS, recommend
from Recommendation.schemas import RecommendationRequest, RecommendationResponse


def main():
    if not TRACING_ENABLED:
        raise SystemExit("Set LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY and LANGFUSE_BASE_URL.")
    response_body = {
        "id": "resp_synthetic",
        "object": "response",
        "created_at": 0,
        "status": "completed",
        "model": "gpt-4.1-mini",
        "output": [
            {
                "id": "msg_synthetic",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [
                    {"type": "output_text", "text": "Synthetic wardrobe intent", "annotations": []}
                ],
            }
        ],
        "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    }
    trace_ids = []

    def intent(state):
        trace_ids.append(langfuse.get_current_trace_id())
        with OpenAI(
            api_key="synthetic-not-a-real-key",
            http_client=httpx.Client(
                transport=httpx.MockTransport(
                    lambda request: httpx.Response(200, json=response_body)
                )
            ),
        ) as client:
            result = client.responses.create(model="gpt-4.1-mini", input=state["query"])
        return {"intent": result.output_text}

    nodes = {name: (lambda state: {}) for name in (*_STEPS, "load_selected_clothing")}
    nodes["review_intent"] = lambda state: {"is_outfit_request": True}
    nodes["request_reentry"] = lambda state: {}
    nodes["analyze_intent"] = intent
    nodes["save_recommendation"] = lambda state: {
        "response": RecommendationResponse(
            recommendation_id=uuid4(),
            outfits=[],
        )
    }
    user = SimpleNamespace(id=uuid4(), access_token=SecretStr("SYNTHETIC_PRIVATE_TOKEN"))
    with patch("Recommendation.nodes.recommendation_nodes", nodes):
        result = recommend(user, RecommendationRequest(query="Synthetic tracing smoke test"))
    assert result.outfits == []
    langfuse.flush()
    trace_id = trace_ids[0]
    observations = []
    for _ in range(10):
        observations = langfuse.api.observations.get_many(
            trace_id=trace_id,
            fields="core,basic,io,model,usage,metadata",
            limit=100,
        ).data
        if len(observations) >= 10:
            break
        time.sleep(2)
    serialized = json.dumps([item.model_dump(mode="json") for item in observations])
    assert "SYNTHETIC_PRIVATE_TOKEN" not in serialized
    roots = [item for item in observations if item.name == "recommend-outfits"]
    generations = [item for item in observations if str(item.type).upper() == "GENERATION"]
    assert roots and generations, "Missing root or OpenAI generation"
    assert generations[0].parent_observation_id, "Generation must be nested"
    by_id = {item.id: item for item in observations}
    assert by_id[generations[0].parent_observation_id].name == "analyze_intent"
    assert set(_STEPS).issubset({item.name for item in observations})
    assert roots[0].input and roots[0].output
    assert generations[0].model == "gpt-4.1-mini"
    assert generations[0].usage_details, "Missing token usage"
    print(
        f"PASS: {len(observations)} observations; nested generation, model, usage and redaction verified."
    )
    print(langfuse.get_trace_url(trace_id=trace_id))


if __name__ == "__main__":
    main()
