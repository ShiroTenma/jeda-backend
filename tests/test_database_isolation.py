from app import db


def test_database_path_points_to_pytest_scratch_directory(tmp_path):
    # Check the path before opening a connection: this test cannot touch user data.
    assert db.DB_PATH.parent == tmp_path
    assert db.DB_PATH.name == "jeda-test.sqlite3"
