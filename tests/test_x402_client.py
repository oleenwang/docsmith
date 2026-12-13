"""Tests for the standard-library x402 client.

Everything here runs offline: the crypto is checked against known vectors
(the digest and the signature vectors were cross-checked against
`eth_account` + `eth_utils`), and the payment flow is exercised against a
local fake server, so the suite never needs the network and never spends
money.

The live API is only touched by ``test_live_dry_run``, which skips itself
when the host is unreachable.
"""
from __future__ import annotations

import base64
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from x402_client import (  # noqa: E402
    X402Client,
    X402Error,
    encode_transfer_with_authorization,
    keccak256,
    private_key_to_address,
    recover_address,
    sign_digest,
)

#: keccak-256 (not SHA3-256) test vectors.
KECCAK_VECTORS = {
    b"": "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
    b"abc": "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45",
    b"testing": "5f16f4c7f149ac4f9510d9cf8cf384038ad348b3bcdc01915f95de12df9d1b02",
    b"The quick brown fox jumps over the lazy dog":
        "4d741b6f1eb29cb2a9b9911c82f56fa8d73b04959d3d9d222895df6c0b28aa15",
}

TEST_KEY = "0x" + "11" * 32
TEST_ADDRESS = "0x19e7e376e7c213b7e7e7e46cc70a5dd086daff2a"

DOMAIN = {
    "name": "USD Coin",
    "version": "2",
    "chainId": 8453,
    "verifyingContract": "0x833589fCD6eDb6E08f4c7C32D4f71b54bda02913",
}
MESSAGE = {
    "from": TEST_ADDRESS,
    "to": "0x7D3142475b7f1E59908f44990267bA06aBEB7B8D",
    "value": 10000,
    "validAfter": 0,
    "validBefore": 1765678900,
    "nonce": "0x" + "ab" * 32,
}
#: Cross-checked against eth_account's encode_typed_data + sign_message.
EIP712_DIGEST = "4ce8f6413b0636ffaef57be74f9c7cb423a68470dcddc64a11bbe58ee82df77b"


class KeccakTests(unittest.TestCase):
    def test_known_vectors(self):
        for data, expected in KECCAK_VECTORS.items():
            self.assertEqual(keccak256(data).hex(), expected, data[:20])

    def test_empty_and_length(self):
        self.assertEqual(len(keccak256(b"")), 32)
        self.assertEqual(len(keccak256(b"x" * 1000)), 32)

    def test_differs_from_sha3(self):
        import hashlib

        self.assertNotEqual(keccak256(b"abc").hex(), hashlib.sha3_256(b"abc").hexdigest())


class Secp256k1Tests(unittest.TestCase):
    def test_address_from_key(self):
        self.assertEqual(private_key_to_address(int(TEST_KEY, 16)), TEST_ADDRESS)

    def test_recover_roundtrip(self):
        digest = keccak256(b"docsmith")
        r, s, v = sign_digest(digest, int(TEST_KEY, 16))
        self.assertIn(v, (27, 28))
        self.assertEqual(recover_address(digest, r, s, v), TEST_ADDRESS)

    def test_low_s_is_canonical(self):
        n = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
        digest = keccak256(b"docsmith")
        r, s, _v = sign_digest(digest, int(TEST_KEY, 16))
        self.assertLessEqual(s, n // 2)


class Eip712Tests(unittest.TestCase):
    def test_digest_matches_reference(self):
        digest = encode_transfer_with_authorization(domain=DOMAIN, message=MESSAGE)
        self.assertEqual(digest.hex(), EIP712_DIGEST)

    def test_signature_matches_reference(self):
        digest = bytes.fromhex(EIP712_DIGEST)
        r, s, v = sign_digest(digest, int(TEST_KEY, 16))
        signature = "0x" + (r.to_bytes(32, "big") + s.to_bytes(32, "big") + bytes([v])).hex()
        self.assertEqual(
            signature,
            "0x0111cad400e479a5dbe40761d2b50fa8ae5e87852685159894ae8013a583957f5"
            "fae8b3185b230764e6d73edc6f5f437054e3d0d3b5eab9f3bd203370c8b30a01b",
        )


class _FakeGateway(BaseHTTPRequestHandler):
    """A local stand-in for the x402 gateway."""

    challenge = {
        "x402Version": 2,
        "resource": {"url": "http://127.0.0.1/v1/invoice/parse"},
        "accepts": [
            {
                "scheme": "exact",
                "network": "eip155:8453",
                "amount": "10000",
                "asset": "0x833589fCD6eDb6E08f4c7C32D4f71b54bda02913",
                "payTo": "0x7D3142475b7f1E59908f44990267bA06aBEB7B8D",
                "maxTimeoutSeconds": 120,
                "extra": {"name": "USD Coin", "version": "2"},
            }
        ],
        "extensions": {"bazaar": {"info": {"tags": ["documents"]}}},
    }

    def log_message(self, *args):  # silence the test output
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        signature = self.headers.get("PAYMENT-SIGNATURE")
        if not signature:
            body = json.dumps(self.challenge).encode()
            self.send_response(402)
            self.send_header("Content-Type", "application/json")
            self.send_header("PAYMENT-REQUIRED", base64.b64encode(body).decode())
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        payload = json.loads(base64.b64decode(signature).decode())
        assert payload["accepted"]["amount"] == "10000"
        assert payload["payload"]["authorization"]["to"].lower() == \
            "0x7d3142475b7f1e59908f44990267ba06abeb7b8d"
        body = json.dumps({"ok": True, "result": {"invoice": {"total": 1.0}}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("PAYMENT-RESPONSE", base64.b64encode(b'{"txHash":"0xabc"}').decode())
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ClientFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _FakeGateway)
        cls.base_url = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_dry_run_returns_the_challenge_and_pays_nothing(self):
        client = X402Client(base_url=self.base_url, private_key=TEST_KEY)
        result = client.post("/v1/invoice/parse", {"text": "hi"}, dry_run=True)
        self.assertIn("paymentRequired", result)
        accepts = result["paymentRequired"]["accepts"][0]
        self.assertEqual(accepts["amount"], "10000")

    def test_paid_flow_signs_and_settles(self):
        client = X402Client(base_url=self.base_url, private_key=TEST_KEY)
        result = client.post("/v1/invoice/parse", {"text": "hi"})
        self.assertNotIn("paymentRequired", result)
        self.assertTrue(result["ok"])
        self.assertEqual(result["result"]["invoice"]["total"], 1.0)
        self.assertIn("settlement", result["payment"])

    def test_no_key_returns_the_challenge_instead_of_raising(self):
        client = X402Client(base_url=self.base_url)
        result = client.post("/v1/invoice/parse", {"text": "hi"})
        self.assertIn("paymentRequired", result)

    def test_bad_private_key_is_rejected(self):
        with self.assertRaises(ValueError):
            X402Client(base_url=self.base_url, private_key="0xdeadbeef")

    def test_private_key_is_never_echoed(self):
        client = X402Client(base_url=self.base_url, private_key=TEST_KEY)
        self.assertNotIn(TEST_KEY[2:].lower(), repr(client.__dict__))


class LiveDryRunTests(unittest.TestCase):
    """Talks to the live API, but only to read the 402 challenge."""

    def test_live_dry_run(self):
        client = X402Client()
        try:
            result = client.post("/v1/invoice/parse", {"text": "Invoice INV-1 total $1.00"},
                                  dry_run=True)
        except (X402Error, OSError) as exc:
            self.skipTest("live API unreachable from this runner: %s" % exc)
        self.assertIn("paymentRequired", result)
        accepts = result["paymentRequired"]["accepts"][0]
        self.assertEqual(accepts["amount"], "10000")
        self.assertEqual(accepts["asset"].lower(),
                         "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913")
        self.assertEqual(accepts["payTo"].lower(),
                         "0x7d3142475b7f1e59908f44990267ba06abeb7b8d")


if __name__ == "__main__":
    unittest.main()
