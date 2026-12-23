# The contract between the server and the apps

- `openapi.json`: every address, what it takes and what it gives. Made from `api/wire.py` and `api/routes.py` with `uv run python manage.py write_contract`; a test fails when it is out of date.
- `rules/`: cases that the server and both apps must pass, so that a preview on a phone shows the same sum as the server. `typed.json` is only for the apps: how they read a number that the owner types.
  - `totals.json`: sums and tax. The expected results were worked out with exact fractions, apart from the server's code.
  - `money.json`: how an amount is written.
  - `states.json`: what the owner can do with a document in each state.
  - `tones.json`: the color of each state, in the apps and on the web page.
  - `approval.json`: the exact text that the approval key of a device signs.

Changes start here. Inside v1 fields and codes are only added, never removed or given another meaning, because an installed app may be months old.
