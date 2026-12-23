# Server guide

One Docker Compose project, `business-connector`, on `127.0.0.1:18121`, behind Caddy at `connect.mehzsolution.com`.

## Private settings

Four files in `/srv/apps/business-connector/shared/` (root only). `install.sh` moves them there from `incoming/`.

| File | Values |
|---|---|
| `db.env` | `POSTGRES_PASSWORD`, `OWNER_PASSWORD`, `APP_PASSWORD` |
| `migrate.env` | `BC_DATABASE_URL` with the table owner's account |
| `app.env` | `BC_PUBLIC_URL`, `BC_DATABASE_URL` with the app's account, `BC_SECRET_KEY`, `BC_ENCRYPTION_KEYS`, `BC_GOOGLE_...`, `BC_HUBSPOT_...`; for AI drafts `BC_ANTHROPIC_KEY` and `BC_OPENROUTER_KEY`; for Android links the signing certificate |
| `backup.env` | one line: the backup password |

Without `BC_ENCRYPTION_KEYS` the saved connections, authenticator codes, voice notes, photos and PDFs in a backup cannot be opened. Keep a copy off the server.

## Release

```sh
deploy/package.sh 20261221-01                       # on the PC, from a clean commit
sudo bash /srv/apps/business-connector/releases/20261221-01/install.sh
```

Go back: run `install.sh` of the earlier release. Database changes must stay usable by the release before them. After going back from the first release with apps to 20261221-04, do not remove a business: the old command does not know the new tables and stops with an error, without removing anything. Go forward again first.

Before a release, `deploy/rehearse.sh` runs these same files on the PC under other names and ports: start, invite, backup, trial restore, real restore, restart, key change and removal of a business. It removes everything it made.

## Invite an owner

```sh
docker exec business-connector-app-1 python manage.py invite --business "Name" --email you@example.com --timezone Asia/Dhaka
```

The link works once, for 72 hours. The same command makes a new link for an owner who forgot the password.

## An owner lost the phone

The lost phone may hold the app, the mailbox and the authenticator, so never send a link to the account's address before you know who is asking.

```sh
docker exec business-connector-app-1 python manage.py lost_phone --email you@example.com --end          # first: ends every device, session and Claude
docker exec business-connector-app-1 python manage.py lost_phone --email you@example.com --code <recovery code>   # the owner reads a code to you: prints a new link
docker exec business-connector-app-1 python manage.py lost_phone --email you@example.com --contact      # shows the second contact, to ask there
```

Without a recovery code and without a second contact there is no safe way. Say so.

## AI

```sh
docker exec business-connector-app-1 python manage.py ai show            # cost this month, cap, on or off
docker exec business-connector-app-1 python manage.py ai off             # for everybody, at once
docker exec business-connector-app-1 python manage.py ai spent 3.20      # correct this month's cost from the companies' bills
docker exec business-connector-app-1 python manage.py figures            # waiting and failed jobs, cost, removals: no names, no content
```

The log warns when 80% of the monthly cap is spent. Nobody is told by message yet, so look at `figures` daily during a pilot. Set a monthly limit in both companies' consoles too.

## Backup and restore

`backup.sh` runs every day at 21:17 UTC, deletes copies before they are 14 days old, encrypts, and reads each copy back. Voice notes, photos and PDFs are copied to the volume `business-connector_copies`, one folder a day. They are encrypted by the app already, and a new day takes unchanged files from the day before, so it needs little space. The app cannot reach these copies. **Both kinds of copies are on the same server**, so they do not help when the server is lost.

```sh
sudo bash current-release/restore.sh backups/<file>          # trial, live data untouched
sudo bash current-release/restore.sh backups/<file> --live   # really go back
```

After a real restore, every owner needs a new invitation link and connects the tools and Claude again. They sign in again on their devices. A device may hold documents that are newer than the copy, so the app then asks the owner to confirm the last numbers and to check those documents before anything new is issued. What owners removed after the copy was made is removed again by itself. AI is off until you run `manage.py ai on`. This is on purpose: an old copy must not bring back an old password or removed access. The data from before the restore is kept for 13 days as `connector_before_<time>`.

## Remove a business

An owner can ask for it on the page `/account/remove`. All access ends at once, and `remove-due.sh` (daily, 20:47 UTC) removes everything 7 days later unless the owner cancels. When an owner asks you directly:

```sh
sudo bash current-release/remove-business.sh owner@example.com             # only counts
sudo bash current-release/remove-business.sh owner@example.com --confirm   # removes everything, cannot be undone
```

Ask the owner to disconnect Google first, because that also ends the permission at Google. Backups lose the data within 14 days. If an older backup is restored in that time, the restore removes the business again. Bookings and customers in the owner's own Google and HubSpot accounts stay.

## Outside check

`.github/workflows/uptime.yml` is planned twice an hour, but GitHub starts it far less often: 7 times in the first 42 hours. So a stop can go unnoticed for hours; a pilot with customers needs a second checker outside GitHub. GitHub also stops it after 60 days without a change in the repository; then switch it on again under Actions.

## When something is wrong

| Sign | Look at |
|---|---|
| `/readyz` says "not ready" | `docker logs business-connector-db-1`, free disk space |
| A tool "needs connecting again" | the owner opens Connections; Google testing access ends after 7 days |
| Requests stay on "Not sure yet" | the provider is not answering; they settle by themselves when it is back |
| Encryption key may be known to others | 1. Put a new key first in `BC_ENCRYPTION_KEYS` and keep the old one after it. 2. Run `install.sh` again. 3. `docker exec business-connector-app-1 python manage.py reseal`. 4. Remove the old key and run `install.sh` again. If the database was copied too, also ask owners to disconnect and connect their tools and send them new invitation links |
