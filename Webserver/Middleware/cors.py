"""Middleware configuration for HarnessAgents Webserver."""
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from Webserver.Middleware.auth_security import setup_auth_security

# Local dev tools on any port. Production origins go in HARNESS_CORS_ORIGINS (comma-separated).
_LOCAL_ORIGINS = r"https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?"


def setup_middleware(app: FastAPI) -> None:
    # A wildcard origin with credentials would let any website make authenticated calls,
    # so origins are an explicit allow-list.
    extra = [o.strip().rstrip("/") for o in os.environ.get("HARNESS_CORS_ORIGINS", "").split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=extra,
        allow_origin_regex=_LOCAL_ORIGINS,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Accept",
            "X-Requested-With",
            "X-Partner-Token",
            "X-Partner-Id",
            "X-Act-As-Partner",
        ],
    )
    setup_auth_security(app)
