"""Authenticated loopback launcher for a private HTTPS reverse proxy."""

from argparse import ArgumentParser
import logging
import os
from pathlib import Path

from dotenv import dotenv_values
import uvicorn


def load_private_env(path: Path) -> None:
    if not path.is_file():
        raise ValueError("The backend environment file does not exist.")
    values = dotenv_values(path, interpolate=False)
    token = (values.get("BACKEND_TOKEN") or "").strip()
    if not token or any(not 33 <= ord(char) <= 126 for char in token):
        raise ValueError("Set a valid BACKEND_TOKEN in the backend environment file.")
    os.environ.update({key: value for key, value in values.items() if value is not None})
    os.environ["BACKEND_TOKEN"] = token


def create_diagnostic_app():
    from app.main import app
    from app.monitoring_diagnostics import ScoringDiagnostics

    logger = logging.getLogger("jeda.monitoring")
    logger.handlers = logging.getLogger("uvicorn.error").handlers.copy()
    if not logger.handlers:
        logger.handlers = logging.getLogger("uvicorn").handlers.copy()
    logger.setLevel(logging.INFO)
    logger.propagate = not logger.handlers
    return ScoringDiagnostics(app)


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--diagnose-scoring", action="store_true", help="Log only FDS response statuses (no request details).")
    args = parser.parse_args()
    try:
        load_private_env(args.env_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    target = "app.serve:create_diagnostic_app" if args.diagnose_scoring else "app.main:app"
    uvicorn.run(target, host="127.0.0.1", port=8000, access_log=False, factory=args.diagnose_scoring)


if __name__ == "__main__":
    main()
