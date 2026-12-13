#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Example 3 -- pay-per-call invoice parsing.

    # see the price and the payment requirements, pay nothing
    python examples/x402_parse_invoice.py --dry-run

    # actually pay $0.01 and print the structured invoice
    export X402_PRIVATE_KEY=0x...
    python examples/x402_parse_invoice.py --pay

The text defaults to ``examples/sample_invoice.txt`` (committed).  A PDF
invoice works too: ``--file examples/sample.pdf``.
"""
from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from x402_client import X402Client, X402Error  # noqa: E402

DEFAULT_FILE = HERE / "sample_invoice.txt"
BASE_URL = os.environ.get("DOCSMITH_BASE_URL", "https://47.85.56.25.sslip.io")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    path = DEFAULT_FILE
    pay = False
    base_url = BASE_URL
    text = None
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--file":
            i += 1
            path = Path(argv[i])
        elif arg == "--text":
            i += 1
            text = argv[i]
        elif arg in ("--pay", "--dry-run"):
            pay = arg == "--pay"
        elif arg == "--base-url":
            i += 1
            base_url = argv[i]
        elif arg in ("-h", "--help"):
            sys.stdout.write(__doc__ or "")
            return 0
        else:
            sys.stderr.write("unknown argument: %s\n" % arg)
            return 2
        i += 1

    if text is None:
        if not path.exists():
            sys.stderr.write("%s is missing.\n" % path)
            return 3
        text = path.read_text(encoding="utf-8", errors="replace")

    payload = {"text": text}

    key = os.environ.get("X402_PRIVATE_KEY")
    client = X402Client(base_url=base_url, private_key=key)
    try:
        result = client.post("/v1/invoice/parse", payload, dry_run=not pay)
    except X402Error as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1

    if "paymentRequired" in result:
        challenge = result["paymentRequired"]
        accepts = (challenge.get("accepts") or [{}])[0]
        print("HTTP 402 -- nothing was charged.")
        print(json.dumps({
            "endpoint": "/v1/invoice/parse",
            "price": "$0.01 per document",
            "amount_atomic_usdc": accepts.get("amount"),
            "asset": accepts.get("asset"),
            "network": accepts.get("network"),
            "scheme": accepts.get("scheme"),
            "payTo": accepts.get("payTo"),
            "characters": len(text),
        }, indent=2))
        return 0

    body = result.get("result") or result
    print("-" * 60)
    print(json.dumps(body, indent=2, ensure_ascii=False)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
