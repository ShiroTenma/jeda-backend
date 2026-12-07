import pytest
from app.schemas.cognitive import CognitivePromptRequest
from app.services.cognitive import CognitiveInterventionService, FALLBACK_MESSAGES

@pytest.mark.asyncio
async def test_fallback_message_when_no_api_key():
    service = CognitiveInterventionService(api_key="")
    req = CognitivePromptRequest(risk_level="HIGH")
    res = await service.generate_message(req)
    assert res.source == "fallback"
    assert res.message == FALLBACK_MESSAGES["HIGH"]

@pytest.mark.asyncio
async def test_fallback_message_when_invalid_key_or_timeout():
    # Service with invalid key falls back cleanly
    service = CognitiveInterventionService(api_key="sk-or-invalid-test-key")
    req = CognitivePromptRequest(risk_level="ELEVATED")
    res = await service.generate_message(req)
    assert res.source == "fallback"
    assert res.message == FALLBACK_MESSAGES["ELEVATED"]

def test_api_endpoint_returns_fallback_safely():
    from fastapi.testclient import TestClient
    from app.config import Settings, get_settings
    from app.main import app

    token = "cognitive-test-token"
    app.dependency_overrides[get_settings] = lambda: Settings(
        backend_token=token,
        backend_host="127.0.0.1",
        backend_port=8000,
        fds=get_settings().fds,
    )
    try:
        client = TestClient(app)
        response = client.post(
            "/api/cognitive-message",
            json={"risk_level": "HIGH", "trigger": "sustained_visual_risk", "max_sentences": 1},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200
        data = response.json()
        assert "message" in data
        assert data["source"] in ("fallback", "ai")
        assert len(data["message"]) > 0
    finally:
        app.dependency_overrides.clear()


def test_cognitive_endpoint_fails_closed_without_valid_token():
    from fastapi.testclient import TestClient
    from app.config import Settings, get_settings
    from app.main import app

    payload = {"risk_level": "HIGH", "trigger": "sustained_visual_risk", "max_sentences": 1}
    app.dependency_overrides[get_settings] = lambda: Settings(
        backend_token="",
        backend_host="127.0.0.1",
        backend_port=8000,
        fds=get_settings().fds,
    )
    try:
        client = TestClient(app)
        assert client.post("/api/cognitive-message", json=payload).status_code == 401
        app.dependency_overrides[get_settings] = lambda: Settings(
            backend_token="configured-token",
            backend_host="127.0.0.1",
            backend_port=8000,
            fds=get_settings().fds,
        )
        assert client.post("/api/cognitive-message", json=payload).status_code == 401
        assert client.post(
            "/api/cognitive-message",
            json=payload,
            headers={"Authorization": "Bearer wrong"},
        ).status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_normal_and_unknown_risk_level_fallback():
    service = CognitiveInterventionService(api_key="")
    normal_res = await service.generate_message(CognitivePromptRequest(risk_level="NORMAL"))
    unknown_res = await service.generate_message(CognitivePromptRequest(risk_level="UNKNOWN_LEVEL"))

    assert normal_res.source == "fallback"
    assert normal_res.message == FALLBACK_MESSAGES["NORMAL"]
    assert unknown_res.source == "fallback"
    assert unknown_res.message == FALLBACK_MESSAGES["NORMAL"]


@pytest.mark.asyncio
async def test_mocked_openrouter_success_selects_visual_vs_behavioral_prompt(monkeypatch):
    from unittest.mock import MagicMock

    captured_prompts = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            captured_prompts.append(json["messages"][0]["content"])
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "choices": [{"message": {"content": '"Step away from the screen right now."'}}]
            }
            return resp

    monkeypatch.setattr("app.services.cognitive.httpx.AsyncClient", FakeAsyncClient)
    service = CognitiveInterventionService(api_key="sk-test-valid")

    visual_res = await service.generate_message(
        CognitivePromptRequest(risk_level="ELEVATED", trigger="sustained_visual_risk")
    )
    behavioral_res = await service.generate_message(
        CognitivePromptRequest(risk_level="ELEVATED", trigger="doomscrolling_fds")
    )

    assert visual_res.source == "ai"
    assert visual_res.message == "Step away from the screen right now."
    assert behavioral_res.source == "ai"
    assert "NSFW" in captured_prompts[0]
    assert "doomscrolling" in captured_prompts[1]
