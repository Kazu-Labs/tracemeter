"""Authenticated collection and explicit export of measurement-only spans."""

from __future__ import annotations

import json
import os
import re
import time
from contextlib import closing
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tracemeter.projects import project_path
from tracemeter.storage.sqlite_store import SqliteStore

_NAMES = {
    "gen_ai.system",
    "gen_ai.request.model",
    "gen_ai.response.model",
    "gen_ai.operation.name",
    "tracemeter.price.source",
    "tracemeter.price.as_of",
}
_COUNTS = {
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "gen_ai.usage.cache_read.input_tokens",
    "gen_ai.usage.cache_creation.input_tokens",
    "tracemeter.usage.reasoning_tokens",
    "tracemeter.usage.cache_write_1h",
}
_FLAGS = {"tracemeter.cost.unknown", "tracemeter.batch"}
MAX_BYTES = 2_000_000


def metrics(values):
    result = {}
    for key, value in values.items():
        if key in _NAMES:
            if not isinstance(value, str) or len(value) > 256:
                raise ValueError("Invalid model metadata.")
        elif key in _COUNTS:
            if type(value) is not int or not 0 <= value <= 10**12:
                raise ValueError("Invalid token count.")
        elif key in _FLAGS:
            if type(value) is not bool:
                raise ValueError("Invalid flag.")
        elif key == "tracemeter.cost.usd" or re.fullmatch(
            r"tracemeter\.price\.[a-z0-9_]+\.(tokens|per_million)", key
        ):
            if type(value) not in (int, float) or not 0 <= value <= 10**12:
                raise ValueError("Invalid cost.")
        else:
            continue
        result[key] = value
    return result


def collect(path, body, media_type):
    from tracemeter.server.otlp import parse_export_request_json, parse_export_request_protobuf

    if media_type == "application/json":
        spans = parse_export_request_json(json.loads(body), strict=True)
    elif media_type == "application/x-protobuf":
        spans = parse_export_request_protobuf(body, strict=True)
    else:
        raise ValueError("Expected OTLP JSON or protobuf.")
    if not 1 <= len(spans) <= 1000:
        raise ValueError("Send between 1 and 1000 spans.")
    seen = set()
    for span in spans:
        if span.span_id in seen or span.span_id == "0" * 16 or span.trace_id == "0" * 32:
            raise ValueError("Invalid or duplicate span ID.")
        seen.add(span.span_id)
        if not isinstance(span.name, str) or len(span.name) > 256:
            raise ValueError("Invalid span name.")
        if not re.fullmatch("[a-f0-9]{32}", span.trace_id) or not re.fullmatch(
            "[a-f0-9]{16}", span.span_id
        ):
            raise ValueError("Invalid trace or span ID.")
        if span.parent_span_id and not re.fullmatch("[a-f0-9]{16}", span.parent_span_id):
            raise ValueError("Invalid parent span ID.")
        if not 0 < span.start_time <= time.time() + 3600 or (
            span.end_time is not None and not span.start_time <= span.end_time <= time.time() + 3600
        ):
            raise ValueError("Invalid span timestamps.")
        span.attributes = metrics(span.attributes)
        span.error_message = None
    with closing(SqliteStore(path)) as store:
        store.write_spans(spans)
    return len(spans)


def encode(spans):
    def value(v):
        if type(v) is int:
            return {"intValue": str(v)}
        return {{str: "stringValue", float: "doubleValue", bool: "boolValue"}[type(v)]: v}

    rows = []
    for span in spans:
        row = dict(
            name=span["name"],
            traceId=span["trace_id"],
            spanId=span["span_id"][:16],
            startTimeUnixNano=str(int(span["start_time"] * 1e9)),
            status={"code": 2 if span["status"] == "error" else 1},
            attributes=[
                dict(key=k, value=value(v)) for k, v in metrics(span["attributes"]).items()
            ],
        )
        if span["parent_span_id"]:
            row["parentSpanId"] = span["parent_span_id"][:16]
        if span["end_time"] is not None:
            row["endTimeUnixNano"] = str(int(span["end_time"] * 1e9))
        rows.append(row)
    return json.dumps(
        {"resourceSpans": [{"scopeSpans": [{"spans": rows}]}]}, allow_nan=False
    ).encode()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(args):
    """Never read a destination from trace data or automatically upload local projects."""
    import sqlite3
    import sys

    try:
        url = urlsplit(args.endpoint)
        if (
            not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or url.path != f"/collect/{args.project}/v1/traces"
            or not (
                url.scheme == "https"
                or (url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost"))
            )
        ):
            raise ValueError(
                "Use the matching product's HTTPS collector URL (HTTP only on loopback)."
            )
        token = os.getenv("TRACEMETER_INGEST_KEY", "")
        if not re.fullmatch("[A-Za-z0-9_-]{32,128}", token):
            raise ValueError("Set TRACEMETER_INGEST_KEY to the product ingestion key.")
        with closing(SqliteStore(project_path(args.project), read_only=True)) as store:
            runs = store.list_traces(limit=1, trace_ids=[args.trace] if args.trace else None)
            if not runs:
                raise ValueError("No matching run in this project.")
            spans = store.get_trace_spans(runs[0]["trace_id"])
        body = encode(spans)
        if len(body) > MAX_BYTES or len(spans) > 1000:
            raise ValueError("Run too large. Use a batched OTLP exporter.")
        request = Request(
            args.endpoint,
            body,
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
        )
        with build_opener(_NoRedirect()).open(request, timeout=10) as response:
            if json.load(response).get("spans_written") != len(spans):
                raise ValueError("Server did not acknowledge every span.")
        print(f"Sent {len(spans)} steps to {args.project}.")
        return 0
    except (OSError, sqlite3.Error, ValueError, AttributeError) as exc:
        print(
            str(exc)
            if type(exc) is ValueError
            else "Could not send. Check the project, server and ingestion key.",
            file=sys.stderr,
        )
        return 1
