# Security Policy

## Scope

This repository contains:

- `docsmith/` -- the MIT-licensed local parsing engine. It does not make
  network calls, does not read configuration files and does not write outside
  the paths you pass to it.
- `x402_client.py` -- an x402 client that signs EIP-3009 payments **locally**.
- `mcp_server.py` -- an MCP server that calls the hosted API over HTTPS.

## Reporting a vulnerability

Please report security issues privately through GitHub's
["Report a vulnerability"](https://github.com/oleenwang/docsmith/security/advisories/new)
form on this repository. Include the affected file, a reproduction and the
impact. You will get an acknowledgement within 72 hours.

Do **not** open a public issue for an unfixed vulnerability.

## Handling keys in this repository

- **Never commit a private key, a seed phrase, a keystore or a `.env` file.**
  `.gitignore` excludes `.env*`, `*.wallet.json`, `*wallet*.json`, `*.key`,
  `*.pem` and `secrets/`. If you add another secret-shaped file, add a
  matching ignore rule in the same commit.
- `x402_client.py` reads the paying key from the `X402_PRIVATE_KEY` environment
  variable (or an explicit argument). It never prints it, never logs it and
  never sends it over the network -- only the resulting ECDSA signature leaves
  the machine.
- The examples default to `--dry-run`, which prints the 402 challenge and
  never signs anything. Money is only spent when you pass `--pay` **and**
  `X402_PRIVATE_KEY` is set.
- `mcp_server.py` never accepts, stores or requests a private key. It forwards
  a payment signature that you signed elsewhere.

## Payments are irreversible

USDC transfers on Base cannot be reversed. A payment authorization is bound to
a specific amount, payee, nonce and validity window; a fresh signature is
needed for every call. Before paying a third-party API, check that the
`payTo` address in the 402 challenge is the one you expect.
