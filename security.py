"""
BIFROST - security.py
=====================

Every authentication and authorization helper lives here, so the routes
in app.py stay short and readable.

What this file provides (in plain language):
  1. Password hashing with Werkzeug (already installed with Flask):
     we never store real passwords, only salted hashes that cannot be
     reversed into the original password.
  2. A secret key loader for Flask session cookies: read from the
     BIFROST_SECRET_KEY environment variable when set; otherwise a
     random key is generated once and saved to .flask_secret next to
     app.py, so logins survive restarts without any hard-coded secret.
  3. CSRF protection: every state-changing form carries a hidden token
     that only the server could have issued; POST requests without a
     matching token are rejected.
  4. A login rate limiter: five failed attempts lock that username out
     for fifteen minutes, slowing down password guessing.
  5. Decorators (login_required / role_required) that enforce access on
     the BACKEND: even someone typing a protected URL directly is
     stopped, regardless of which buttons the page happens to show.

Roles used across BIFROST:
  Public visitor  - no account needed (handled by public routes)
  manager        - updates assigned shelters, submits resource requests
  responder      - verifies/assigns/escalates shortage reports
  admin          - manages shelters, users, assignments, announcements
  auditor        - read-only view of audit logs and records
"""

import hmac
import os
import secrets
import time
from functools import wraps

from flask import abort, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import database

# -------------------------------------------------------------------------
# 1. Password hashing
# -------------------------------------------------------------------------

def hash_password(plain_password):
    """Turn a password into a salted hash safe to store in the database."""
    return generate_password_hash(plain_password)


def verify_password(stored_hash, plain_password):
    """Check a submitted password against the stored hash."""
    return check_password_hash(stored_hash, plain_password)


# -------------------------------------------------------------------------
# 2. Secret key (never hard-coded)
# -------------------------------------------------------------------------

def load_secret_key(project_root):
    """Return the Flask secret key.

    Order of preference:
      1. The BIFROST_SECRET_KEY environment variable (best for real
         deployments - set it outside the code).
      2. A random key generated once and stored in .flask_secret in the
         project folder, so sessions survive restarts during development.
    """
    env_key = os.environ.get("BIFROST_SECRET_KEY")
    if env_key:
        return env_key

    secret_file = os.path.join(project_root, ".flask_secret")
    if os.path.exists(secret_file):
        with open(secret_file, "r", encoding="utf-8") as handle:
            stored = handle.read().strip()
        if stored:
            return stored

    generated = secrets.token_hex(32)
    with open(secret_file, "w", encoding="utf-8") as handle:
        handle.write(generated)
    return generated


# -------------------------------------------------------------------------
# 3. CSRF protection
# -------------------------------------------------------------------------

def get_csrf_token():
    """Return this session's token, creating one on first use.

    The token is a long random string tied to the visitor's session
    cookie. Forms embed it in a hidden field; POST handlers compare it.
    """
    token = session.get("csrf_token")
    if token is None:
        token = secrets.token_hex(32)
        session["csrf_token"] = token
    return token


def csrf_token_valid():
    """True only when the submitted form carried the matching token."""
    submitted = request.form.get("csrf_token", "")
    expected = session.get("csrf_token", "")
    # compare_digest runs in constant time, avoiding timing leaks.
    return bool(expected) and hmac.compare_digest(submitted, expected)


def rotate_csrf_token():
    """Issue a fresh CSRF token for this session.

    Called after login and logout. Clearing the session (which is the
    safe way to drop any pre-login state) also drops the old token, so
    we deliberately mint a new one at the same moment; pages rendered
    afterwards embed the new value.
    """
    session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def ensure_csrf():
    """Reject the request (HTTP 400) unless the CSRF token matches.

    Call at the top of every route that changes data. Flash-based
    messaging is skipped on purpose: a missing token means a forged or
    stale form, and a plain 400 is the honest response.
    """
    if not csrf_token_valid():
        abort(400, description="Missing or invalid CSRF token.")


# -------------------------------------------------------------------------
# 4. Login rate limiting (in-memory, per username)
# -------------------------------------------------------------------------

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 15 * 60  # fifteen minutes

# username -> {"fails": int, "locked_until": epoch-or-None}
_failed_logins = {}


def _rate_record(username):
    return _failed_logins.setdefault(
        username.lower(), {"fails": 0, "locked_until": None})


def login_locked_seconds(username):
    """Seconds remaining in a lockout, or 0 when the username may try."""
    record = _rate_record(username)
    if record["locked_until"] is None:
        return 0
    remaining = record["locked_until"] - time.time()
    if remaining <= 0:
        # The lockout has expired: reset and allow a fresh set of tries.
        record["locked_until"] = None
        record["fails"] = 0
        return 0
    return int(remaining)


def register_failed_login(username):
    """Count a failed attempt and lock out after too many."""
    record = _rate_record(username)
    record["fails"] += 1
    if record["fails"] >= MAX_FAILED_ATTEMPTS:
        record["locked_until"] = time.time() + LOCKOUT_SECONDS


def register_successful_login(username):
    """Clear the failure counter after a correct password."""
    _failed_logins.pop(username.lower(), None)


# -------------------------------------------------------------------------
# 5b. Public-report spam protection (honeypot, min fill time, rate cap)
# -------------------------------------------------------------------------

MIN_FORM_FILL_SECONDS = 2          # bots usually post instantly
PUBLIC_REPORT_WINDOW = 10 * 60     # window in seconds
PUBLIC_REPORT_MAX_PER_WINDOW = 3

_report_timestamps = {}            # session token -> list of epoch times


def stamp_report_form():
    """Record when the report form was served (used as a fill-time floor)."""
    session["report_form_at"] = time.time()


def report_submission_allowed():
    """Return (ok, error_message) for this session's public report POST.

    Checks, in order:
      - a hidden timestamp field proving a human paced form filling
      - an empty hidden "honeypot" field (bots tend to fill every input)
      - at most PUBLIC_REPORT_MAX_PER_WINDOW reports per session window
    """
    issued = session.get("report_form_at") or 0
    if time.time() - issued < MIN_FORM_FILL_SECONDS:
        return False, "pub.msg.slow_down"
    if (request.form.get("website") or "").strip():
        return False, "pub.msg.slow_down"

    key = session.get("csrf_token") or "anonymous"
    now = time.time()
    times = [t for t in _report_timestamps.get(key, [])
             if now - t < PUBLIC_REPORT_WINDOW]
    if len(times) >= PUBLIC_REPORT_MAX_PER_WINDOW:
        return False, "pub.msg.slow_down"
    times.append(now)
    _report_timestamps[key] = times
    return True, None


# -------------------------------------------------------------------------
# 6. Current user + backend authorization decorators
# -------------------------------------------------------------------------

def load_current_user():
    """Put the logged-in staff user (or None) into flask.g for this request.

    Runs before every request (wired up in app.py). A deactivated
    account is treated as logged out immediately - access revocation is
    instant even for sessions created earlier.
    """
    user = None
    user_id = session.get("user_id")
    if user_id is not None:
        record = database.get_user(user_id)
        if record is not None and record["active"]:
            user = record
    g.current_user = user


def login_required(view):
    """Redirect anonymous visitors to the login page."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if getattr(g, "current_user", None) is None:
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


def role_required(*roles):
    """Allow the view only for the listed roles; others get HTTP 403.

    This is the heart of backend authorization: the check runs on the
    server no matter how the URL was reached, so hiding buttons could
    never bypass it.
    """
    def decorate(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if user is None:
                return redirect(url_for("login", next=request.path))
            if user["role"] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorate
