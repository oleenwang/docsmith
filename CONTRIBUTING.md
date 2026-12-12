# Contributing

Thanks for looking. This is a small, deliberately boring codebase: standard
library only, no clever tricks, and tests that run anywhere.

## Ground rules

1. **No new runtime dependencies.** The core package must run on a bare Python
   install. If a feature genuinely needs a library, it goes behind an optional
   extra and a flag (see `pypdf` / `--pdf-engine` for the existing pattern).
2. **No OCR and no network calls are added to the core.** Scanned documents stay
   unsupported on purpose; the hosted API is where OCR lives.
3. **Never guess silently.** If a rule is uncertain, return a lower confidence,
   or `None` with a note. That is the whole point of `invoice.py`.
4. **Keep the tests dependency-free.** New behaviour needs a `unittest` test with
   an in-memory fixture, not a committed binary file.

## Development

```bash
git clone https://github.com/oleenwang/docsmith
cd docsmith
python -m unittest discover -s tests -v      # no install step needed
```

Run a command without installing anything:

```bash
python -m docsmith invoice examples/sample_invoice.txt
```

Optional PDF engine (not required for the tests):

```bash
pip install -e ".[pdf]"
python -m docsmith extract examples/sample.pdf --pdf-engine pypdf
```

## Pull requests

- Keep the diff focused; one concern per pull request.
- Add or update tests for every behaviour change.
- Update `CHANGELOG.md` under an "Unreleased" heading.
- If you are an AI agent, say so in the pull request description; AI-assisted
  contributions are welcome and are reviewed by the human owner before merge.

## Reporting a bug

Open an issue with:

- the exact command and the real output (including the exit code),
- a minimal input that reproduces the problem if you can share it,
- your Python version.

Please do not attach real invoices with personal data; redact them first.
