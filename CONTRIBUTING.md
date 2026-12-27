# Contributing to ReelManch

Thanks for helping. ReelManch is a self-hosted tool: everyone runs it with their own accounts,
so changes must keep working for any channel, not just yours.

## Before you start

- Read [docs/PRD.md](docs/PRD.md) (what's in and out of scope) and
  [docs/RULES.md](docs/RULES.md) (coding rules). Anything listed as out of scope - engagement
  bots, auto-posting AI text, a hosted multi-user service - won't be merged.
- For anything bigger than a small fix, open an issue first so the design can be agreed.

## Set up

```console
git clone <your fork>
cd reelmanch
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
pre-commit install              # scans each commit for secrets (gitleaks)
cd web && npm ci && npm run build && cd ..
```

ffmpeg on PATH is needed for the `edit/` tests (they skip without it). The gitleaks hook is
built with Go the first time it runs. CI runs the same scan over the full history.

## Make a change

1. Branch from `main`.
2. Follow [docs/RULES.md](docs/RULES.md): thin CLI/API, `ChannelConfig` everywhere, private by
   default, nothing posted without a human, UTF-8 subprocess calls, plain ASCII console output.
3. Add or update tests. Tests never call real platform APIs: stub the client (see
   `tests/test_upload.py`).
4. Keep `docs/` in step: new modules in ARCHITECTURE.md, shipped tasks in TASKS.md.
5. Run the same checks as CI. `npm run local` runs them all and then starts the app, or one by one:

   ```console
   ruff check .
   mypy src api
   pytest
   cd web && npm run lint && npm run build
   ```

## Never commit

Real `channels.yaml`, anything in `secrets/`, tokens, `.env`, videos, or personal data
(real channel names, video IDs, paths, emails) in code, tests or docs. Use made-up examples
such as `my-channel` or `mybrand`.

## Security issues

Don't open a public issue for a vulnerability; contact the maintainer privately first. See
[SECURITY.md](SECURITY.md).

## Licence

By contributing, you agree that your contributions are licensed under the
[Apache-2.0 licence](LICENSE).
