# BIFROST backup and recovery procedure (demonstration deployment)

BIFROST stores everything in two places:

| What | Where |
| --- | --- |
| Database (shelters, users, inventory, reports, notifications, audit log, approvals, announcements) | `D:\BIFROST\shelters.db` (or the path in the `BIFROST_DB` environment variable) |
| Uploaded report evidence photos | `D:\BIFROST\uploads\` (or the path in `BIFROST_UPLOADS`) |

## Backup

Run from PowerShell while the development server is stopped (stopping the
server avoids copying a file mid-write):

```powershell
Stop the server (Ctrl+C in its window), then:

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
Copy-Item "D:\BIFROST\shelters.db" "D:\BIFROST\shelters-$stamp.db.bak"
Copy-Item -Recurse "D:\BIFROST\uploads" "D:\BIFROST\uploads-$stamp.bak"
```

Keep at least one backup on a different drive. The `.flask_secret` file
should also be copied if you want existing logins to stay valid after a
restore; if it is lost, staff simply sign in again.

## Restore

1. Stop the server.
2. Copy the chosen backup over the live files:
   ```powershell
   Copy-Item "D:\BIFROST\shelters-YYYYMMDD-HHMMSS.db.bak" "D:\BIFROST\shelters.db" -Force
   Copy-Item -Recurse "D:\BIFROST\uploads-YYYYMMDD-HHMMSS.bak" "D:\BIFROST\uploads" -Force
   ```
3. Start the server again (`D:\BIFROST\.venv\Scripts\python.exe app.py`).
   `init_db()` runs on start-up, adds any missing columns/tables to the
   older backup and preserves every row - the audit log included.

## Notes and limits

- The audit log is append-only through the application: no route, portal
  or CLI command deletes audit rows. Restoring an old database file,
  however, replaces the whole file - that is why backups themselves must
  be kept somewhere only trusted people can reach.
- Deleting `shelters.db` resets the demo to freshly seeded fictional
  shelters and removes all staff accounts; use `manage.py create-admin`
  again afterwards.
- SQLite writes are committed per request, so a crash loses at most the
  single operation in flight, not the database.
