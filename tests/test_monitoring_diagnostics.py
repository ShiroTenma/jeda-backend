import logging

from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route
from starlette.testclient import TestClient

from app.monitoring_diagnostics import ScoringDiagnostics


def test_only_scoring_status_is_logged_without_request_details(caplog):
    async def reject(_request):
        return Response(status_code=401)

    app = Starlette(routes=[Route("/api/analyze-behavior", reject, methods=["POST"])])
    with caplog.at_level(logging.INFO, logger="jeda.monitoring"):
        client = TestClient(ScoringDiagnostics(app))
        assert client.post("/api/analyze-behavior?private-fixture=query", headers={"Authorization": "Bearer sample-fixture"}, content="payload-fixture").status_code == 401
        assert client.get("/health").status_code == 404
    records = [r.getMessage() for r in caplog.records if r.name == "jeda.monitoring"]
    assert records == ["FDS POST /api/analyze-behavior status=401"]
