from __future__ import annotations

import os
import secrets
import threading
import time
from typing import Any

import httpx

from app.config import Settings, get_settings


def _otlp_attr(key: str, val: Any) -> dict[str, Any]:
    if isinstance(val, bool):
        return {"key": key, "value": {"boolValue": val}}
    if isinstance(val, int):
        return {"key": key, "value": {"intValue": str(val)}}
    if isinstance(val, float):
        return {"key": key, "value": {"doubleValue": val}}
    return {"key": key, "value": {"stringValue": str(val)}}


def _post_span_async(endpoint: str, payload: dict[str, Any]) -> None:
    def _send() -> None:
        try:
            with httpx.Client(timeout=1.5) as client:
                client.post(
                    endpoint,
                    headers={"content-type": "application/json"},
                    json=payload,
                )
        except Exception:
            # No bloqueja ni interromp mai la petició si Phoenix local està aturat.
            pass

    threading.Thread(target=_send, daemon=True).start()


def emit_phoenix_span(
    *,
    name: str,
    span_kind: str,
    start_time_ns: int,
    end_time_ns: int,
    attributes: dict[str, Any] | None = None,
    input_value: str | None = None,
    output_value: str | None = None,
    error: str | None = None,
    settings: Settings | None = None,
) -> bool:
    """Exporta una traça OpenInference (OTLP/HTTP JSON) cap a Arize Phoenix si està configurat.

    Retorna `True` si s'ha encolat l'enviament, `False` si Phoenix està desactivat.
    """
    cfg = settings or get_settings()
    endpoint = (cfg.phoenix_collector_endpoint or os.environ.get("PHOENIX_COLLECTOR_ENDPOINT", "")).strip()
    if not endpoint:
        return False

    capture_content = bool(cfg.phoenix_capture_content)
    attr_list: list[dict[str, Any]] = [_otlp_attr("openinference.span.kind", span_kind)]

    for key, val in (attributes or {}).items():
        if val is not None:
            attr_list.append(_otlp_attr(key, val))

    if input_value is not None:
        attr_list.append(_otlp_attr("app.input_chars", len(input_value)))
        if capture_content:
            attr_list.append(_otlp_attr("input.value", input_value[:8000]))

    if output_value is not None:
        attr_list.append(_otlp_attr("app.output_chars", len(output_value)))
        if capture_content:
            attr_list.append(_otlp_attr("output.value", output_value[:8000]))

    if error:
        attr_list.append(_otlp_attr("error.message", error[:1000]))

    span = {
        "traceId": secrets.token_hex(16),
        "spanId": secrets.token_hex(8),
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(start_time_ns),
        "endTimeUnixNano": str(end_time_ns),
        "attributes": attr_list,
        "status": {"code": 2, "message": error[:500]} if error else {"code": 1},
    }

    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _otlp_attr("service.name", "verificador-andorra"),
                        _otlp_attr("openinference.project.name", cfg.phoenix_project_name or "verificador-andorra"),
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "verificador.phoenix"},
                        "spans": [span],
                    }
                ],
            }
        ]
    }

    _post_span_async(endpoint, payload)
    return True


def now_ns() -> int:
    return time.time_ns()
