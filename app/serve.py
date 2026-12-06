"""Authenticated loopback launcher for a private HTTPS reverse proxy."""

from argparse import ArgumentParser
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


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    try:
        load_private_env(args.env_file)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
