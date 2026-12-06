"""Optional status-only trace for live behavioral scoring."""

import logging

from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("jeda.monitoring")


class ScoringDiagnostics:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != "/api/analyze-behavior":
            await self.app(scope, receive, send)
            return

        async def trace(message: Message) -> None:
            if message["type"] == "http.response.start":
                logger.info("FDS POST /api/analyze-behavior status=%d", message["status"])
            await send(message)

        await self.app(scope, receive, trace)
