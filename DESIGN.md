# Design

Colors and sizes live in `design/tokens.json`; the variables at the top of `connector/static/app.css` are made from it. Change them only there, then run `uv run python design/export.py`.

- **Feel:** calm and plain, like a paper slip you sign. The approval page is the one place with emphasis: a card with a green top edge that shows the exact change.
- **Colors:** green is the brand and "yes". Red is only for problems, amber only for waiting or not sure. State is always written in words too, never color alone. Dark mode has its own values.
- **Type:** the device's own font, so nothing is loaded from other sites and Bangla names show well.
- **Parts:** `card`, `card slip` (approval), `note`, `state`, `button`, `button quiet`, `choices`, `list`, `paper` (lines and totals of a document). Reuse these before adding new ones.
- **Rules:** no scripts at all; every page works with a keyboard; targets are at least 44 px high; pages fit 320 px width.
- **Words:** short and direct. Buttons say what happens: "Yes, do it", "No, refuse".
- **Target:** WCAG 2.2 AA.

## Android and Windows apps

Built on 23 December 2026, not tried with business owners yet, so everything here can still change. Material 3 on Android and Fluent on Windows. Each app follows the habits of its own platform, and both keep the feel described above. Screens, states and words: `docs/apps.md`.

- **One place for values.** `design/tokens.json` holds colors, spacing, corner sizes and target sizes. `uv run python design/export.py` writes them into `app.css`, the Android theme and the Windows theme; `--check` fails when one is out of date. Never edit the made files.
- **Real conditions.** One hand, wet or dirty hands, bright sun, no signal, in a hurry. The main action sits where the thumb reaches. Nothing important needs a small target, a long press or color alone.
- **What the owner approves is completely visible.** Amounts and totals never sit outside the screen, at any width or text size.
- **Honest AI.** A draft shows what was heard, which lines of the price list were used and what was unsure. It is marked as made by AI until the owner issues it. One tap fixes a line.
- **Words:** the same short, direct words as on the pages. Buttons say what happens.
- **Targets:** on Android, TalkBack, text size up to 200% and touch targets of at least 48 dp. On Windows, keyboard only, Narrator, contrast themes and text scaling.
