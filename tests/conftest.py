import os
import tempfile

# Configure the environment before the application modules are imported.
_tmp = tempfile.mkdtemp()
os.environ.update(
    APP_ENV="test",
    DATABASE_URL=f"sqlite:///{_tmp}/test.db",
    BROKER_URL="memory://",
    API_KEYS="acme:acme-key,globex:globex-key",
    LLM_PROVIDER="mock",
    RATE_LIMIT_PER_MINUTE="1000",
    TASK_RETRY_BASE_S="0",
    WORKER_METRICS_PORT="0",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.worker.celery_app import celery  # noqa: E402

celery.conf.task_always_eager = True
celery.conf.task_eager_propagates = False


@pytest.fixture(autouse=True)
def _fresh_db():
    db.reset_engine()
    db.create_all()
    from app.models import Base

    yield
    Base.metadata.drop_all(db.get_engine())


@pytest.fixture
def client():
    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


ACME = {"X-API-Key": "acme-key"}
GLOBEX = {"X-API-Key": "globex-key"}

GOOD_INVOICE = """Invoice #INV-2024-0042
From: Northwind Components GmbH
VAT ID: DE811569869
Date: 2026-08-14
Due: 2026-09-13
Currency: EUR
2 x Industrial sensor @ 149.50 = 299.00
10 x Mounting bracket @ 4.20 = 42.00
Subtotal: 341.00
Tax: 64.79
Total: 405.79
"""

BAD_TOTAL_INVOICE = GOOD_INVOICE.replace("Total: 405.79", "Total: 450.00")
