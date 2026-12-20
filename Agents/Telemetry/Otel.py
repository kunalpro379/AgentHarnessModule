from __future__ import annotations

import os
from typing import Any


def otel_available() -> bool:
    try:
        import opentelemetry.trace  # noqa: F401
        return True
    except Exception:
        return False


def setup_otel(service_name: str | None = None) -> Any | None:
    """Configure an OpenTelemetry TracerProvider from OTEL_* env vars.

    Returns the tracer provider, or None when opentelemetry is not installed
    or OTEL_SDK_DISABLED is truthy. Exporter selection:
      OTEL_TRACES_EXPORTER=console|otlp|none (default: none)
      OTEL_EXPORTER_OTLP_ENDPOINT for otlp.
    """
    if os.environ.get("OTEL_SDK_DISABLED", "").lower() in ("1", "true", "yes"):
        return None
    if not otel_available():
        return None
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import (
            BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor)

        name = service_name or os.environ.get("OTEL_SERVICE_NAME", "harnessagents")
        provider = TracerProvider(resource=Resource.create(
            {"service.name": name, "telemetry.sdk.language": "python"}))
        exporter_kind = os.environ.get("OTEL_TRACES_EXPORTER", "none").lower()
        if exporter_kind == "console":
            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
        elif exporter_kind in ("otlp", "otlp_http", "otlp_grpc"):
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter \
                    import OTLPSpanExporter
                provider.add_span_processor(
                    BatchSpanProcessor(OTLPSpanExporter()))
            except Exception:
                pass
        trace.set_tracer_provider(provider)
        return provider
    except Exception:
        return None


def get_tracer(name: str = "harnessagents") -> Any | None:
    if not otel_available():
        return None
    try:
        from opentelemetry import trace
        return trace.get_tracer(name)
    except Exception:
        return None
