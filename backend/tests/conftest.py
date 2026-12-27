import os
import sys
import tempfile
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="readvibe-test-")
os.environ["READVIBE_DATABASE_URL"] = os.environ.get("READVIBE_TEST_DATABASE_URL") or f"sqlite:///{Path(_tmp, 'test.db').as_posix()}"  # set the test URL to run against PostgreSQL
os.environ["READVIBE_STORAGE_DIR"] = str(Path(_tmp, "storage"))
os.environ["READVIBE_RESEARCH_ONLINE"] = "false"
os.environ["READVIBE_REGISTER_IP_PER_HOUR"] = "100000"  # every test shares one client address
os.environ["READVIBE_LOGIN_IP_FAILURES"] = "100000"
os.environ["READVIBE_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["READVIBE_AI_RATE_LIMIT_PER_MINUTE"] = "100000"
os.environ["READVIBE_LLM_ENABLED"] = "false"  # tests never touch the network LLMs
for _k in ("GROQ_API_KEY", "READVIBE_GROQ_API_KEY", "READVIBE_GROQ_MODEL", "READVIBE_GROQ_FAST_MODEL"):  # a key in the developer shell must never leak into tests
    os.environ.pop(_k, None)
os.environ["READVIBE_HUMAN_VOICES"] = "false"  # nor the paid voices
os.environ["READVIBE_GROQ_API_KEY"] = ""  # an environment value beats backend/.env, so the tests never see (or spend) the real key
for _k in ("S3_ENDPOINT_URL", "S3_BUCKET", "S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "BREVO_API_KEY", "SMTP_HOST", "EMAIL_FROM"):  # no real bucket, no real emails
    os.environ[f"READVIBE_{_k}"] = ""

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.services import jobs  # noqa: E402

jobs.run_inline(True)


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def auth(client):
    r = client.post("/api/auth/register", json={"name": "Test Reader", "email": "reader@example.com", "password": "supersecret1"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def demo(client):
    r = client.post("/api/auth/demo")
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
