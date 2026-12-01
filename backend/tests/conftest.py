import os

for key, value in {
    "COMPOSE_PROJECT_NAME": "xuzhe-06-serializable-quorum",
    "JWT_SECRET": "test-only-signing-secret-with-32-plus-chars",
    "REDIS_URL": "redis://127.0.0.1:6379/0",
    "DEMO_PASSWORD": "test-only-password",
    "DB_DRIVER": "postgresql+psycopg",
    "DB_USER": "scenario",
    "DB_PASSWORD": "scenario",
    "DB_NAME": "scenario",
}.items():
    os.environ.setdefault(key, value)
