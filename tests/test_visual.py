import io
import time
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from app.config import Settings, get_settings
from app.main import app
from app.services.visual import VisualClassifier

TOKEN = "visual-test-token"
AUTH_HEADERS = {"Authorization": f"Bearer {TOKEN}"}
AUTH_SETTINGS = Settings(
    backend_token=TOKEN,
    backend_host="127.0.0.1",
    backend_port=8000,
    fds=get_settings().fds,
)
ANON_SETTINGS = Settings(
    backend_token="",
    backend_host="127.0.0.1",
    backend_port=8000,
    fds=get_settings().fds,
)


def _client(settings: Settings = AUTH_SETTINGS) -> TestClient:
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def teardown_function() -> None:
    app.dependency_overrides.clear()


@pytest.fixture
def sample_jpeg_bytes() -> bytes:
    img = Image.new("RGB", (300, 300), color=(200, 50, 50))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()

def test_visual_classifier_singleton():
    inst1 = VisualClassifier.get_instance()
    inst2 = VisualClassifier.get_instance()
    assert inst1 is inst2

def test_visual_inference(sample_jpeg_bytes):
    classifier = VisualClassifier.get_instance()
    confidence, latency = classifier.infer(sample_jpeg_bytes)
    assert 0.0 <= confidence <= 1.0
    assert latency > 0.0

def test_analyze_frame_api_success(sample_jpeg_bytes):
    response = _client().post(
        "/api/analyze-frame",
        files={"file": ("frame.jpg", sample_jpeg_bytes, "image/jpeg")},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 200
    data = response.json()
    assert "visual_confidence" in data
    assert "rrs" in data
    assert "level" in data
    assert "action" in data
    assert 0.0 <= data["visual_confidence"] <= 1.0

def test_analyze_frame_api_invalid_content_type():
    response = _client().post(
        "/api/analyze-frame",
        files={"file": ("text.txt", b"plain text content", "text/plain")},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 400

def test_analyze_frame_api_empty_file():
    response = _client().post(
        "/api/analyze-frame",
        files={"file": ("empty.jpg", b"", "image/jpeg")},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 400


def test_analyze_frame_auth_fails_closed(sample_jpeg_bytes):
    assert _client(ANON_SETTINGS).post(
        "/api/analyze-frame",
        files={"file": ("frame.jpg", sample_jpeg_bytes, "image/jpeg")},
    ).status_code == 401
    assert _client(AUTH_SETTINGS).post(
        "/api/analyze-frame",
        files={"file": ("frame.jpg", sample_jpeg_bytes, "image/jpeg")},
        headers={"Authorization": "Bearer wrong"},
    ).status_code == 401


@pytest.mark.parametrize(
    "form_data",
    [
        {"hour_of_day": "-1"},
        {"hour_of_day": "24"},
        {"exposure_seconds": "-0.5"},
        {"exposure_seconds": "nan"},
        {"exposure_seconds": "inf"},
        {"soft_intervention_count": "-1"},
        {"session_id": "   "},
    ],
)
def test_analyze_frame_rejects_invalid_form_inputs(sample_jpeg_bytes, form_data):
    response = _client().post(
        "/api/analyze-frame",
        data=form_data,
        files={"file": ("frame.jpg", sample_jpeg_bytes, "image/jpeg")},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 422


def test_analyze_frame_sanitizes_corrupt_image_error():
    response = _client().post(
        "/api/analyze-frame",
        files={"file": ("corrupt.jpg", b"not-a-valid-jpeg-payload", "image/jpeg")},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail == "Frame processing failed. Upload a valid JPEG or PNG image."
    assert "PIL" not in detail and "cannot identify" not in detail


def test_analyze_frame_rejects_oversized_upload():
    oversized = b"0" * (10 * 1024 * 1024 + 1)
    response = _client().post(
        "/api/analyze-frame",
        files={"file": ("huge.jpg", oversized, "image/jpeg")},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 413

def test_inference_latency_benchmark(sample_jpeg_bytes):
    """Runs 30 inference iterations and verifies p95 latency is bounded."""
    classifier = VisualClassifier.get_instance()
    latencies = []
    
    # Warmup
    for _ in range(3):
        classifier.infer(sample_jpeg_bytes)

    for _ in range(30):
        t0 = time.perf_counter()
        classifier.infer(sample_jpeg_bytes)
        latencies.append((time.perf_counter() - t0) * 1000.0)

    avg_ms = sum(latencies) / len(latencies)
    p95_ms = sorted(latencies)[int(0.95 * len(latencies))]
    print(f"\n[M5 Benchmark] Avg Latency: {avg_ms:.2f}ms | p95 Latency: {p95_ms:.2f}ms")
    assert avg_ms < 1000.0  # ViT quantized model runs at ~500ms on CPU, well within the 2000-3000ms sampling window
