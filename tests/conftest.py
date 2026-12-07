import pytest

from app import db


@pytest.fixture(autouse=True)
def isolate_application_database(tmp_path, monkeypatch):
    """Never let tests write to the database used by the running app."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "jeda-test.sqlite3")
