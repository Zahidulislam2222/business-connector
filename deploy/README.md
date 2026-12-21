# Server guide

One Docker Compose project, `business-connector`, on `127.0.0.1:18121`, behind Caddy at `connect.mehzsolution.com`.

## Private settings

Four files in `/srv/apps/business-connector/shared/` (root only). `install.sh` moves them there from `incoming/`.

| File | Values |
|---|---|
| `db.env` | `POSTGRES_PASSWORD`, `OWNER_PASSWORD`, `APP_PASSWORD` |
| `migrate.env` | `BC_DATABASE_URL` with the table owner's account |
| `app.env` | `BC_PUBLIC_URL`, `BC_DATABASE_URL` with the app's account, `BC_SECRET_KEY`, `BC_ENCRYPTION_KEYS`, `BC_GOOGLE_...`, `BC_HUBSPOT_...` |
| `backup.env` | one line: the backup password |

Without `BC_ENCRYPTION_KEYS` the saved connections and authenticator codes in a backup cannot be opened. Keep a copy off the server.

## Release

```sh
deploy/package.sh 20261221-01                       # on the PC, from a clean commit
sudo bash /srv/apps/business-connector/releases/20261221-01/install.sh
```

Go back: run `install.sh` of the earlier release. Database changes must stay usable by the release before them.

Before a release, `deploy/rehearse.sh` runs these same files on the PC under other names and ports: start, invite, backup, trial restore, real restore, restart, key change and removal of a business. It removes everything it made.

## Invite an owner

```sh
docker exec business-connector-app-1 python manage.py invite --business "Name" --email you@example.com --timezone Asia/Dhaka
```

The link works once, for 72 hours. The same command makes a new link for an owner who lost the phone or password.

## Backup and restore

`backup.sh` runs every day at 21:17 UTC, deletes copies before they are 14 days old, encrypts, and reads each copy back.

```sh
sudo bash current-release/restore.sh backups/<file>          # trial, live data untouched
sudo bash current-release/restore.sh backups/<file> --live   # really go back
```

After a real restore, every owner needs a new invitation link and connects the tools and Claude again. This is on purpose: an old copy must not bring back an old password or removed access. The data from before the restore is kept for 13 days as `connector_before_<time>`.

## Remove a business

When an owner asks for deletion:

```sh
sudo bash current-release/remove-business.sh owner@example.com             # only counts
sudo bash current-release/remove-business.sh owner@example.com --confirm   # removes everything, cannot be undone
```

Ask the owner to disconnect Google first, because that also ends the permission at Google. Backups lose the data within 14 days. If an older backup is restored in that time, run it again. Bookings and customers in the owner's own Google and HubSpot accounts stay.

## Outside check

`.github/workflows/uptime.yml` looks at the live site about twice an hour. GitHub can start it late, and stops it after 60 days without a change in the repository; then switch it on again under Actions.

## When something is wrong

| Sign | Look at |
|---|---|
| `/readyz` says "not ready" | `docker logs business-connector-db-1`, free disk space |
| A tool "needs connecting again" | the owner opens Connections; Google testing access ends after 7 days |
| Requests stay on "Not sure yet" | the provider is not answering; they settle by themselves when it is back |
| Encryption key may be known to others | 1. Put a new key first in `BC_ENCRYPTION_KEYS` and keep the old one after it. 2. Run `install.sh` again. 3. `docker exec business-connector-app-1 python manage.py reseal`. 4. Remove the old key and run `install.sh` again. If the database was copied too, also ask owners to disconnect and connect their tools and send them new invitation links |
