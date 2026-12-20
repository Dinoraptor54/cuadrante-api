from fastapi import FastAPI
from fastapi.testclient import TestClient

from utils.error_handlers import ErrorLoggingMiddleware
from utils.rate_limiting import RateLimitMiddleware, rate_limiter


def test_rate_limit_middleware_uses_asgi_contract_and_preserves_limits():
    rate_limiter.requests.clear()
    app = FastAPI()
    app.add_middleware(
        RateLimitMiddleware,
        max_requests=1,
        window_seconds=60,
        exclude_paths=["/health"],
    )

    @app.get("/health")
    def health():
        return {"status": "healthy"}

    @app.get("/limited")
    def limited():
        return {"status": "ok"}

    try:
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            response = client.get("/limited")
            assert response.status_code == 200
            assert response.headers["X-RateLimit-Limit"] == "1"
            assert client.get("/limited").status_code == 429
            assert client.get("/health").status_code == 200
    finally:
        rate_limiter.requests.clear()


def test_error_logging_middleware_uses_asgi_contract():
    app = FastAPI()
    app.add_middleware(ErrorLoggingMiddleware)

    @app.get("/")
    def root():
        return {"status": "ok"}

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
