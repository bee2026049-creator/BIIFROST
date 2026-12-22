# BIFROST security notes and documented limitations

This project is a local demonstration of an emergency shelter coordination
platform. The paragraphs below record what is protected, how, and what is
deliberately out of scope.

## What is protected

- **Authentication**: passwords are stored only as Werkzeug salted hashes;
  plaintext passwords never reach the database or the audit log. Five
  failed logins lock the username for 15 minutes.
- **Sessions**: signed cookies (`BIFROST_SECRET_KEY` environment variable,
  or a generated local `.flask_secret` file). HttpOnly and SameSite=Lax are
  set; logout clears the session and rotates the CSRF token.
- **Authorization**: every portal route is wrapped in backend role checks
  (`security.role_required`). Manager routes additionally verify the
  shelter is assigned to that manager. Public visitors cannot reach any
  administrative URL - automated tests confirm both redirects and 403s.
- **CSRF**: every state-changing form embeds a session-bound token; POSTs
  without it are rejected with HTTP 400.
- **Audit trail**: shelter changes, occupancy and inventory updates,
  account changes, report workflow steps, approvals and escalations are
  appended to `audit_log` with user, role, previous/new value, reason and
  reference where relevant. Nothing in the app deletes audit rows.
- **Approvals**: permanent shelter deletion and deactivation require a
  reason plus approval by a *different* administrator; the requester cannot
  approve their own request.
- **Uploads**: report photos are restricted to PNG/JPG/WEBP, checked by
  both extension and file signature, capped at 2 MB, stored under random
  hex filenames, and served only to responder/admin/auditor sessions.
- **Public data exposure**: shelter detail pages show resource status
  labels (Sufficient/Low/Critical/Unavailable) only. Quantities, minimum
  thresholds, updater identities, notes and restricted medical stock are
  staff-only. Staff contact information is never published; only the
  explicitly public contact field is shown.

## Documented limitations

1. **Transport security**: the development server runs plain HTTP on
   127.0.0.1. Real deployment needs HTTPS, `SESSION_COOKIE_SECURE=True`,
   and a production WSGI server before any real use.
2. **Spam protection is heuristic**: the public report form uses a CSRF
   token, a honeypot, a minimum fill time and a per-session rate cap. A
   determined attacker with fresh sessions could still submit many reports;
   production use needs a real CAPTCHA or equivalent.
3. **In-memory rate limiters**: login lockouts and report counters live in
   process memory and reset when the server restarts. They are also
   per-process, so they weaken under multiple workers.
4. **Escalation channel**: escalating a report records an urgent
   notification and audit entry only. No real contact with district
   authorities, rescue organizations, police or military is implemented,
   and none should be without official authorization and tested channels.
5. **Audit trail trust boundary**: the trail is append-only at the
   application layer. Anyone with direct filesystem access to
   `shelters.db` can technically edit any table, including `audit_log`.
   The backup procedure therefore treats database-file copies as
   trusted artifacts.
6. **Translations**: Hindi strings in `i18n.py` are developer-written
   demonstration text. Human review is required before publishing real
   emergency instructions in Hindi.
7. **Map/routing services**: Leaflet tiles, Nominatim geocoding and OSM
   routing are external public services; availability is not guaranteed
   and the UI says so explicitly instead of inventing distances or times.
8. **Demo data**: all shelters, inventories and announcements are
   fictional; nothing on the site should be treated as live operational
   information.
