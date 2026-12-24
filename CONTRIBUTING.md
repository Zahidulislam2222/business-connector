# For developers

## Start

Follow "Run it on your computer" in the [README](README.md), then read [architecture](docs/architecture.md). A good first path through the code: `connector/tools.py` (`request_booking`), `connector/actions.py` (`approve`), `tests/test_changes.py`.

## Rules that hold

1. No tool may approve, and no write to HubSpot or Google happens outside `connector/actions.py`. The one exception: connecting Google makes the booking calendar.
2. Settings and limits you may want to change live in `connector/settings.py`.
3. A new safety rule comes with a test that fails when the rule is removed.
4. Text from outside is cleaned in `connector/clean.py` and never treated as an instruction.
5. A released migration is never edited. A database change must also work with the release before it, so that going back stays possible.
6. No scripts in pages. Colors and sizes come from the top of `app.css`.
7. Scanner findings are fixed, not silenced. If no fix exists and the faulty part is not used, the owner can agree to an exception for that one finding, with its reason in `checks.yml` and a check that ends it.

## Before a pull request

```sh
uv run ruff format . && uv run ruff check . && uv run mypy && uv run pytest
uv run python design/export.py --check     # after a change in design/tokens.json
bash deploy/rehearse.sh     # when something in deploy/ changed
```

For the apps: the commands in the [Android](android/README.md), [iPhone](ios/README.md) and [Windows](windows/README.md) guides.

Please open an issue before a larger change. The [license](LICENSE) lets you read, run and evaluate the code on your own computer and propose changes here; it does not grant other uses. By sending a change you agree that it may be used in this project.

Security problems: see [SECURITY.md](SECURITY.md), not a public issue.
