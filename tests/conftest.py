import os
import pytest

# Isolate tests from local .env cloud services unless RUN_LIVE_DB_TESTS=1 is explicitly set.
# Must run BEFORE importing api.core.config (which calls load_dotenv() and builds Settings).
if not os.getenv("RUN_LIVE_DB_TESTS"):
    os.environ["ENVIRONMENT"] = "development"
    os.environ["ALLOW_DEV_MOCK_LOGIN"] = "true"
    os.environ["MONGODB_URI"] = " "
    os.environ["UPSTASH_REDIS_REST_URL"] = " "
    os.environ["UPSTASH_REDIS_REST_TOKEN"] = " "
    os.environ["GOOGLE_CLIENT_ID"] = " "
    os.environ["OPENAI_API_KEY"] = " "

from scripts.generate_keys import generate_keys
from api.core.config import settings


@pytest.fixture(scope="session", autouse=True)
def ensure_test_jwt_keys():
    """
    Ensure valid RS256 Base64 PEM keys are available for the test session.
    If not already configured via environment, generates ephemeral keys.
    """
    if not settings.JWT_PRIVATE_KEY_B64 or not settings.JWT_PUBLIC_KEY_B64:
        priv_b64, pub_b64 = generate_keys()
        settings.JWT_PRIVATE_KEY_B64 = priv_b64
        settings.JWT_PUBLIC_KEY_B64 = pub_b64
        os.environ["JWT_PRIVATE_KEY_B64"] = priv_b64
        os.environ["JWT_PUBLIC_KEY_B64"] = pub_b64

    # Ensure a synthetic special account is registered for test fixtures without hardcoding real emails in app code
    existing_specials = [e for e in getattr(settings, "SPECIAL_EMAILS", "").split(",") if e]
    if "special-admin@example.invalid" not in existing_specials:
        existing_specials.append("special-admin@example.invalid")
        settings.SPECIAL_EMAILS = ",".join(existing_specials)
        os.environ["SPECIAL_EMAILS"] = settings.SPECIAL_EMAILS
