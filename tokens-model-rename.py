#!/usr/bin/env python3
"""Upload-time model renaming for Qoder routing slots.

Qoder's managed models are recorded under routing-slot ids such as `dfmodel`
or `mmodel_latest`. The tokens CLI keeps those ids verbatim (it never guesses a
vendor or a price), so the uploaded profile shows the slot instead of the
product name.

This proxy sits between `tokens` and the real API. The CLI honours
TOKENS_API_URL, so point it here and only POST /api/submit bodies are rewritten:

    python3 tokens-model-rename.py --port 8787 &
    TOKENS_API_URL=http://127.0.0.1:8787 tokens submit -c qoder --replace

For entries of client "qoder" whose modelId matches the rename map, modelId is
replaced and providerId is pinned to the configured value (default "qoder").
Everything else -- other clients, their models, summary.models, headers and the
Authorization token -- is forwarded verbatim to the real API.

The mapped names are Qoder's display labels, not vendor API ids. Cost and token
counts are whatever the CLI computed; this script never recomputes them.

`--check FILE` rewrites a dry-run payload locally and prints the result.
"""

import argparse
import http.client
import json
import os
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

DEFAULT_CONFIG = os.path.expanduser(
    os.environ.get("TOKENS_RENAME_CONFIG", "~/.config/tokens/model-rename.json")
)
DEFAULT_UPSTREAM = os.environ.get("TOKENS_RENAME_UPSTREAM", "https://tokens.ci")


def log(message):
    print(message, file=sys.stderr, flush=True)


def ssl_context():
    # Framework Python on macOS ships without default roots; certifi is the
    # bundle the CLI ecosystem already installs.
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def load_config(path):
    with open(path, encoding="utf-8") as handle:
        config = json.load(handle)
    rename = {
        str(key).strip().lower(): str(value).strip()
        for key, value in (config.get("rename") or {}).items()
        if str(value).strip()
    }
    provider_id = str(config.get("providerId") or "qoder").strip()
    return rename, provider_id


def rewrite_payload(payload, rename, provider_id):
    changed = []

    contributions = payload.get("contributions")
    if isinstance(contributions, list):
        for day in contributions:
            if not isinstance(day, dict):
                continue
            clients = day.get("clients")
            if not isinstance(clients, list):
                continue
            for entry in clients:
                if not isinstance(entry, dict) or entry.get("client") != "qoder":
                    continue
                model_id = entry.get("modelId")
                if not isinstance(model_id, str):
                    continue
                replacement = rename.get(model_id.strip().lower())
                if replacement and replacement != model_id:
                    entry["modelId"] = replacement
                    entry["providerId"] = provider_id
                    changed.append((model_id, replacement))

    # summary.models stays untouched: it is a global list shared by every
    # client, and renaming a slot there could rewrite another harness's model
    # that happens to use the same generic id (auto, fast, lite, ...).

    return changed


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "tokens-model-rename/1.0"

    def log_message(self, fmt, *args):
        log("%s - %s" % (self.address_string(), fmt % args))

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length > 0 else b""

    def _send(self, status, body, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        if self.path == "/health":
            self._send(200, b'{"ok":true}')
            return

        body = self._read_body()
        if self.command == "POST" and self.path == "/api/submit" and body:
            try:
                payload = json.loads(body)
            except json.JSONDecodeError as error:
                log("submit body is not JSON: %s" % error)
                self._send(400, json.dumps({"error": "invalid JSON"}).encode())
                return
            changed = rewrite_payload(
                payload, self.server.rename, self.server.provider_id
            )
            if changed:
                log(
                    "rewrote %d model refs: %s"
                    % (len(changed), ", ".join("%s->%s" % pair for pair in changed))
                )
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        self._forward(body)

    def _forward(self, body):
        upstream = urlsplit(self.server.upstream)
        if upstream.scheme == "https":
            connection = http.client.HTTPSConnection(
                upstream.hostname,
                upstream.port,
                timeout=120,
                context=ssl_context(),
            )
        else:
            connection = http.client.HTTPConnection(
                upstream.hostname, upstream.port, timeout=120
            )

        target = upstream.path.rstrip("/") + self.path
        headers = {}
        for name, value in self.headers.items():
            if name.lower() in {
                "host",
                "content-length",
                "accept-encoding",
                "connection",
                "transfer-encoding",
            }:
                continue
            headers[name] = value
        headers["Accept-Encoding"] = "identity"

        try:
            connection.request(self.command, target, body=body, headers=headers)
            response = connection.getresponse()
            data = response.read()
        except Exception as error:  # network error: surface it, do not swallow
            log("upstream request failed: %s" % error)
            self._send(502, json.dumps({"error": "upstream unreachable"}).encode())
            return
        finally:
            connection.close()

        self.send_response(response.status)
        for name, value in response.getheaders():
            if name.lower() in {
                "content-length",
                "content-encoding",
                "transfer-encoding",
                "connection",
            }:
                continue
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_DELETE = _handle
    do_PATCH = _handle


def main():
    parser = argparse.ArgumentParser(
        description="Rewrite Qoder routing-slot model ids before tokens uploads."
    )
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    parser.add_argument(
        "--check",
        metavar="FILE",
        help="rewrite this dry-run JSON and print the result, then exit",
    )
    args = parser.parse_args()

    rename, provider_id = load_config(args.config)

    if args.check:
        with open(args.check, encoding="utf-8") as handle:
            payload = json.load(handle)
        changed = rewrite_payload(payload, rename, provider_id)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if changed:
            log("rewrote %d model refs" % len(changed))
        else:
            log("nothing matched; model ids unchanged")
        return

    server = ThreadingHTTPServer((args.host, args.port), ProxyHandler)
    server.rename = rename
    server.provider_id = provider_id
    server.upstream = args.upstream
    log(
        "listening on http://%s:%d -> %s (%d rename rules, provider %s)"
        % (args.host, args.port, args.upstream, len(rename), provider_id)
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
