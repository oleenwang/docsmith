#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""x402 client for the docsmith paid document API -- standard library only.

    python x402_client.py --dry-run --endpoint /v1/invoice/parse --text "Invoice INV-1 ..."

What this is
------------
`docsmith` sells three document endpoints that are paid per call in USDC on
Base over the x402 protocol (HTTP 402 "Payment Required").  There is no API
key and no account: the *payment is the credential*.  A buyer therefore has to
speak x402, which means four things:

  1. POST the endpoint without a payment header  -> the server answers 402
     with the exact price, asset, network, payee (`payTo`) and the EIP-712
     domain to sign against.
  2. Sign an EIP-3009 ``TransferWithAuthorization`` for that amount with a
     Base wallet key (EIP-712 typed data over the USDC contract).
  3. Base64-encode the ``PaymentPayload`` JSON and resend the *same* request
     with the header ``PAYMENT-SIGNATURE: <base64>``.
  4. Read the result; the response carries ``PAYMENT-RESPONSE`` with the
     settlement transaction hash.

This module does all four, with no third-party packages: keccak-256,
secp256k1 ECDSA (RFC 6979 deterministic nonce) and EIP-712 hashing are
implemented here on top of `hashlib`/`hmac` only.  `pip install` is not
required; Python 3.9+ is enough.

Quick start
-----------
    # 1) see the price and the payment requirements, pay nothing
    python x402_client.py --dry-run --endpoint /v1/invoice/parse \
        --text "Invoice INV-2041 from Acme Ltd, 2026-12-05, total $1.00 USD"

    # 2) actually pay ($0.01) and print the parsed invoice
    export X402_PRIVATE_KEY=0x...        # your Base wallet key, never committed
    python x402_client.py --endpoint /v1/invoice/parse \
        --text "Invoice INV-2041 from Acme Ltd, 2026-12-05, total $1.00 USD"

From Python:

    from x402_client import X402Client
    client = X402Client(private_key="0x...")
    result = client.post("/v1/invoice/parse", {"text": "Invoice INV-2041 ..."})
    print(result["invoice"]["total"])

Security notes
--------------
* The private key is read from the environment (`X402_PRIVATE_KEY`) or passed
  explicitly.  It is never printed, never logged and never sent anywhere
  except as an ECDSA signature.
* `--dry-run` never signs and never sends a payment.
* A payment proof is single use; a fresh nonce is generated per call.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

__all__ = [
    "X402Client",
    "X402Error",
    "PaymentRequired",
    "keccak256",
    "sign_digest",
    "recover_address",
    "private_key_to_address",
    "encode_transfer_with_authorization",
]

DEFAULT_BASE_URL = "https://47.85.56.25.sslip.io"
DEFAULT_TIMEOUT = 60

# --------------------------------------------------------------------------- #
# keccak-256 (the hash Ethereum uses; NOT SHA3-256)
# --------------------------------------------------------------------------- #

_KECCAK_RC = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)

# rotation offsets, indexed [x][y]
_KECCAK_ROT = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)

_MASK64 = (1 << 64) - 1


def _rol64(value: int, shift: int) -> int:
    shift %= 64
    if shift == 0:
        return value & _MASK64
    return ((value << shift) | (value >> (64 - shift))) & _MASK64


def _keccak_f(state) -> None:
    """In-place Keccak-f[1600] permutation on a 5x5 list of 64-bit lanes."""
    for rc in _KECCAK_RC:
        # theta
        c = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4]
             for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol64(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x][y] ^= d[x]
        # rho + pi
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rol64(state[x][y], _KECCAK_ROT[x][y])
        # chi
        for x in range(5):
            for y in range(5):
                state[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y]) & b[(x + 2) % 5][y] & _MASK64)
        # iota
        state[0][0] ^= rc
    return None


def keccak256(data: bytes) -> bytes:
    """Ethereum's keccak-256.  `data` is bytes, returns 32 bytes.

    This is keccak (original padding, 0x01), not the NIST SHA3-256 (0x06).
    """
    if isinstance(data, str):
        data = data.encode("utf-8")
    rate = 136  # 1088 bits for keccak-256
    state = [[0] * 5 for _ in range(5)]

    # padding: 0x01 ... 0x80
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != 0:
        padded.append(0x00)
    padded[-1] ^= 0x80

    for offset in range(0, len(padded), rate):
        block = padded[offset:offset + rate]
        for i in range(rate // 8):
            lane = int.from_bytes(block[i * 8:i * 8 + 8], "little")
            state[i % 5][i // 5] ^= lane
        _keccak_f(state)

    out = bytearray()
    while len(out) < 32:
        for i in range(rate // 8):
            out += state[i % 5][i // 5].to_bytes(8, "little")
            if len(out) >= 32:
                break
        else:
            _keccak_f(state)
    return bytes(out[:32])


# --------------------------------------------------------------------------- #
# secp256k1
# --------------------------------------------------------------------------- #

_P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
_GX = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
_GY = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8


def _inv_mod(a: int, m: int) -> int:
    return pow(a, m - 2, m)


def _point_add(p1, p2):
    """Affine point addition on secp256k1; `None` is the point at infinity."""
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and (y1 + y2) % _P == 0:
        return None
    if p1 == p2:
        lam = (3 * x1 * x1) * _inv_mod(2 * y1 % _P, _P) % _P
    else:
        lam = (y2 - y1) * _inv_mod((x2 - x1) % _P, _P) % _P
    x3 = (lam * lam - x1 - x2) % _P
    y3 = (lam * (x1 - x3) - y1) % _P
    return (x3, y3)


def _point_mul(k: int, point):
    """Scalar multiplication with a simple double-and-add ladder."""
    result = None
    addend = point
    k %= _N
    while k:
        if k & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        k >>= 1
    return result


def _rfc6979_k(digest: bytes, priv_key: int) -> int:
    """Deterministic nonce (RFC 6979, HMAC-SHA256) -- no RNG needed."""
    v = b"\x01" * 32
    k = b"\x00" * 32
    priv_bytes = priv_key.to_bytes(32, "big")
    k = hmac.new(k, v + b"\x00" + priv_bytes + digest, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    k = hmac.new(k, v + b"\x01" + priv_bytes + digest, hashlib.sha256).digest()
    v = hmac.new(k, v, hashlib.sha256).digest()
    while True:
        v = hmac.new(k, v, hashlib.sha256).digest()
        cand = int.from_bytes(v, "big")
        if 1 <= cand < _N:
            return cand
        k = hmac.new(k, v + b"\x00", hashlib.sha256).digest()
        v = hmac.new(k, v, hashlib.sha256).digest()


def sign_digest(digest: bytes, priv_key: int) -> Tuple[int, int, int]:
    """ECDSA-sign a 32-byte digest.  Returns (r, s, v) with v in {27, 28}."""
    z = int.from_bytes(digest, "big")
    k = _rfc6979_k(digest, priv_key)
    point = _point_mul(k, (_GX, _GY))
    r = point[0] % _N
    if r == 0:
        raise ValueError("bad signature: r == 0")
    s = (_inv_mod(k, _N) * (z + r * priv_key)) % _N
    if s == 0:
        raise ValueError("bad signature: s == 0")
    v = 27 + (point[1] & 1)
    if s > _N // 2:  # canonical low-s form
        s = _N - s
        v = 27 + ((v - 27) ^ 1)
    return r, s, v


def recover_address(digest: bytes, r: int, s: int, v: int) -> str:
    """Recover the signer address of an ECDSA signature (for verification)."""
    if v not in (27, 28):
        raise ValueError("v must be 27 or 28")
    x = r
    alpha = (pow(x, 3, _P) + 7) % _P
    beta = pow(alpha, (_P + 1) // 4, _P)
    y = beta if (beta % 2) == (v - 27) else _P - beta
    if (y * y - alpha) % _P != 0:
        raise ValueError("signature does not recover")
    z = int.from_bytes(digest, "big")
    r_inv = _inv_mod(r, _N)
    point = _point_add(
        _point_mul(s * r_inv % _N, (x, y)),
        _point_mul((-z) * r_inv % _N, (_GX, _GY)),
    )
    pub = point
    return address_from_public_point(pub)


def address_from_public_point(point) -> str:
    raw = point[0].to_bytes(32, "big") + point[1].to_bytes(32, "big")
    return "0x" + keccak256(raw)[-20:].hex()


def private_key_to_address(priv_key: int) -> str:
    pub = _point_mul(priv_key, (_GX, _GY))
    return address_from_public_point(pub)


# --------------------------------------------------------------------------- #
# EIP-712 (TransferWithAuthorization) -- the x402 "exact" scheme on Base
# --------------------------------------------------------------------------- #

_TRANSFER_WITH_AUTHORIZATION_TYPE = (
    "TransferWithAuthorization(address from,address to,uint256 value,"
    "uint256 validAfter,uint256 validBefore,bytes32 nonce)"
)
_DOMAIN_TYPE = (
    "EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)"
)


def _u256(value: int) -> bytes:
    return int(value).to_bytes(32, "big")


def _addr(value: str) -> bytes:
    v = value[2:] if value.lower().startswith("0x") else value
    return bytes.fromhex(v.rjust(64, "0"))


def encode_transfer_with_authorization(
    *,
    domain: Dict[str, Any],
    message: Dict[str, Any],
) -> bytes:
    """Return the EIP-712 digest that must be signed for an EIP-3009 transfer.

    `domain` needs: name, version, chainId, verifyingContract.
    `message` needs: from, to, value, validAfter, validBefore, nonce (0x-hex).
    """
    type_hash = keccak256(_TRANSFER_WITH_AUTHORIZATION_TYPE.encode("utf-8"))
    domain_type_hash = keccak256(_DOMAIN_TYPE.encode("utf-8"))
    domain_separator = keccak256(
        domain_type_hash
        + keccak256(domain["name"].encode("utf-8"))
        + keccak256(domain["version"].encode("utf-8"))
        + _u256(int(domain["chainId"]))
        + _addr(domain["verifyingContract"])
    )
    nonce = message["nonce"]
    if isinstance(nonce, str):
        nonce_bytes = bytes.fromhex(nonce[2:] if nonce.lower().startswith("0x") else nonce)
    else:
        nonce_bytes = bytes(nonce)
    struct_hash = keccak256(
        type_hash
        + _addr(message["from"])
        + _addr(message["to"])
        + _u256(int(message["value"]))
        + _u256(int(message["validAfter"]))
        + _u256(int(message["validBefore"]))
        + nonce_bytes
    )
    return keccak256(b"\x19\x01" + domain_separator + struct_hash)


# --------------------------------------------------------------------------- #
# HTTP + x402 flow
# --------------------------------------------------------------------------- #


class X402Error(RuntimeError):
    """Raised when a paid call fails for a reason the caller must handle."""


class PaymentRequired(X402Error):
    """Raised when a 402 challenge arrives and no payment was supplied."""

    def __init__(self, challenge: Dict[str, Any]):
        self.challenge = challenge
        accepts = (challenge.get("accepts") or [{}])[0]
        self.amount = accepts.get("amount")
        self.asset = accepts.get("asset")
        self.pay_to = accepts.get("payTo")
        self.network = accepts.get("network")
        self.scheme = accepts.get("scheme")
        super().__init__(
            "payment required: %s atomic %s on %s -> %s"
            % (self.amount, self.asset, self.network, self.pay_to)
        )


def _b64_json_decode(value: str) -> Dict[str, Any]:
    raw = value + "=" * (-len(value) % 4)
    try:
        return json.loads(base64.b64decode(raw).decode("utf-8"))
    except (binascii.Error, ValueError):
        return {}


class X402Client:
    """Minimal x402 client for one API origin.

    Parameters
    ----------
    base_url:
        Origin of the API, e.g. ``https://47.85.56.25.sslip.io``.
    private_key:
        Hex private key of the paying Base wallet.  When it is ``None`` the
        client can still perform the first (unpaid) request and read the 402
        challenge -- it just cannot pay.
    insecure:
        Skip TLS verification.  Only useful for a self-signed staging host.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        private_key: Optional[str] = None,
        timeout: int = DEFAULT_TIMEOUT,
        insecure: bool = False,
        chain_id: int = 8453,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.chain_id = chain_id
        self.insecure = insecure
        self._private_key_int: Optional[int] = None
        self.address: Optional[str] = None
        if private_key:
            self.set_private_key(private_key)
        if insecure:
            self._ssl_context = ssl.create_default_context()
            self._ssl_context.check_hostname = False
            self._ssl_context.verify_mode = ssl.CERT_NONE
        else:
            self._ssl_context = ssl.create_default_context()

    # -- key handling ----------------------------------------------------- #

    def set_private_key(self, private_key: str) -> str:
        """Install the paying key.  The key itself is never returned."""
        key = private_key.strip()
        if key.lower().startswith("0x"):
            key = key[2:]
        if len(key) != 64:
            raise ValueError("private key must be 32 bytes of hex")
        self._private_key_int = int(key, 16)
        self.address = private_key_to_address(self._private_key_int)
        return self.address

    # -- raw HTTP --------------------------------------------------------- #

    def _request(self, method: str, path: str, payload=None, headers=None):
        url = self.base_url + path
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        hdrs = {"Accept": "application/json", "User-Agent": "docsmith-x402-client/1.0.0"}
        if data is not None:
            hdrs["Content-Type"] = "application/json"
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl_context) as resp:
                return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace"), dict(exc.headers or {})

    @staticmethod
    def _parse_challenge(status: int, body: str, headers: Dict[str, str]) -> Dict[str, Any]:
        """Pull the PaymentRequired document out of a 402 response.

        The gateway puts the JSON document in the body *and* base64-encodes
        it into the ``PAYMENT-REQUIRED`` header.  Either one is accepted.
        """
        header = None
        for key, value in (headers or {}).items():
            if key.lower() in ("payment-required", "x-payment-required"):
                header = value
                break
        if header:
            decoded = _b64_json_decode(header)
            if decoded.get("accepts"):
                return decoded
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = {}
        if isinstance(parsed, dict) and parsed.get("accepts"):
            return parsed
        raise X402Error("HTTP %s without a usable payment challenge: %s" % (status, body[:400]))

    # -- the flow --------------------------------------------------------- #

    def challenge(self, path: str, payload=None) -> Dict[str, Any]:
        """POST without a payment and return the 402 challenge."""
        status, body, headers = self._request("POST", path, payload)
        if status == 402:
            return self._parse_challenge(status, body, headers)
        raise X402Error(
            "expected HTTP 402 from %s, got %s: %s" % (path, status, body[:400])
        )

    def _build_payload(self, challenge: Dict[str, Any], accepts: Dict[str, Any]) -> Dict[str, Any]:
        """Build the x402 v2 PaymentPayload for the quoted amount."""
        if self._private_key_int is None:
            raise X402Error("no private key configured; cannot sign the payment")
        amount = int(accepts["amount"])
        valid_before = int(time.time()) + 900
        nonce = "0x" + os.urandom(32).hex()
        extra = accepts.get("extra") or {}
        domain = {
            "name": extra.get("name", "USD Coin"),
            "version": extra.get("version", "2"),
            "chainId": self.chain_id,
            "verifyingContract": accepts["asset"],
        }
        message = {
            "from": self.address,
            "to": accepts["payTo"],
            "value": amount,
            "validAfter": 0,
            "validBefore": valid_before,
            "nonce": nonce,
        }
        digest = encode_transfer_with_authorization(domain=domain, message=message)
        r, s, v = sign_digest(digest, self._private_key_int)
        signature = "0x" + (r.to_bytes(32, "big") + s.to_bytes(32, "big") + bytes([v])).hex()
        payload = {
            "x402Version": 2,
            "resource": challenge.get("resource"),
            "accepted": {
                "scheme": accepts.get("scheme"),
                "network": accepts.get("network"),
                "amount": accepts["amount"],
                "asset": accepts["asset"],
                "payTo": accepts["payTo"],
                "maxTimeoutSeconds": accepts.get("maxTimeoutSeconds", 120),
                "extra": extra or None,
            },
            "payload": {
                "signature": signature,
                "authorization": {
                    "from": self.address,
                    "to": accepts["payTo"],
                    "value": amount,
                    "validAfter": 0,
                    "validBefore": valid_before,
                    "nonce": nonce,
                },
            },
        }
        # x402 v2 "Extensions": the server advertises what it supports in the
        # PaymentRequired document and expects the client to echo it back.
        echoed = challenge.get("extensions")
        if echoed:
            payload["extensions"] = echoed
        return payload

    def post(
        self,
        path: str,
        payload=None,
        *,
        dry_run: bool = False,
        payment_signature: Optional[str] = None,
    ) -> Dict[str, Any]:
        """POST to a paid endpoint and return the parsed result.

        With ``dry_run=True`` (or no private key) nothing is paid: the 402
        challenge is returned as ``{"paymentRequired": {...}}``.
        """
        status, body, headers = self._request("POST", path, payload)
        if status != 402:
            return self._finish(status, body, headers)
        challenge = self._parse_challenge(status, body, headers)
        accepts = (challenge.get("accepts") or [{}])[0]
        if dry_run:
            return {"paymentRequired": challenge}
        if payment_signature is None:
            if self._private_key_int is None:
                return {"paymentRequired": challenge}
            payment_payload = self._build_payload(challenge, accepts)
            payment_signature = base64.b64encode(
                json.dumps(payment_payload).encode("utf-8")
            ).decode("ascii")
        status, body, headers = self._request(
            "POST",
            path,
            payload,
            headers={"PAYMENT-SIGNATURE": payment_signature},
        )
        return self._finish(status, body, headers)

    @staticmethod
    def _finish(status: int, body: str, headers: Dict[str, str]) -> Dict[str, Any]:
        try:
            parsed = json.loads(body)
        except ValueError:
            parsed = {"raw": body}
        if not isinstance(parsed, dict):
            parsed = {"result": parsed}
        settlement = None
        for key, value in (headers or {}).items():
            if key.lower() in ("payment-response", "x-payment-response"):
                settlement = value
                break
        if settlement:
            parsed.setdefault("payment", {})["settlement"] = settlement
        if status != 200:
            parsed.setdefault("httpStatus", status)
        return parsed


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

DEFAULT_ENDPOINTS = {
    "/v1/text/extract": "$0.02 per document",
    "/v1/table/normalize": "$0.02/table (<=1,000 rows), $0.05/table (<=5,000 rows)",
    "/v1/invoice/parse": "$0.01 per document",
}


def _usage() -> int:
    sys.stdout.write(
        "usage: python x402_client.py [--dry-run] --endpoint PATH "
        "[--text TEXT | --file PATH | --csv TEXT] [--base-url URL] [--private-key HEX]\n"
        "\n"
        "  --dry-run      show the 402 challenge, pay nothing\n"
        "  --endpoint     one of: %s\n"
        "  --text         plain request body (JSON or raw text for the invoice parser)\n"
        "  --file         send the file bytes as contentBase64\n"
        "  --csv          send the given CSV text as the csv field\n"
        "  --private-key  payer key; defaults to $X402_PRIVATE_KEY\n"
        % ", ".join(sorted(DEFAULT_ENDPOINTS))
    )
    return 2


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    opts: Dict[str, Any] = {
        "dry_run": False,
        "endpoint": "/v1/invoice/parse",
        "base_url": DEFAULT_BASE_URL,
        "text": None,
        "file": None,
        "csv": None,
        "private_key": None,
    }
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg in ("-h", "--help"):
            return _usage()
        elif arg == "--dry-run":
            opts["dry_run"] = True
        elif arg == "--endpoint":
            i += 1
            opts["endpoint"] = argv[i]
        elif arg == "--base-url":
            i += 1
            opts["base_url"] = argv[i]
        elif arg == "--text":
            i += 1
            opts["text"] = argv[i]
        elif arg == "--file":
            i += 1
            opts["file"] = argv[i]
        elif arg == "--csv":
            i += 1
            opts["csv"] = argv[i]
        elif arg == "--private-key":
            i += 1
            opts["private_key"] = argv[i]
        else:
            sys.stderr.write("unknown argument: %s\n" % arg)
            return _usage()
        i += 1

    if opts["file"]:
        with open(opts["file"], "rb") as fh:
            raw = fh.read()
        payload = {
            "contentBase64": base64.b64encode(raw).decode("ascii"),
            "filename": os.path.basename(opts["file"]),
        }
    elif opts["csv"] is not None:
        payload = {"csv": opts["csv"]}
    elif opts["text"] is not None:
        endpoint = opts["endpoint"]
        if endpoint == "/v1/invoice/parse":
            payload = {"text": opts["text"]}
        else:
            try:
                payload = json.loads(opts["text"])
            except ValueError:
                payload = {"text": opts["text"]}
    else:
        payload = {}

    key = opts["private_key"] or os.environ.get("X402_PRIVATE_KEY")
    client = X402Client(base_url=opts["base_url"], private_key=key)
    if not opts["dry_run"] and client.address:
        sys.stdout.write("payer: %s\n" % client.address)
    try:
        result = client.post(opts["endpoint"], payload, dry_run=opts["dry_run"])
    except X402Error as exc:
        sys.stderr.write("error: %s\n" % exc)
        return 1
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    if "paymentRequired" in result:
        return 0
    return 0 if result.get("httpStatus", 200) == 200 else 1


if __name__ == "__main__":
    raise SystemExit(main())
