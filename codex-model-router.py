#!/usr/bin/env python3
"""Codex Model Router: transparent proxy that routes by model name.

Official models are forwarded to the ChatGPT backend with the user's own
OAuth token. Custom models are forwarded to a configurable upstream API.
"""
import http.client
import gzip
import json
import os
import ssl
import sys
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HOST = "127.0.0.1"
PORT = int(os.environ.get("CODEX_MODEL_ROUTER_PORT", "8788"))

# Official ChatGPT backend (transparent proxy, no auth modification).
GPT_BASE = os.environ.get("CODEX_MODEL_ROUTER_GPT_BASE", "https://chatgpt.com/backend-api/codex")

# Custom model provider: base URL and API key are user-configurable.
# Set these in ~/.codex/codex-router-config.json or environment variables.
CUSTOM_BASE = os.environ.get("CODEX_MODEL_ROUTER_CUSTOM_BASE", "")
CUSTOM_KEY = os.environ.get("CODEX_MODEL_ROUTER_CUSTOM_KEY", "")
CUSTOM_KEY_COMMAND = os.environ.get("CODEX_MODEL_ROUTER_CUSTOM_KEY_COMMAND", "")
CUSTOM_MODELS_FILE = os.path.expanduser("~/.codex/codex-router-models.json")
CUSTOM_PREFIXES = os.environ.get("CODEX_MODEL_ROUTER_CUSTOM_PREFIXES", "custom-").split(",")

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade",
}


def log(message):
    print(message, file=sys.stderr, flush=True)


def load_custom_models():
    """Read model slugs from the router models JSON."""
    try:
        with open(CUSTOM_MODELS_FILE) as f:
            data = json.load(f)
    except Exception:
        return set()
    # A model is treated as custom if its slug starts with any configured prefix.
    return {
        slug for slug in (m.get("slug", "") for m in data.get("models", []))
        if any(slug.startswith(p) for p in CUSTOM_PREFIXES)
    }


def get_custom_key():
    """Get the custom provider API key from env or a helper command."""
    if CUSTOM_KEY:
        return CUSTOM_KEY
    if CUSTOM_KEY_COMMAND:
        import subprocess
        try:
            return subprocess.check_output(CUSTOM_KEY_COMMAND, shell=True, text=True, timeout=5).strip()
        except Exception:
            return ""
    return ""


def find_model(value):
    if isinstance(value, dict):
        model = value.get("model")
        if isinstance(model, str):
            return model
        for nested in value.values():
            found = find_model(nested)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = find_model(nested)
            if found:
                return found
    return ""


def decode_body(body, headers):
    if not body:
        return b""
    encoding = (headers.get("content-encoding") or "").lower().strip()
    if encoding == "gzip":
        try:
            return gzip.decompress(body)
        except Exception:
            return body
    if encoding == "deflate":
        try:
            return zlib.decompress(body)
        except Exception:
            return body
    return body


def parse_model(body, headers):
    decoded = decode_body(body, headers)
    if not decoded:
        return ""
    try:
        payload = json.loads(decoded)
    except Exception:
        return ""
    return find_model(payload)


def wants_stream(body, headers):
    decoded = decode_body(body, headers)
    if not decoded:
        return False
    try:
        payload = json.loads(decoded)
    except Exception:
        return False
    return payload.get("stream") is True


def target_path(incoming_path):
    if incoming_path.startswith("/v1/"):
        return incoming_path[3:]
    return incoming_path


def build_headers(source_headers, upstream_host, body_length, is_custom):
    headers = {}
    for key, value in source_headers.items():
        lower = key.lower()
        if lower in HOP_BY_HOP or lower in ("host", "content-length"):
            continue
        if is_custom and lower == "authorization":
            continue
        headers[key] = value
    headers["Host"] = upstream_host
    if body_length is not None:
        headers["Content-Length"] = str(body_length)
    if is_custom:
        key = get_custom_key()
        if not key:
            return None
        headers["Authorization"] = f"Bearer {key}"
    return headers


def prepare_upstream(method, incoming_path, source_headers, body):
    decoded_body = decode_body(body, source_headers)
    model = parse_model(body, source_headers)
    is_custom = model in load_custom_models()

    if not is_custom:
        base = GPT_BASE
    else:
        base = CUSTOM_BASE

    if not base:
        return (None, 500, {"content-type": "application/json"},
                json.dumps({"error": {"message": "CUSTOM_BASE not configured"}}).encode(),
                {"model": model, "custom": is_custom, "endpoint": "none"})

    parsed = urlsplit(base)
    path = parsed.path.rstrip("/") + target_path(incoming_path)
    if parsed.query:
        path = f"{path}?{parsed.query}"

    source_encoding = (source_headers.get("content-encoding") or "").lower().strip()
    should_decode = is_custom and source_encoding in ("gzip", "deflate") and decoded_body != body
    upstream_body = decoded_body if should_decode else body

    headers = build_headers(source_headers, parsed.netloc, len(upstream_body) if upstream_body is not None else None, is_custom)
    if headers is None:
        return (None, 401, {"content-type": "application/json"},
                json.dumps({"error": {"message": "Missing custom API key"}}).encode(),
                {"model": model, "custom": is_custom, "endpoint": "custom"})

    return (
        (parsed.netloc, path, upstream_body, headers),
        None, None, None,
        {
            "model": model or None,
            "custom": is_custom,
            "endpoint": "custom" if is_custom else "gpt",
            "path": path,
            "content_encoding": source_headers.get("content-encoding"),
            "decoded_for_upstream": should_decode,
            "requested_stream": wants_stream(body, source_headers),
        },
    )


def make_upstream_request(host, path, body, headers, method="POST", timeout=600):
    retryable = (ssl.SSLEOFError, ConnectionResetError, ConnectionAbortedError, http.client.RemoteDisconnected)
    attempts = 2
    for attempt in range(1, attempts + 1):
        conn = (http.client.HTTPConnection(host, timeout=timeout)
                if host.startswith("127.0.0.1:") or host.startswith("localhost:")
                else http.client.HTTPSConnection(host, timeout=timeout))
        try:
            conn.request(method, path, body=body if method != "GET" else None, headers=headers)
            response = conn.getresponse()
            response_headers = {
                key: value for key, value in response.getheaders()
                if key.lower() not in HOP_BY_HOP
            }
            return conn, response, response_headers
        except retryable as exc:
            conn.close()
            if attempt >= attempts:
                raise
            log(json.dumps({"event": "upstream-transport-retry", "host": host, "attempt": attempt, "error": repr(exc)}))
            time.sleep(0.25)


def send_static(handler, status, headers, data):
    handler.send_response(status)
    headers = dict(headers)
    headers["Content-Length"] = str(len(data))
    for key, value in headers.items():
        handler.send_header(key, value)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(data)


def normalize_response_event(payload):
    event_type = payload.get("type")
    response = payload.get("response")
    if isinstance(event_type, str) and isinstance(response, dict) and event_type in {"response.created", "response.in_progress"}:
        response.setdefault("output", [])
    if event_type == "response.output_item.added":
        item = payload.get("item")
        if isinstance(item, dict) and item.get("type") == "message":
            item.setdefault("content", [])
    return payload


def normalize_sse_block(block):
    if not block:
        return b""
    lines = block.splitlines()
    data_index = None
    payload = None
    for index, line in enumerate(lines):
        if not line.startswith(b"data: "):
            continue
        raw = line[6:].strip()
        if raw == b"[DONE]" or not raw:
            return block + b"\n\n"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            return block + b"\n\n"
        data_index = index
        break
    if payload is None or data_index is None:
        return block + b"\n\n"

    # Drop reasoning summary events that some providers emit but Codex doesn't expect.
    event_type = payload.get("type") or ""
    if isinstance(event_type, str) and (event_type.startswith("response.reasoning_summary") or event_type.startswith("response.reasoning_text")):
        return b""
    if event_type in {"response.output_item.added", "response.output_item.done"}:
        item = payload.get("item")
        if isinstance(item, dict) and item.get("type") == "reasoning":
            return b""

    # Strip reasoning items from response.completed output.
    response = payload.get("response")
    if event_type == "response.completed" and isinstance(response, dict):
        output = response.get("output")
        if isinstance(output, list):
            response["output"] = [item for item in output if not (isinstance(item, dict) and item.get("type") == "reasoning")]

    payload = normalize_response_event(payload)
    lines[data_index] = ("data: " + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))).encode("utf-8")
    return b"\n".join(lines) + b"\n\n"


def write_sse_stream(response, handler):
    def normalize_or_passthrough(block):
        try:
            return normalize_sse_block(block)
        except Exception as exc:
            log(f"SSE normalization skipped: {exc!r}")
            return block + b"\n\n"

    def is_terminal(block):
        for line in block.splitlines():
            if not line.startswith(b"data: "):
                continue
            raw = line[6:].strip()
            if raw == b"[DONE]":
                return True
            try:
                payload = json.loads(raw.decode("utf-8"))
            except Exception:
                return False
            return payload.get("type") in {"response.completed", "response.failed", "response.cancelled", "response.incomplete"}
        return False

    pending = b""
    while True:
        ended_early = False
        try:
            chunk = response.readline()
        except http.client.IncompleteRead as exc:
            chunk = exc.partial or b""
            if not chunk:
                break
            ended_early = True
        if not chunk:
            break
        pending += chunk
        while b"\n\n" in pending:
            block, pending = pending.split(b"\n\n", 1)
            normalized = normalize_or_passthrough(block)
            if normalized:
                handler.wfile.write(normalized)
                handler.wfile.flush()
            if is_terminal(block):
                return
        if ended_early:
            break
    if pending:
        normalized = normalize_or_passthrough(pending)
        if normalized:
            handler.wfile.write(normalized)
            handler.wfile.flush()


def send_response(handler, response, response_headers, is_stream, log_info):
    content_type = response_headers.get("content-type") or response_headers.get("Content-Type") or ""
    if not is_stream and "text/event-stream" not in content_type.lower():
        data = response.read()
        log(json.dumps({**log_info, "status": response.status, "streaming_to_client": False}))
        send_static(handler, response.status, response_headers, data)
        return

    response_headers.pop("content-length", None)
    response_headers.pop("Content-Length", None)
    handler.send_response(response.status)
    for key, value in response_headers.items():
        handler.send_header(key, value)
    handler.send_header("Connection", "close")
    handler.end_headers()
    if handler.command == "HEAD":
        return
    try:
        write_sse_stream(response, handler)
    finally:
        log(json.dumps({**log_info, "status": response.status, "streaming_to_client": True}))


def forward_to_handler(method, incoming_path, source_headers, body, handler):
    prepared, status, headers, data, log_info = prepare_upstream(method, incoming_path, source_headers, body)
    if prepared is None:
        log(json.dumps({**log_info, "status": status}))
        send_static(handler, status, headers, data)
        return

    upstream_host, path, upstream_body, upstream_headers = prepared
    conn, response, response_headers = make_upstream_request(upstream_host, path, upstream_body, upstream_headers, method=method)

    content_type = response_headers.get("content-type") or ""
    is_stream = "text/event-stream" in content_type.lower() or log_info.get("requested_stream")
    send_response(handler, response, response_headers, is_stream, {**log_info, "attempt": 1})
    conn.close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def route(self):
        length = int(self.headers.get("content-length", "0") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            forward_to_handler(self.command, self.path, self.headers, body, self)
        except Exception as exc:
            log(f"router error: {exc!r}")
            send_static(self, 502, {"content-type": "application/json"},
                        json.dumps({"error": {"message": f"codex model router error: {exc}"}}).encode())

    do_GET = route
    do_POST = route
    do_HEAD = route
    do_OPTIONS = route

    def log_message(self, fmt, *args):
        log(fmt % args)


if __name__ == "__main__":
    log(f"codex model router listening on http://{HOST}:{PORT}/v1")
    log(f"  official models -> {GPT_BASE}")
    log(f"  custom models  -> {CUSTOM_BASE or '(not configured)'}")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
