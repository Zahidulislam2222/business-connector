# Design

All colors, type and spacing are variables at the top of `connector/static/app.css`. Change them only there.

- **Feel:** calm and plain, like a paper slip you sign. The approval page is the one place with emphasis: a card with a green top edge that shows the exact change.
- **Colors:** green is the brand and "yes". Red is only for problems, amber only for waiting or not sure. State is always written in words too, never color alone. Dark mode has its own values.
- **Type:** the device's own font, so nothing is loaded from other sites and Bangla names show well.
- **Parts:** `card`, `card slip` (approval), `note`, `state`, `button`, `button quiet`, `choices`, `list`. Reuse these before adding new ones.
- **Rules:** no scripts at all; every page works with a keyboard; targets are at least 44 px high; pages fit 320 px width.
- **Words:** short and direct. Buttons say what happens: "Yes, do it", "No, refuse".
- **Target:** WCAG 2.2 AA.
