#!/usr/bin/env python3
"""
docsmith MCP server -- stdlib-only stdio transport.

Exposes the docsmith x402 document API (https://47.85.56.25.sslip.io)
as MCP tools for Claude Desktop / Cursor / Cline / any MCP host.

    python mcp_server.py          # speaks JSON-RPC 2.0 on stdin/stdout

MCP host config (Claude Desktop / Cursor):

    {
      "mcpServers": {
        "docsmith": {
          "command": "python",
          "args": ["<absolute path>/mcp_server.py"]
        }
      }
    }

Tools: `extract_text` ($0.02), `normalize_table` ($0.02-$0.05),
`parse_invoice` ($0.01) and a free `demo_invoice_parse`.  The three paid
tools return the real HTTP 402 challenge (amount, asset, network, payTo,
EIP-712 domain) when no payment signature is attached, so you can see the
price before paying.  For the raw HTTP flow -- including the client that
signs the EIP-3009 payment locally -- see `x402_client.py` in this repo.

Why hand-written instead of the official SDK?
  The official Python SDK (PyPI package `mcp`, v2.3.0 tested on this
  machine, `from mcp.server import MCPServer`) works fine, but it pulls
  in pydantic/httpx/anyio/uvicorn etc. For a 3-tool proxy whose only job
  is JSON-RPC framing + one HTTPS POST per tool call, a stdlib-only
  server is smaller, installable with zero `pip install`, and impossible
  to break via SDK major-version churn (v1 FastMCP -> v2 MCPServer
  already renamed the main class once). The protocol surface used here
  is exactly what the 2025-11-25 spec mandates for stdio:
  newline-delimited JSON-RPC 2.0, `initialize` negotiation,
  `notifications/initialized`, `ping`, `tools/list`, `tools/call`.
  See README.md ("Official SDK alternative") for the 15-line SDK form.

Payment model (read this — MCP clients do not sign x402 payments):
  MCP has no payment negotiation, and an LLM must never hold a private
  key. So this server NEVER signs anything and never sees a seed/key.
  Paid tools work in two modes:
    1. Default (no signature configured): the server POSTs to the paid
       endpoint once, receives the real HTTP 402 x402 challenge, and
       returns it to the model as a tool error with the exact amount /
       payTo / network / asset, plus instructions. Nothing is charged.
    2. With a signature: if the user supplies a fresh, pre-signed x402
       PAYMENT-SIGNATURE (EIP-3009 TransferWithAuthorization payload,
       base64 JSON) either as the tool argument `paymentSignature` or
       via env DOCSMITH_PAYMENT_SIGNATURE / X402_PAYMENT_SIGNATURE, the
       server forwards it as the `PAYMENT-SIGNATURE` header (and the
       legacy alias `X-PAYMENT`, see the live /v1/pricing howToPay text)
       and returns the real result. Caveat: an EIP-3009 authorization is
       bound to amount+payee+nonce+validity window, so a pre-signed
       blob is single-purpose — in practice users generate one signature
       per paid call with their own x402 wallet/client and paste it in.
  The 4th tool, `demo_invoice_parse`, calls the free GET /v1/demo
  endpoint (rate-limited upstream: 5 req/hour/IP) so users can try the
  invoice parser with zero payment setup.

Env vars:
  DOCSMITH_BASE_URL           default https://47.85.56.25.sslip.io
  DOCSMITH_PAYMENT_SIGNATURE  optional pre-signed x402 payload (above)
  X402_PAYMENT_SIGNATURE      alias for the above
  DOCSMITH_TIMEOUT_SECONDS    upstream HTTP timeout, default 30

Logs go to stderr only. stdout is reserved for JSON-RPC, newline-delimited.

Encoding: the MCP stdio transport is UTF-8 by definition, but Python's
  default stdio encoding comes from the OS locale (cp936/GBK on many Chinese
  Windows installs, cp1252 on Western ones). Because we emit JSON with
  ensure_ascii=False, a single em-dash in a tool description would otherwise
  be written as raw GBK bytes and break every host that decodes stdout as
  UTF-8. So we force UTF-8 on stdin/stdout/stderr below.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def _force_utf8_stdio():
    """Force UTF-8 on stdin/stdout/stderr (MCP stdio is UTF-8 by spec)."""
    for stream, errors in ((sys.stdin, "replace"), (sys.stdout, "strict"), (sys.stderr, "replace")):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors=errors)
        except (ValueError, OSError):
            pass


_force_utf8_stdio()

SERVER_NAME = "docsmith"
SERVER_VERSION = "1.0.0"
# Protocol versions this server can speak, newest first (spec 2025-11-25
# lifecycle: echo the client's version if supported, else offer ours).
SUPPORTED_PROTOCOL_VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
DEFAULT_PROTOCOL_VERSION = "2025-11-25"

BASE_URL = os.environ.get("DOCSMITH_BASE_URL", "https://47.85.56.25.sslip.io").rstrip("/")
TIMEOUT = float(os.environ.get("DOCSMITH_TIMEOUT_SECONDS", "30"))


def log(*args):
    print("[docsmith-mcp]", *args, file=sys.stderr, flush=True)


def _payment_signature_arg(arguments):
    sig = arguments.get("paymentSignature") or arguments.get("payment_signature")
    if sig:
        return sig
    return (
        os.environ.get("DOCSMITH_PAYMENT_SIGNATURE")
        or os.environ.get("X402_PAYMENT_SIGNATURE")
        or None
    )


def http_json(method, path, body=None, query=None, extra_headers=None):
    """One upstream call. Returns (status, parsed_json_or_text, headers)."""
    url = BASE_URL + path
    if query:
        url += "?" + urllib.parse.urlencode(query)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json", "User-Agent": "docsmith-mcp-server/1.0.0"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, _maybe_json(raw), dict(resp.headers)
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        return e.code, _maybe_json(raw), dict(e.headers or {})


def _maybe_json(raw):
    try:
        return json.loads(raw)
    except Exception:
        return {"raw": raw}


def paid_call(path, payload, arguments, price_hint, query=None):
    """POST a paid endpoint. Handles the no-signature 402 path honestly."""
    sig = _payment_signature_arg(arguments)
    headers = {}
    if sig:
        # x402 v2 header name per live OpenAPI/402; X-PAYMENT is the legacy
        # alias named in the live /v1/pricing howToPay strings. Send both.
        headers["PAYMENT-SIGNATURE"] = sig
        headers["X-PAYMENT"] = sig
    status, body, _resp_headers = http_json("POST", path, body=payload, query=query, extra_headers=headers)
    if status == 200:
        return body, False
    if status == 402:
        challenge = body if isinstance(body, dict) else {"raw": body}
        accepts = challenge.get("accepts") or []
        first = accepts[0] if accepts else {}
        msg = {
            "error": "payment_required",
            "detail": (
                "This tool is paid and no valid x402 payment signature was attached. "
                f"Upstream replied HTTP 402 ({price_hint}). Nothing was charged. "
                "To pay: sign an EIP-3009 TransferWithAuthorization for the amount/payTo "
                "below with your own Base wallet (x402 v2, scheme=exact, network=eip155:8453, "
                "USDC 0x833589fCD6eDb6E08f4c7C32D4f71b54bda02913, EIP-712 domain "
                "name='USD Coin' version='2'), base64-encode the PaymentPayload JSON, then "
                "either set env DOCSMITH_PAYMENT_SIGNATURE=<value> in the MCP host config "
                "and re-call this tool, or pass it as the paymentSignature argument. "
                "Alternatively call the HTTP API directly (see README). "
                "A pre-signed authorization is bound to amount+payee+nonce+validity window, "
                "so generate a fresh one per paid call."
            ),
            "upstreamStatus": 402,
            "amountAtomic": first.get("amount"),
            "asset": first.get("asset"),
            "payTo": first.get("payTo"),
            "network": first.get("network"),
            "scheme": first.get("scheme"),
            "maxTimeoutSeconds": first.get("maxTimeoutSeconds"),
            "extra": first.get("extra"),
            "resource": challenge.get("resource"),
            "requestId": challenge.get("requestId"),
            "signatureAttached": bool(sig),
            "upstreamChallenge": challenge,
        }
        return msg, True
    return {
        "error": f"upstream_http_{status}",
        "upstreamStatus": status,
        "body": body,
        "signatureAttached": bool(sig),
    }, True


def _clean(payload):
    return {k: v for k, v in payload.items() if v is not None and v != ""}


def tool_extract_text(arguments):
    payload = _clean({
        "contentBase64": arguments.get("contentBase64"),
        "filename": arguments.get("filename"),
        "contentType": arguments.get("contentType"),
    })
    if "contentBase64" not in payload:
        return {"error": "contentBase64 is required (base64 of PDF/DOCX/PPTX/XLSX/CSV/TSV/JSON/MD/TXT bytes, max 2 MiB upstream)"}, True
    return paid_call("/v1/text/extract", payload, arguments, "$0.02 per document")


def tool_normalize_table(arguments):
    payload = _clean({
        "contentBase64": arguments.get("contentBase64"),
        "csv": arguments.get("csv"),
        "text": arguments.get("text"),
        "data": arguments.get("data"),
    })
    if not payload:
        return {"error": "one of contentBase64 / csv / text / data is required (CSV/TSV, max 5,000 rows upstream)"}, True
    query = {}
    if arguments.get("delimiter"):
        query["delimiter"] = arguments["delimiter"]
    return paid_call(
        "/v1/table/normalize", payload, arguments,
        "$0.02/table (<=1,000 rows) or $0.05/table (<=5,000 rows)",
        query=query or None,
    )


def tool_parse_invoice(arguments):
    payload = _clean({
        "contentBase64": arguments.get("contentBase64"),
        "text": arguments.get("text"),
    })
    if not payload:
        return {"error": "one of contentBase64 / text is required (invoice bytes or invoice text)"}, True
    return paid_call("/v1/invoice/parse", payload, arguments, "$0.01 per document")


def tool_demo_invoice_parse(arguments):
    query = {}
    if arguments.get("text"):
        query["text"] = arguments["text"]
    status, body, _h = http_json("GET", "/v1/demo", query=query or None)
    if status == 200:
        return body, False
    return {"error": f"upstream_http_{status}", "upstreamStatus": status, "body": body}, True


TOOLS = [
    {
        "name": "extract_text",
        "title": "Extract text from a document ($0.02)",
        "description": (
            "Extract clean plain text and structure (headings/tables/key-values) from a "
            "PDF, DOCX, PPTX, XLSX, CSV, TSV, JSON, MD or TXT file. PAID: $0.02/document via "
            "x402 (Base USDC). Without a paymentSignature this returns the real 402 challenge "
            "and charges nothing. Upstream: POST /v1/text/extract, max 2 MiB, max 500k chars returned."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "contentBase64": {"type": "string", "description": "base64 of the raw document bytes (PDF, DOCX, TXT, CSV, TSV, JSON, MD). Primary input. Required upstream."},
                "filename": {"type": "string", "description": "original filename, used to pick the parser (e.g. 'invoice.pdf')."},
                "contentType": {"type": "string", "description": "MIME type of the document, e.g. 'application/pdf'."},
                "paymentSignature": {"type": "string", "description": "Optional fresh x402 v2 PAYMENT-SIGNATURE value (base64 PaymentPayload JSON) signed by YOUR wallet for this exact amount/payTo. Never put a private key or seed here. Omit to receive the 402 challenge with payment instructions."},
            },
            "required": ["contentBase64"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
        "handler": tool_extract_text,
    },
    {
        "name": "normalize_table",
        "title": "Normalize a messy CSV/TSV table ($0.02-$0.05)",
        "description": (
            "Normalize a CSV/TSV: unified snake_case column names, trimmed cells, de-duplicated "
            "headers/rows, padded short rows, per-column inferred types with null rates. PAID: "
            "$0.02/table up to 1,000 rows, $0.05/table up to 5,000 rows via x402 (Base USDC); "
            "without a paymentSignature this returns the real 402 challenge (first 402 already "
            "carries the final tier price) and charges nothing. Upstream: POST /v1/table/normalize."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "contentBase64": {"type": "string", "description": "base64 of the raw CSV/TSV bytes. Primary input upstream (OpenAPI marks it required)."},
                "csv": {"type": "string", "description": "convenience: the CSV/TSV text directly instead of base64 (accepted by the gateway)."},
                "text": {"type": "string", "description": "convenience: alias of 'csv' (accepted by the gateway)."},
                "data": {"type": "string", "description": "convenience: alias of 'csv' (accepted by the gateway)."},
                "delimiter": {"type": "string", "enum": ["comma", "tab", "semicolon", "pipe"], "description": "optional delimiter hint, forwarded as the upstream ?delimiter= query parameter."},
                "paymentSignature": {"type": "string", "description": "Optional fresh x402 v2 PAYMENT-SIGNATURE value signed by YOUR wallet for this exact amount/payTo. Omit to receive the 402 challenge."},
            },
            "required": [],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
        "handler": tool_normalize_table,
    },
    {
        "name": "parse_invoice",
        "title": "Parse an invoice into structured fields ($0.01)",
        "description": (
            "Parse an invoice (PDF bytes or plain text) into amount/currency/date/vendor/"
            "invoiceNumber line items with confidence scores and alternates. PAID: $0.01/document "
            "via x402 (Base USDC). Without a paymentSignature this returns the real 402 challenge "
            "and charges nothing. Try demo_invoice_parse first for a free sample. "
            "Upstream: POST /v1/invoice/parse."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "contentBase64": {"type": "string", "description": "base64 of the raw invoice bytes (PDF image/text). Primary input."},
                "text": {"type": "string", "description": "convenience: the invoice text directly instead of base64."},
                "paymentSignature": {"type": "string", "description": "Optional fresh x402 v2 PAYMENT-SIGNATURE value signed by YOUR wallet for this exact amount/payTo. Omit to receive the 402 challenge."},
            },
            "required": [],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
        "handler": tool_parse_invoice,
    },
    {
        "name": "demo_invoice_parse",
        "title": "Free demo: parse a sample invoice (no payment)",
        "description": (
            "FREE demo of the invoice parser via GET /v1/demo. Omit `text` to parse the built-in "
            "sample invoice, or pass up to ~2,000 chars of invoice text. Upstream rate limit: "
            "5 requests/hour/IP. Use this to evaluate parse quality before paying $0.01/call."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Up to ~2,000 characters of invoice text. Omit to parse a built-in sample invoice."},
            },
            "required": [],
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
        "handler": tool_demo_invoice_parse,
    },
]

TOOLS_BY_NAME = {t["name"]: t for t in TOOLS}


def public_tool(tool):
    return {k: v for k, v in tool.items() if k != "handler"}


def send(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def result_response(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def error_response(msg_id, code, message, data=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def handle(msg):
    """Returns a response dict, or None for notifications."""
    if not isinstance(msg, dict):
        return error_response(None, -32600, "Invalid Request: expected a JSON-RPC object")
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}
    is_notification = "id" not in msg

    if method == "initialize":
        requested = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        negotiated = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
        return result_response(msg_id, {
            "protocolVersion": negotiated,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "title": "docsmith x402 document API", "version": SERVER_VERSION},
            "instructions": (
                "docsmith document tools. Paid tools cost USDC on Base via x402 "
                "($0.02 extract, $0.02-$0.05 table, $0.01 invoice) and return the real "
                "402 challenge when no paymentSignature is attached — relay the amount/payTo "
                "to the user instead of retrying blindly. demo_invoice_parse is free."
            ),
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if is_notification:
        # Unknown notifications are ignored per JSON-RPC convention.
        return None
    if method == "ping":
        return result_response(msg_id, {})
    if method == "tools/list":
        return result_response(msg_id, {"tools": [public_tool(t) for t in TOOLS]})
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        tool = TOOLS_BY_NAME.get(name)
        if tool is None:
            return error_response(msg_id, -32602, f"Unknown tool: {name!r}", {"knownTools": sorted(TOOLS_BY_NAME)})
        if not isinstance(arguments, dict):
            return error_response(msg_id, -32602, "arguments must be an object")
        try:
            output, is_error = tool["handler"](arguments)
        except Exception as e:  # tool execution error, model-correctable
            output, is_error = {"error": f"internal_error: {e.__class__.__name__}: {e}"}, True
        text = json.dumps(output, ensure_ascii=False, indent=2)
        result = {
            "content": [{"type": "text", "text": text}],
            "structuredContent": output if isinstance(output, dict) else {"value": output},
            "isError": bool(is_error),
        }
        return result_response(msg_id, result)
    return error_response(msg_id, -32601, f"Method not found: {method!r}")


def main():
    log(f"starting {SERVER_NAME} v{SERVER_VERSION} on stdio, upstream={BASE_URL}")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception as e:
            send(error_response(None, -32700, f"Parse error: {e}"))
            continue
        try:
            resp = handle(msg)
        except Exception as e:
            log("handler crashed:", repr(e))
            resp = error_response(msg.get("id") if isinstance(msg, dict) else None, -32603, f"Internal error: {e}")
        if resp is not None:
            send(resp)
    log("stdin closed, exiting")


if __name__ == "__main__":
    main()
