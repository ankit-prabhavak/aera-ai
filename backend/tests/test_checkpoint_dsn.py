"""checkpoint_dsn turns the SQLAlchemy asyncpg URL into a DSN that psycopg accepts."""

from types import SimpleNamespace

from app.services.workflow_service import checkpoint_dsn


def _dsn(url: str) -> str:
    return checkpoint_dsn(SimpleNamespace(database_url=url))  # type: ignore[arg-type]


def test_asyncpg_ssl_becomes_libpq_sslmode() -> None:
    assert _dsn("postgresql+asyncpg://u:pw@db.example:5432/aera?ssl=require") == (
        "postgresql://u:pw@db.example:5432/aera?sslmode=require"
    )


def test_encoded_password_is_preserved() -> None:
    assert _dsn("postgresql+asyncpg://aera_admin:p%40ss%2Fw%3Ard@db.example:5432/aera?ssl=require") == (
        "postgresql://aera_admin:p%40ss%2Fw%3Ard@db.example:5432/aera?sslmode=require"
    )


def test_url_without_query_only_changes_the_scheme() -> None:
    assert _dsn("postgresql+asyncpg://u:pw@localhost:5433/aera") == "postgresql://u:pw@localhost:5433/aera"


def test_other_query_parameters_are_kept() -> None:
    assert _dsn("postgresql+asyncpg://u:pw@db.example/aera?ssl=require&application_name=aera") == (
        "postgresql://u:pw@db.example/aera?sslmode=require&application_name=aera"
    )


def test_boolean_ssl_values_are_mapped() -> None:
    assert _dsn("postgresql+asyncpg://u:pw@h/aera?ssl=true").endswith("?sslmode=require")
    assert _dsn("postgresql+asyncpg://u:pw@h/aera?ssl=false").endswith("?sslmode=disable")