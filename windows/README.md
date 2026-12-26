# Business Connector for Windows

The office app: customers, price list, drafts, quotes, invoices, credit notes, reminders and requests. It works without a connection and sends the work when there is one. Independent build by MehZ Solution. Built and tested, not in the Microsoft Store yet.

![The list of quotes and invoices](../docs/img/windows.png)

What the app must do is written in [docs/apps.md](../docs/apps.md), what the server answers in [contract/](../contract/README.md). An API change starts there.

## Build, test, run

You need the .NET SDK named in `global.json`. Everything else, also the Windows build tools, comes from NuGet. Visual Studio is not needed.

```
cd windows
dotnet build BusinessConnector.slnx -c Debug -p:Platform=x64
dotnet test BusinessConnector.Core.Tests
dotnet run --project BusinessConnector.App -p:Platform=x64
```

- `-c Release` and `-p:Platform=ARM64` work the same way. Warnings are errors.
- A Debug build talks to `http://localhost:8400`, a Release build to the live server. The address is one property, `ServerAddress`, in `Directory.Build.props`, or `-p:ServerAddress=https://...`. Only `https`, or `http` on this PC, is accepted.
- The build is self-contained: the folder runs on another PC without an installation.
- On a slow disk, `--artifacts-path <folder>` puts all output elsewhere.

The end-to-end tests use the real server on this PC. Start it in the folder above with `.venv/Scripts/python.exe manual-tests/run_apps.py`. They sign in with the test account in `.local/app-accounts.json`, through an HTTP client instead of a browser. When the server is not running they are skipped, not passed. `BC_TEST_SITE` and `BC_TEST_ACCOUNTS` point them to another local server and its accounts file.

## Structure

| Folder | What it holds |
|---|---|
| `BusinessConnector.Core/Wire` | the records of the contract |
| `BusinessConnector.Core/Rules` | sums, amounts, which button is allowed, what is signed. They pass the cases in `contract/rules` |
| `BusinessConnector.Core/Keys`, `Net` | keys, tokens, request proofs, sign-in, every request |
| `BusinessConnector.Core/Data` | the copy on this PC (SQLite) with the outbox in the same file |
| `BusinessConnector.Core/Sync` | edits, sending in order, reading changes, restore, approvals |
| `BusinessConnector.Core/Screens` | one view model for each page, without any UI type |
| `BusinessConnector.Core.Tests` | tests of all that, with a stand-in server, and the end-to-end class |
| `BusinessConnector.App` | WinUI 3: pages, controls, and what only Windows can do (`Services`) |

How an edit travels: a page calls `Edits`, which writes the new record and an outbox entry in one transaction. The page shows the copy at once. `Engine` reads the server's changes, sends the outbox in order, and reads again. An entry that the server refused is parked and shown under "Needs you". Nothing is dropped silently.

- **Colors** come only from `Themes/Tokens.xaml`, which `design/export.py` makes. Never edit it. `Themes/Controls.xaml` gives the standard controls these colors, `Themes/Styles.xaml` holds sizes and shapes. The look and its parts: [`DESIGN.md`](../DESIGN.md#android-iphone-and-windows-apps).
- **Keys:** the request key is a Windows key that cannot be exported. Approvals are signed with Windows Hello. Without Windows Hello the owner approves on the web page.
- **Data on the PC:** `%LocalAppData%\BusinessConnector` holds `copy.db`, opened PDFs, `session.bin` (encrypted for the Windows user) and `problems.log`. The log has only kinds of errors and places in the code. The copy itself is not encrypted by the app; use BitLocker or device encryption.
- **`Testing/Hooks.cs`** lets a script look at the real window. It works only when `BC_TEST_FOLDER` is set, and the project file leaves it out of every build that is not Debug.

## Keyboard

Ctrl+N new (quote, customer or price), Ctrl+Shift+N new invoice, Ctrl+F search, Ctrl+S save, Ctrl+Enter look and issue, Ctrl+O open the PDF, F5 sync, Alt+Left back.

## A release for the Microsoft Store, later

Not done yet. It needs the owner for the first two steps.

1. A Partner Center account, and the reserved name.
2. Copy the identity name, the publisher and the publisher's display name from Partner Center into `BusinessConnector.App/Package.appxmanifest`.
3. Raise `Version` and `AppVersionNumber` in `Directory.Build.props`, and `Version` in the manifest. The server refuses versions older than the oldest it supports, so raise that number on the server only after the new version is out.
4. Make the packages, once for `x64` and once for `ARM64`:

   ```
   dotnet build BusinessConnector.App -c Release -p:Platform=x64 -p:WindowsPackageType=MSIX -p:GenerateAppxPackageOnBuild=true -p:AppxPackageSigningEnabled=false -p:UapAppxPackageBuildMode=SideloadOnly -p:AppxBundle=Never -p:AppxSymbolPackageEnabled=false -p:AppxPackageDir=<folder>/
   ```

   The result is one unsigned `.msix`. The build warns that `mspdbcmf.exe` is missing; that is only about a file with symbols. The mode `StoreUpload` needs Visual Studio.

5. Run the Windows App Certification Kit, then upload the packages. The Store signs them. A package outside the Store needs a certificate of your own. A certificate or key never goes into this repository.
6. Check on a real PC: Windows Hello, a notification, the share window, Narrator, a contrast theme and 200% text size.
