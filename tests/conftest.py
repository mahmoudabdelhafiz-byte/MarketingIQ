import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from marketingiq.domain.models import Base


@pytest.fixture(autouse=True)
def _no_live_gravatar(monkeypatch):
    """Production wiring asks Gravatar; tests never reach the network."""
    monkeypatch.setenv("GRAVATAR_LOOKUP", "false")


@pytest.fixture
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as database_session:
        yield database_session
