#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Example 2 -- pay-per-call normalization of a messy CSV.

    # see the price and the payment requirements, pay nothing
    python examples/x402_normalize_csv.py --dry-run

    # actually pay $0.02 and print the normalized rows
    export X402_PRIVATE_KEY=0x...
    python examples/x402_normalize_csv.py --pay

The file defaults to ``examples/sample_table.csv`` (committed, deliberately
messy: mixed headers, blank cells, duplicate rows, inconsistent spacing).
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

DEFAULT_FILE = HERE / "sample_table.csv"
BASE_URL = os.environ.get("DOCSMITH_BASE_URL", "https://47.85.56.25.sslip.io")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    path = DEFAULT_FILE
    pay = False
    base_url = BASE_URL
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--file":
            i += 1
            path = Path(argv[i])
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

    if not path.exists():
        sys.stderr.write("%s is missing.\n" % path)
        return 3

    raw = path.read_bytes()
    payload = {"contentBase64": base64.b64encode(raw).decode("ascii")}

    key = os.environ.get("X402_PRIVATE_KEY")
    client = X402Client(base_url=base_url, private_key=key)
    try:
        result = client.post("/v1/table/normalize", payload, dry_run=not pay)
    except X402Error as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1

    if "paymentRequired" in result:
        challenge = result["paymentRequired"]
        accepts = (challenge.get("accepts") or [{}])[0]
        print("HTTP 402 -- nothing was charged.")
        print(json.dumps({
            "endpoint": "/v1/table/normalize",
            "price": "$0.02 per table (<= 1,000 rows), $0.05 per table (<= 5,000 rows)",
            "amount_atomic_usdc": accepts.get("amount"),
            "asset": accepts.get("asset"),
            "network": accepts.get("network"),
            "scheme": accepts.get("scheme"),
            "payTo": accepts.get("payTo"),
            "file": path.name,
            "bytes": len(raw),
        }, indent=2))
        return 0

    body = result.get("result") or result
    print("-" * 60)
    print(json.dumps(body, indent=2, ensure_ascii=False)[:4000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
