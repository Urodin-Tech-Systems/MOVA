"""Production settings."""
from .base import *  # noqa: F401,F403
from .base import DATABASES

DEBUG = False

# Never expose the local bootstrap/superuser alias in production.
DATABASES.pop("seed", None)
SEED_DATABASE_URL = ""

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("DJANGO_SECURE_SSL_REDIRECT", True)  # noqa: F405
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "31536000"))  # noqa: F405
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

if not os.environ.get("DJANGO_SECRET_KEY"):  # noqa: F405
    raise RuntimeError("DJANGO_SECRET_KEY must be set in production")
