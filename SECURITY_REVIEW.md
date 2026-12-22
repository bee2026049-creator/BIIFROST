# BIFROST security review — uploaded snapshot

Review date: 22 December 2026  
Scope: static review of the project archive available in this conversation. This is not a penetration test, a formal audit, or a guarantee that the application is secure.

## Changes made in this cleaned team copy

- Removed the local `.flask_secret` key file.
- Removed `shelters.db`, which contained one administrator account and operational demo records. The database must be created locally by each teammate.
- Removed `.git`, the staged source backup ZIP, the `.venv`, Python bytecode caches, and any uploaded evidence files.
- Replaced `.gitignore` with broader rules for secrets, environment files, local databases, uploads, archives, backups, virtual environments, caches, and local IDE files.
- Changed the local development server to `debug=False` and kept it bound to `127.0.0.1`.
- Added baseline headers: `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and `Permissions-Policy`.
- Made `SESSION_COOKIE_SECURE` and HSTS conditional on `BIFROST_ENV=production`. Use that setting only after HTTPS is configured.
- Added request form memory and part-count limits.

## Positive controls observed in the source

- Passwords are hashed with Werkzeug's password-hashing helper; plaintext passwords are not stored by the application code.
- CSRF validation is called in every POST route found in this snapshot.
- Main staff portals and administrative actions use backend role checks. Hiding a button is not the only access control.
- The login handler clears the old session before assigning the authenticated user ID.
- The session cookie uses `HttpOnly` and `SameSite=Lax`.
- SQL values are passed as SQLite query parameters in the reviewed query code. The only query f-string found is the internal `PRAGMA table_info` helper that receives internal table names.
- Uploaded filenames are random, upload size is capped, and report-image routes require responder/admin/auditor access.
- Jinja templates use normal autoescaping; the map's HTML panel escapes the shelter text before inserting it.
- The admin CLI creates accounts locally rather than offering public self-registration.

## Remaining issues before any internet-facing deployment

1. **Image validation is incomplete.** The current upload route checks extension, a short file signature, and a 2 MB size limit, but does not fully decode and re-encode images. Re-encode only PNG/JPEG/WEBP with a maintained, patched image library; enforce pixel/dimension limits; strip metadata; and store files outside the web root or behind an authenticated download handler.
2. **Rate limiting is only a demo control.** Login lockouts and report limits are in-memory and per-process. The login-failure dictionary can grow with many different usernames. Use bounded input lengths and a shared rate-limiting store at deployment (plus edge/WAF protection). Avoid permanent account lockout that an attacker can trigger against a real user.
3. **Input length limits need to be comprehensive.** Add explicit maximum lengths to usernames, passwords, shelter names/addresses, contact details, report descriptions, announcement text, reasons, filters, and other free-text fields. Reject overlong values on the server.
4. **Password policy needs strengthening.** New staff accounts currently accept passwords of 8 characters. For accounts without MFA, use a long unique passphrase (15+ characters), allow long passwords (at least 64 characters), set a sensible hard maximum to bound resource use, and do not impose arbitrary character-composition rules. Consider MFA for a real deployment.
5. **Content Security Policy is not configured.** The map template contains inline JavaScript and loads Leaflet from `unpkg.com`, so a strict CSP needs a nonce or moving that script to a static file, then an explicit allowlist for the required map tile/geocoding services. Add Subresource Integrity or self-host a pinned Leaflet build after testing.
6. **HTTPS and production serving are not configured here.** Do not expose Flask's development server. Before deployment use a production WSGI server (Waitress is suitable for Windows), HTTPS, secure cookies, HSTS only after HTTPS is working, a correctly configured reverse proxy, and appropriate host/origin restrictions.
7. **No production-grade central monitoring/alerting is configured.** Add structured logs, log retention, alerting, and make sure passwords, session cookies, secret keys, and reporter contact details are never logged.
8. **Database protection is local-file protection only.** SQLite and the audit table can be changed by anyone who can edit the database file. Restrict filesystem permissions, keep encrypted backups outside Git, test restoration, and consider a managed database with least-privilege credentials for a multi-user production deployment.
9. **Privacy and retention need a policy.** Public reports can contain reporter names/contact details and uploaded photos. Define what is collected, why, who can see it, how long it is kept, how deletion requests are handled, and get consent before using real personal data. Do not upload real people's data to a public repository.
10. **External map services receive network/location information.** Map tiles and geocoding use OpenStreetMap services. Explain this in a privacy notice and check the current usage policies before public deployment.
11. **Emergency-data safety is a product risk.** All included shelters and announcements are fictional. Do not publish the system as an operational emergency directory until locations, capacity, phone contacts, language, update freshness, and escalation procedures are verified by authorized local organizations.
12. **More security tests are needed.** Add tests for every role/route combination, direct-object reference access, malformed image payloads, huge fields, login throttling, cross-user notification access, stale sessions after password changes, error paths, and backup/restore. Re-run all tests after each change.
13. **Dependency maintenance is ongoing.** Keep Python and every direct/transitive dependency patched. Run `pip-audit` and review Dependabot alerts. Pin reviewed dependency versions; do not blindly upgrade without running tests.
14. **Git history must be checked separately.** A `.gitignore` rule does not remove already staged or committed files. Before first push, inspect `git status`, `git ls-files`, and staged diffs. If a secret was ever pushed, rotate it and follow GitHub's sensitive-data removal process.

## Snapshot-specific release blockers found

The supplied ZIP included `.flask_secret`, `shelters.db`, `.git`, `.venv`, `__pycache__`, and an embedded source ZIP. Its Git index had `.flask_secret` and the embedded ZIP staged. There were no commits or remotes in the `.git` folder in this snapshot, but that does not prove the user's current working folder has not changed since the archive was created.

The supplied SQLite database had one administrator account, five shelter rows, 45 inventory rows, one announcement, and one audit entry. Its password hash and operational data should not be shared. The secret file was included in the archive, so rotate the local Flask secret before treating the original working copy as shareable.

## Verification limitation

I could not execute the bundled test scripts in this review environment because Flask is not installed in the Linux review runtime. The archive contains a Windows virtual environment, which cannot be used as a Linux test environment. The test scripts are included in the cleaned team copy and should be run after installing `requirements.txt` on Windows.

## Local checks to run on Windows before the first push

Run these from the project folder after activating `.venv`:

```bat
python -m pip install --upgrade pip
python -m pip install pip-audit bandit
pip-audit -r requirements.txt
bandit -r . -x .venv,__pycache__
python -m compileall -q .
python test_shelter_module.py
python test_roles_module.py
python test_full_module.py
```

Review every warning rather than automatically ignoring it. Run each test script in its own Python process as shown. These tests are not a substitute for a manual authorization and upload review.

15. **Upload tests currently overstate what they validate.** `test_full_module.py` calls an eight-byte PNG signature followed by zero bytes a “valid PNG”. That is not a full image-decode test. The production upload code also accepts a WEBP candidate based only on the `RIFF` prefix and does not verify the `WEBP` marker at bytes 8–11 or match the detected image format to the suffix. Add real image fixtures and full decode/re-encode tests.
16. **Password hashing parameters and policy need review.** Werkzeug 3.1 documents its default as `scrypt:32768:8:1`; OWASP's listed scrypt configurations use stronger cost combinations, and Argon2id is preferred where available. Benchmark a stronger setting on the target hardware, update password minimum/maximum lengths, and test login/create/reset flows. Do not simply switch hash formats without ensuring older stored hashes continue to verify or are rehashed on login.
