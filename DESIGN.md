# Design

Colors and sizes live in `design/tokens.json`; the variables at the top of `connector/static/app.css` are made from it. Change them only there, then run `uv run python design/export.py`.

- **Feel:** calm and plain, like a paper slip you sign. The approval page is the one place with emphasis: a card with a green top edge that shows the exact change.
- **Colors:** green is the brand and "yes". Red is only for problems, amber only for waiting or not sure. State is always written in words too, never color alone. Dark mode has its own values.
- **Type:** the device's own font, so nothing is loaded from other sites and Bangla names show well.
- **Parts:** `card`, `card slip` (approval), `note`, `state`, `button`, `button quiet`, `choices`, `list`, `paper` (lines and totals of a document). Reuse these before adding new ones.
- **Rules:** no scripts at all; every page works with a keyboard; targets are at least 44 px high; pages fit 320 px width.
- **Words:** short and direct. Buttons say what happens: "Yes, do it", "No, refuse".
- **Target:** WCAG 2.2 AA.

## Android, iPhone and Windows apps

Built on 23 December 2026, not tried with business owners yet, so everything here can still change. The iPhone app followed on 24 December. Material 3 on Android, Fluent on Windows, and Apple's own bars, sheets and gestures on the iPhone. Each app follows the habits of its own platform, and all keep the feel described above. Screens, states and words: `docs/apps.md`.

- **The idea: a job book with tear-off slips.** Each document in a list, and each note on the phone, is a slip: customer, work and amount on the white part, and a stub behind a line of holes that carries the state. The stub has the color of the state, always with words, and with an icon when the state is good, waiting or bad. This is the one thing to remember; everything around it stays quiet.
- **Deep green band** (`mast`): the title area on the phone, the side menu and title bar on the PC. The pages lie on `bench`, a soft grey green, and content lies on white cards. No shadows. The fields and the card for an approval have an edge; in a Windows contrast theme the other cards get one too.
- **Yellow** (`signal`) only for the one button that starts a job: "Speak a note" and "Sign in" on the phone, "New quote" on the PC. Never for a state, a count or a second button.
- **Green buttons** do the main thing on a page. Side buttons are soft green; on the phone they are white on a colored ground.
- **Lettering.** Titles and money are bold and narrow, like the sign on a van, so long amounts fit: `sans-serif-condensed` on Android, the narrow width of the system font on the iPhone, `Bahnschrift` on Windows. All sentences use the device's own font. Nothing is loaded.
- **Corners.** 4 for paper (documents, list rows, tick boxes), 10 for cards and buttons, 14 for slips.
- **A document is one sheet of paper**, also while it is a draft: customer, lines and total together. On a wide window the lines are a table; on a narrow one the fields go below the name.
- **Parts.** Android, `ui/Parts.kt`: `Page`, `Docket`, `Block`, `PaperSheet`, `ListRow`, `Strip`, `StateMark`, `Notice`, `Empty`, `MainButton`, `SideButton`. iPhone, `ios/App/Screens/Parts.swift`: the same names, with `PaperPart`, `Sheet` and `BandButton`. Windows, `Themes/Styles.xaml` and `Controls/`: `Docket`, `LineRow`, `PageHead`, `Notice`, `StateText`, `BcCard`, `BcSheet`, `BcRow`, `BcEmpty`. Use these before making a new one.
- **One place for values.** `design/tokens.json` holds colors, spacing, corner sizes and target sizes. `uv run python design/export.py` writes them into `app.css`, the themes of the three apps; `--check` fails when one is out of date. Never edit the made files.
- **Real conditions.** One hand, wet or dirty hands, bright sun, no signal, in a hurry. The main action sits where the thumb reaches. Nothing important needs a small target, a long press or color alone.
- **What the owner approves is completely visible.** Amounts and totals never sit outside the screen, at any width or text size.
- **Honest AI.** A draft shows what was heard, which lines of the price list were used and what was unsure. It is marked as made by AI until the owner issues it. One tap fixes a line.
- **Words:** the same short, direct words as on the pages. Buttons say what happens.
- **Targets:** on Android, TalkBack, text size up to 200% and touch targets of at least 48 dp. On the iPhone, VoiceOver, the largest text size and targets of at least 44 points. On Windows, keyboard only, Narrator, contrast themes and text scaling.
