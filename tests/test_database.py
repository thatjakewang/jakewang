from app.database import engine, with_psycopg_driver


def test_plain_postgresql_url_gets_psycopg3():
    url = with_psycopg_driver("postgresql://app:secret@localhost/db?client_encoding=utf8")
    assert url.drivername == "postgresql+psycopg"
    # Nothing else about the URL changes.
    assert (url.username, url.password, url.host, url.database) == (
        "app", "secret", "localhost", "db",
    )
    assert url.query == {"client_encoding": "utf8"}


def test_explicit_driver_is_left_alone():
    url = with_psycopg_driver("postgresql+psycopg2://app@localhost/db")
    assert url.drivername == "postgresql+psycopg2"


def test_engine_uses_psycopg3():
    assert engine.dialect.driver == "psycopg"
