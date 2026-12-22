"""
BIFROST - Intelligent Disaster Evacuation and Shelter Management Platform
=========================================================================

Main entry point. Areas (authorization enforced in the BACKEND):

  PUBLIC SITE   /  /shelters  /map  /shelter/<id>  /report-shortage
                /announcements  /emergency-info  /set-lang
  AUTH          /login  /logout
  ADMIN         /admin  /dashboard  /admin/users  /admin/shelters
                /admin/announcements  /admin/approvals
  ROLE PORTALS  /manager  /responder  /auditor
  SHARED STAFF  /notifications  /analytics  /uploads/<file>

Storage: SQLite via database.py. Security helpers: security.py.
Translations: i18n.py (English/Hindi). All data is fictional demo data.
"""

import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

from flask import (Flask, abort, flash, g, redirect, render_template,
                   request, send_from_directory, session, url_for)

import database
import i18n
import security

app = Flask(__name__)
app.secret_key = security.load_secret_key(
    os.path.dirname(os.path.abspath(__file__)))

RUNNING_IN_PRODUCTION = (
    os.environ.get("BIFROST_ENV", "development").strip().lower()
    == "production"
)

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Local HTTP needs False. Set BIFROST_ENV=production only when the app
    # is behind a correctly configured HTTPS endpoint.
    SESSION_COOKIE_SECURE=RUNNING_IN_PRODUCTION,
    MAX_CONTENT_LENGTH=4 * 1024 * 1024,
    MAX_FORM_MEMORY_SIZE=500_000,
    MAX_FORM_PARTS=100,
)

database.init_db()

FACILITY_FILTERS = ["Water", "Food", "Medical Aid", "Blankets",
                    "Power", "Sanitation", "Pet-friendly"]
STATUS_STALE_HOURS = 24
RESPONSE_TARGET_HOURS = 6          # urgent-report follow-up target (demo)

ALLOWED_PHOTO_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
PHOTO_SIGNATURES = [
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"RIFF", "webp"),
]


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def classify_availability(shelter):
    """Marker state: available | limited | full | unknown | closed."""
    if (shelter.get("status") or "active") != "active":
        return "closed"
    updated = shelter.get("last_updated")
    if not updated:
        return "unknown"
    try:
        age_hours = (
            datetime.now(timezone.utc)
            - datetime.fromisoformat(updated).replace(tzinfo=timezone.utc)
        ).total_seconds() / 3600
    except ValueError:
        return "unknown"
    if age_hours > STATUS_STALE_HOURS:
        return "unknown"
    available = shelter.get("available_spaces") or 0
    capacity = shelter.get("total_capacity") or 1
    if available == 0:
        return "full"
    if available / capacity <= 0.25:
        return "limited"
    return "available"


def classify_resource(row):
    """Resource status: sufficient | low | critical | unavailable | unknown."""
    updated = row.get("updated_at")
    if not updated:
        return "unknown"
    try:
        age_hours = (
            datetime.now(timezone.utc)
            - datetime.fromisoformat(updated).replace(tzinfo=timezone.utc)
        ).total_seconds() / 3600
    except ValueError:
        return "unknown"
    if age_hours > STATUS_STALE_HOURS:
        return "unknown"

    quantity = row.get("quantity") or 0
    minimum = row.get("min_required") or 0
    if quantity == 0:
        return "unavailable"
    if minimum > 0:
        if quantity < max(1, minimum // 2):
            return "critical"
        if quantity < minimum:
            return "low"
    return "sufficient"


def _hours_between(start_iso, end_iso):
    try:
        start = datetime.fromisoformat(start_iso).replace(
            tzinfo=timezone.utc)
        end = datetime.fromisoformat(end_iso).replace(tzinfo=timezone.utc)
        return (end - start).total_seconds() / 3600
    except (TypeError, ValueError):
        return None


def read_and_validate_shelter_form():
    """Read + validate the admin shelter form (shared by add/edit)."""
    name = (request.form.get("name") or "").strip()
    address = (request.form.get("address") or "").strip()
    capacity_text = (request.form.get("total_capacity") or "").strip()
    available_text = (request.form.get("available_spaces") or "").strip()
    facilities = (request.form.get("facilities") or "").strip()
    accessibility = (request.form.get("accessibility") or "").strip()
    contact_public = (request.form.get("contact_public") or "").strip()
    lat_text = (request.form.get("latitude") or "").strip()
    lon_text = (request.form.get("longitude") or "").strip()

    acc_flags = {flag: 1 if request.form.get(f"acc_{flag}") else 0
                 for flag in ("wheelchair", "toilet", "medical",
                              "family", "water", "assistance")}

    errors = []
    if not name:
        errors.append("Shelter name is required.")
    if not address:
        errors.append("Address is required.")

    total_capacity = available_spaces = latitude = longitude = None
    try:
        total_capacity = int(capacity_text)
    except ValueError:
        errors.append("Total capacity must be a whole number.")
    try:
        available_spaces = int(available_text)
    except ValueError:
        errors.append("Available spaces must be a whole number.")

    if lat_text or lon_text:
        try:
            latitude = float(lat_text) if lat_text else None
            longitude = float(lon_text) if lon_text else None
            if latitude is not None and not -90 <= latitude <= 90:
                errors.append("Latitude must be between -90 and 90.")
            if longitude is not None and not -180 <= longitude <= 180:
                errors.append("Longitude must be between -180 and 180.")
        except ValueError:
            errors.append("Coordinates must be numbers (e.g. 52.9550, -1.1550).")

    if total_capacity is not None and available_spaces is not None:
        if total_capacity < 1:
            errors.append("Total capacity must be at least 1.")
        if available_spaces < 0:
            errors.append("Available spaces cannot be negative.")
        if available_spaces > total_capacity:
            errors.append(
                f"Available spaces cannot exceed total capacity "
                f"({available_spaces} > {total_capacity}).")

    data = {
        "name": name, "address": address,
        "total_capacity": total_capacity,
        "available_spaces": available_spaces,
        "latitude": latitude, "longitude": longitude,
        "facilities": facilities, "accessibility": accessibility,
        "contact_public": contact_public, "acc_flags": acc_flags,
    }
    return data, errors


def audit(action, details="", previous=None, new=None,
          reason=None, reference=None):
    user = getattr(g, "current_user", None)
    database.log_action(
        user["username"] if user else None,
        user["role"] if user else None,
        action, details,
        previous_value=previous, new_value=new,
        reason=reason, reference=reference,
    )


def t(key):
    """Translate a key using the visitor's chosen language."""
    return i18n.translate(key, session.get("lang", "en"))


def notify_role(role, category, priority, message,
                shelter_id=None, report_id=None):
    database.add_notification(role=role, shelter_id=shelter_id,
                              report_id=report_id, category=category,
                              priority=priority, message=message)


# ---------------------------------------------------------------------------
# Request plumbing
# ---------------------------------------------------------------------------

@app.before_request
def prepare_request():
    security.load_current_user()


@app.after_request
def add_security_headers(response):
    """Apply baseline browser security headers to every response."""
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = (
        "camera=(), microphone=(), geolocation=(self)"
    )

    # HSTS is only sent when the operator explicitly selects production.
    # That setting must only be used behind HTTPS.
    if RUNNING_IN_PRODUCTION:
        response.headers["Strict-Transport-Security"] = "max-age=31536000"

    # Do not let browsers keep authenticated pages in their shared cache.
    if getattr(g, "current_user", None) is not None and request.endpoint != "static":
        response.headers["Cache-Control"] = "no-store"

    return response


@app.context_processor
def inject_helpers():
    user = getattr(g, "current_user", None)
    unread = 0
    if user:
        unread = database.unread_notification_count(
            user["role"], user["id"])
    return {
        "current_user": user,
        "csrf_token": security.get_csrf_token,
        "facility_filters": FACILITY_FILTERS,
        "resource_categories": database.RESOURCE_CATEGORIES,
        "category_labels": database.CATEGORY_BY_KEY,
        "t": lambda key: i18n.translate(
            key, session.get("lang", "en")),
        "current_lang": session.get("lang", "en"),
        "languages": i18n.LANGUAGES,
        "unread_notifications": unread,
    }


@app.errorhandler(403)
def forbidden(_error):
    return render_template("403.html"), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(_error):
    # Never leak internals; log to console only (no secrets are logged).
    app.logger.exception("Unhandled server error")
    return render_template("500.html"), 500


# ---------------------------------------------------------------------------
# LANDING PAGE (preserved exactly) + language selection
# ---------------------------------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/get-started")
def get_started():
    return render_template("index.html")


@app.route("/set-lang")
def set_lang():
    chosen = request.args.get("lang", "en")
    if chosen in i18n.LANGUAGES:
        session["lang"] = chosen
    target = request.referrer or "/"
    # Only redirect back to our own pages (never an external host).
    if not target.startswith("/"):
        target = "/"
    return redirect(target)


# ---------------------------------------------------------------------------
# PUBLIC SITE
# ---------------------------------------------------------------------------

@app.route("/shelters")
def public_shelters():
    shelters = database.get_all_shelters(active_only=True)
    query = (request.args.get("q") or "").strip().lower()
    availability = request.args.get("availability") or ""
    facility = request.args.get("facility") or ""
    accessible_only = request.args.get("accessible") == "1"

    results = []
    for shelter in shelters:
        if query and query not in (
                shelter["name"] + " " + shelter["address"]).lower():
            continue
        if availability and classify_availability(shelter) != availability:
            continue
        if facility and facility.lower() not in (
                shelter.get("facilities") or "").lower():
            continue
        if accessible_only and not (
                shelter.get("acc_wheelchair") or shelter.get("acc_toilet")):
            continue
        shelter = dict(shelter)
        shelter["availability"] = classify_availability(shelter)
        results.append(shelter)

    return render_template(
        "public_shelters.html", shelters=results, query=query,
        availability=availability, selected_facility=facility,
        accessible_only=accessible_only)


@app.route("/map")
def public_map():
    shelters = database.get_all_shelters(active_only=True)
    markers = []
    for shelter in shelters:
        if shelter.get("latitude") is None or shelter.get("longitude") is None:
            continue
        markers.append({
            "id": shelter["id"], "name": shelter["name"],
            "address": shelter["address"],
            "latitude": shelter["latitude"],
            "longitude": shelter["longitude"],
            "capacity": shelter["total_capacity"],
            "available": shelter["available_spaces"],
            "facilities": shelter.get("facilities") or "",
            "accessibility": shelter.get("accessibility") or "",
            "contact": shelter.get("contact_public") or "",
            "last_updated": shelter.get("last_updated") or "",
            "state": classify_availability(shelter),
        })
    return render_template("public_map.html", markers=markers)


@app.route("/shelter/<int:shelter_id>")
def public_shelter_details(shelter_id):
    shelter = database.get_shelter(shelter_id)
    # Public pages exist only for ACTIVE shelters: deactivated and
    # temporarily closed shelters are hidden even at their detail URLs.
    if shelter is None or (shelter.get("status") or "active") != "active":
        abort(404)
    shelter = dict(shelter)
    shelter["availability"] = classify_availability(shelter)
    shelter["occupancy"] = (shelter["total_capacity"]
                            - shelter["available_spaces"])
    shelter["stale"] = shelter["availability"] == "unknown"
    # PUBLIC view: category status labels only - never detailed stock
    # figures, updater identities or notes (those stay in staff portals).
    resources = []
    for row in database.list_inventory(shelter_id):
        meta = database.CATEGORY_BY_KEY.get(row["category"], {})
        if meta.get("restricted"):
            continue   # restricted medical details are staff-only
        resources.append({
            "label": row["item"], "status": classify_resource(row)})
    return render_template(
        "public_shelter_details.html", shelter=shelter,
        resources=resources, inventory=resources)


@app.route("/report-shortage", methods=["GET", "POST"])
def public_report_shortage():
    shelters = database.get_all_shelters(active_only=True)

    if request.method == "POST":
        security.ensure_csrf()
        allowed, spam_key = security.report_submission_allowed()
        if not allowed:
            flash(t(spam_key), "error")
            return render_template(
                "public_report_shortage.html", shelters=shelters)

        shelter_id_text = request.form.get("shelter_id", "")
        category = request.form.get("category") or ""
        reporter_name = (request.form.get("reporter_name") or "").strip()
        reporter_contact = (request.form.get("reporter_contact") or "").strip()
        description = (request.form.get("description") or "").strip()
        severity = request.form.get("urgency") or ""

        errors = []
        try:
            shelter_id = int(shelter_id_text)
        except ValueError:
            shelter_id = None
            errors.append(t("pub.msg.pick_shelter"))
        if shelter_id is not None and database.get_shelter(shelter_id) is None:
            errors.append(t("pub.msg.pick_shelter"))
        if category not in database.CATEGORY_BY_KEY:
            errors.append(t("pub.msg.category"))
        if len(description) < 10:
            errors.append(t("pub.msg.short_desc"))
        if severity not in ("low", "medium", "critical"):
            errors.append(t("pub.msg.urgency"))

        photo_filename = None
        photo = request.files.get("photo")
        if photo and photo.filename:
            suffix = Path(photo.filename).suffix.lower()
            if suffix not in ALLOWED_PHOTO_SUFFIXES:
                errors.append(t("pub.msg.bad_photo"))
            else:
                head = photo.stream.read(16)
                photo.stream.seek(0)
                if not any(head.startswith(sig)
                           for sig, _ in PHOTO_SIGNATURES):
                    errors.append(t("pub.msg.bad_photo"))
                else:
                    photo.stream.seek(0, 2)
                    size = photo.stream.tell()
                    photo.stream.seek(0)
                    if size > 2 * 1024 * 1024:
                        errors.append(t("pub.msg.bad_photo"))
                    else:
                        photo_filename = (secrets.token_hex(16) + suffix)
                        photo.save(os.path.join(
                            database.UPLOAD_DIR, photo_filename))

        if errors:
            for message in errors:
                flash(message, "error")
        else:
            database.add_report(shelter_id, reporter_name or None,
                                reporter_contact or None, description,
                                severity, category, photo_filename)
            audit("report submitted",
                  f"shelter #{shelter_id} category={category} "
                  f"urgency={severity}",
                  reason="public submission")
            if severity == "critical":
                notify_role("responder", "report_critical", "urgent",
                            f"Critical shortage reported for shelter "
                            f"#{shelter_id} ({category}).",
                            shelter_id=shelter_id)
                notify_role("admin", "report_critical", "urgent",
                            f"Critical shortage reported for shelter "
                            f"#{shelter_id} ({category}).",
                            shelter_id=shelter_id)
            flash(t("pub.msg.report_ok"), "success")
            return redirect(url_for("public_shelters"))

    security.stamp_report_form()
    return render_template("public_report_shortage.html", shelters=shelters)


@app.route("/announcements")
def public_announcements():
    language = session.get("lang", "en")
    announcements = []
    for row in database.list_announcements(active_only=True):
        announcements.append({
            "title": row["title_hi"] if language == "hi"
                     and row.get("title_hi") else row["title"],
            "body": row["body_hi"] if language == "hi"
                    and row.get("body_hi") else row["body"],
            "created_at": row["created_at"],
        })
    return render_template("public_announcements.html",
                           announcements=announcements)


@app.route("/emergency-info")
def public_emergency_info():
    # Static, fictional, human-reviewed-looking guidance for the demo.
    return render_template("emergency_info.html")


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    """Serve report evidence photos to responders/admins/auditors only."""
    user = getattr(g, "current_user", None)
    if user is None or user["role"] not in ("responder", "admin", "auditor"):
        abort(403)
    if not re.fullmatch(r"[0-9a-f]+\.(png|jpg|jpeg|webp)", filename):
        abort(404)
    return send_from_directory(str(database.UPLOAD_DIR), filename)


# ---------------------------------------------------------------------------
# AUTHENTICATION
# ---------------------------------------------------------------------------

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        security.ensure_csrf()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""

        locked = security.login_locked_seconds(username)
        if locked > 0:
            flash(f"Too many failed attempts. Try again in {locked} seconds.",
                  "error")
            return render_template("login.html"), 429

        user = database.get_user_by_username(username)
        if user is None or not user["active"] or not security.verify_password(
                user["password_hash"], password):
            security.register_failed_login(username)
            flash("Invalid username or password.", "error")
            return render_template("login.html"), 401

        security.register_successful_login(username)
        session.clear()
        session["user_id"] = user["id"]
        security.rotate_csrf_token()
        flash(f"Welcome back, {user['username']}.", "success")

        target = request.form.get("next") or ""
        if target.startswith("/") and not target.startswith("//"):
            return redirect(target)
        return redirect(url_for("portal_home"))

    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    security.ensure_csrf()
    language = session.get("lang", "en")
    session.clear()
    session["lang"] = language          # keep the chosen language
    security.rotate_csrf_token()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))


@app.route("/portal")
def portal_home():
    user = getattr(g, "current_user", None)
    if user is None:
        return redirect(url_for("login"))
    landing = {
        "admin": "admin_home", "manager": "manager_home",
        "responder": "responder_home", "auditor": "auditor_home",
    }
    return redirect(url_for(landing[user["role"]]))


# ---------------------------------------------------------------------------
# ADMIN: shelter register dashboard (earlier module, guarded, reason-aware)
# ---------------------------------------------------------------------------

@app.route("/dashboard")
@security.role_required("admin")
def dashboard():
    shelters = database.get_all_shelters(active_only=False)
    return render_template(
        "dashboard.html", shelters=shelters,
        total_shelters=len(shelters),
        active_shelters=sum(1 for s in shelters
                            if s.get("status") == "active"),
        total_capacity=sum(s["total_capacity"] for s in shelters),
        total_available=sum(s["available_spaces"] for s in shelters),
        full_shelters=sum(1 for s in shelters
                          if s["available_spaces"] == 0),
    )


@app.route("/dashboard/add", methods=["POST"])
@security.role_required("admin")
def add_shelter_route():
    security.ensure_csrf()
    data, errors = read_and_validate_shelter_form()
    if errors:
        for message in errors:
            flash(message, "error")
        return redirect(url_for("dashboard"))
    database.add_shelter(
        data["name"], data["address"], data["total_capacity"],
        data["available_spaces"], data["latitude"], data["longitude"],
        data["facilities"], data["accessibility"],
        data["contact_public"], data["acc_flags"])
    audit("shelter added", data["name"], reason=request.form.get("reason"))
    flash("Shelter added successfully.", "success")
    return redirect(url_for("dashboard"))


@app.route("/shelters/<int:shelter_id>/edit", methods=["GET", "POST"])
@security.role_required("admin")
def edit_shelter_route(shelter_id):
    shelter = database.get_shelter(shelter_id)
    if shelter is None:
        abort(404)

    if request.method == "POST":
        security.ensure_csrf()
        data, errors = read_and_validate_shelter_form()
        if errors:
            for message in errors:
                flash(message, "error")
            form_data = dict(shelter)
            form_data.update({key: value if value not in (None, "")
                              else shelter.get(key)
                              for key, value in data.items()
                              if key != "acc_flags"})
            # Re-apply the freshly submitted accessibility checkboxes so
            # the redisplayed edit form keeps the visitor's selections.
            form_data.update({
                "acc_wheelchair": data["acc_flags"].get("wheelchair", 0),
                "acc_toilet": data["acc_flags"].get("toilet", 0),
                "acc_medical": data["acc_flags"].get("medical", 0),
                "acc_family": data["acc_flags"].get("family", 0),
                "acc_water": data["acc_flags"].get("water", 0),
                "acc_assistance": data["acc_flags"].get("assistance", 0),
            })
            return render_template("edit_shelter.html", shelter=form_data)

        database.update_shelter(
            shelter_id, data["name"], data["address"],
            data["total_capacity"], data["available_spaces"],
            data["latitude"], data["longitude"], data["facilities"],
            data["accessibility"], data["contact_public"],
            data["acc_flags"])
        audit("shelter updated", data["name"],
              previous=f"cap={shelter['total_capacity']} "
                       f"avail={shelter['available_spaces']}",
              new=f"cap={data['total_capacity']} "
                  f"avail={data['available_spaces']}",
              reason=request.form.get("reason"))
        flash("Shelter updated successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("edit_shelter.html", shelter=shelter)


@app.route("/shelters/<int:shelter_id>/delete", methods=["GET", "POST"])
@security.role_required("admin")
def delete_shelter_route(shelter_id):
    """Permanent deletion now needs a reason AND a second approval."""
    shelter = database.get_shelter(shelter_id)
    if shelter is None:
        abort(404)

    if request.method == "POST":
        security.ensure_csrf()
        reason = (request.form.get("reason") or "").strip()
        if len(reason) < 5:
            flash("Deletion requires a reason (5+ characters) so the "
                  "request can be reviewed.", "error")
            return render_template("confirm_delete.html", shelter=shelter)
        database.create_approval(
            "shelter_delete", shelter_id,
            f"Delete shelter: {shelter['name']}", reason,
            g.current_user["id"])
        audit("shelter deletion requested", shelter["name"],
              reason=reason, reference=f"approval target #{shelter_id}")
        notify_role("admin", "approval", "high",
                    f"A shelter deletion request needs a second approval: "
                    f"{shelter['name']}.", shelter_id=shelter_id)
        flash("Deletion request recorded; another administrator must "
              "approve it.", "success")
        return redirect(url_for("admin_approvals"))

    return render_template("confirm_delete.html", shelter=shelter)


# ---------------------------------------------------------------------------
# ADMIN: users, shelters, announcements, approvals
# ---------------------------------------------------------------------------

@app.route("/admin")
@security.role_required("admin")
def admin_home():
    return render_template(
        "admin_home.html",
        shelters=database.get_all_shelters(active_only=False),
        users=database.list_users(),
        reports=database.list_reports(),
        resource_requests=database.list_resource_requests(),
        announcements=database.list_announcements(active_only=False),
        pending_approvals=database.list_approvals(status="pending"),
    )


@app.route("/admin/users")
@security.role_required("admin")
def admin_users():
    return render_template(
        "admin_users.html",
        users=database.list_users(),
        shelters=database.get_all_shelters(active_only=False),
        assignments=database.list_assignments())


@app.route("/admin/users/create", methods=["POST"])
@security.role_required("admin")
def admin_create_user():
    security.ensure_csrf()
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    role = request.form.get("role") or ""

    errors = []
    if len(username) < 3:
        errors.append("Username must be at least 3 characters.")
    if len(password) < 8:
        errors.append("Password must be at least 8 characters.")
    if role not in ("manager", "responder", "admin", "auditor"):
        errors.append("Choose a valid role.")
    if database.get_user_by_username(username) is not None:
        errors.append("That username is already taken.")

    if errors:
        for message in errors:
            flash(message, "error")
    else:
        database.create_user(username, security.hash_password(password),
                            role)
        audit("user created", f"{username} ({role})",
              reason=request.form.get("reason"))
        flash(f"Account '{username}' created with role '{role}'.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
@security.role_required("admin")
def admin_toggle_user(user_id):
    security.ensure_csrf()
    target = database.get_user(user_id)
    if target is None:
        abort(404)
    me = getattr(g, "current_user", None)
    if me is not None and target["id"] == me["id"]:
        flash("You cannot deactivate your own account.", "error")
        return redirect(url_for("admin_users"))

    new_state = 0 if target["active"] else 1
    database.set_user_active(user_id, new_state)
    audit("user activated" if new_state else "user deactivated",
          target["username"], previous=1 - new_state, new=new_state,
          reason=(request.form.get("reason") or "")[:300])
    flash(f"Account '{target['username']}' "
          f"{'activated' if new_state else 'deactivated'}.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/assign", methods=["POST"])
@security.role_required("admin")
def admin_assign_manager():
    security.ensure_csrf()
    try:
        user_id = int(request.form.get("user_id", ""))
        shelter_id = int(request.form.get("shelter_id", ""))
    except ValueError:
        flash("Please pick both a manager and a shelter.", "error")
        return redirect(url_for("admin_users"))

    user = database.get_user(user_id)
    shelter = database.get_shelter(shelter_id)
    if user is None or shelter is None:
        abort(404)
    if user["role"] != "manager":
        flash("Only shelter managers can be assigned to shelters.", "error")
        return redirect(url_for("admin_users"))

    database.assign_manager(user_id, shelter_id)
    audit("manager assigned", f"{user['username']} -> {shelter['name']}")
    flash(f"{user['username']} now manages {shelter['name']}.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/unassign", methods=["POST"])
@security.role_required("admin")
def admin_unassign_manager():
    security.ensure_csrf()
    try:
        user_id = int(request.form.get("user_id", ""))
        shelter_id = int(request.form.get("shelter_id", ""))
    except ValueError:
        abort(400)
    database.unassign_manager(user_id, shelter_id)
    audit("manager unassigned", f"user #{user_id} from shelter #{shelter_id}")
    flash("Assignment removed.", "success")
    return redirect(url_for("admin_users"))


@app.route("/admin/shelters")
@security.role_required("admin")
def admin_shelters():
    return render_template(
        "admin_shelters.html",
        shelters=database.get_all_shelters(active_only=False),
        users=database.list_users(),
        assignments=database.list_assignments(),
        pending=database.list_approvals(status="pending"))


@app.route("/admin/shelters/create", methods=["POST"])
@security.role_required("admin")
def admin_create_shelter():
    security.ensure_csrf()
    data, errors = read_and_validate_shelter_form()
    if errors:
        for message in errors:
            flash(message, "error")
    else:
        database.add_shelter(
            data["name"], data["address"], data["total_capacity"],
            data["available_spaces"], data["latitude"], data["longitude"],
            data["facilities"], data["accessibility"],
            data["contact_public"], data["acc_flags"])
        audit("shelter added", data["name"],
              reason=request.form.get("reason"))
        notify_role("admin", "shelter", "normal",
                    f"Shelter added: {data['name']}.")
        flash("Shelter added successfully.", "success")
    return redirect(url_for("admin_shelters"))


@app.route("/admin/shelters/<int:shelter_id>/deactivate",
           methods=["POST"])
@security.role_required("admin")
def admin_request_deactivation(shelter_id):
    """High-impact closure: reason + second-admin approval (Part 7)."""
    security.ensure_csrf()
    shelter = database.get_shelter(shelter_id)
    if shelter is None:
        abort(404)
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 5:
        flash("Deactivation requires a reason so another administrator "
              "can review it.", "error")
        return redirect(url_for("admin_shelters"))

    database.create_approval(
        "shelter_deactivate", shelter_id,
        f"Deactivate shelter: {shelter['name']}", reason,
        g.current_user["id"])
    audit("shelter deactivation requested", shelter["name"],
          reason=reason, reference=f"approval target #{shelter_id}")
    notify_role("admin", "approval", "high",
                f"A shelter deactivation request needs a second approval: "
                f"{shelter['name']}.", shelter_id=shelter_id)
    flash("Deactivation request recorded; another administrator must "
          "approve it.", "success")
    return redirect(url_for("admin_approvals"))


@app.route("/admin/shelters/<int:shelter_id>/status", methods=["POST"])
@security.role_required("admin")
def admin_set_shelter_status(shelter_id):
    """Lower-impact reversible status change: reason only, no approval."""
    security.ensure_csrf()
    shelter = database.get_shelter(shelter_id)
    if shelter is None:
        abort(404)
    new_status = request.form.get("status", "")
    if new_status not in ("active", "temporarily_closed"):
        abort(400)
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 5:
        flash("Please give a short reason (5+ characters).", "error")
        return redirect(url_for("admin_shelters"))

    database.set_shelter_status(shelter_id, new_status)
    audit("shelter status set", shelter["name"],
          previous=shelter.get("status"), new=new_status, reason=reason)
    notify_role("admin", "shelter_status", "high",
                f"Shelter status changed to {new_status}: "
                f"{shelter['name']}.", shelter_id=shelter_id)
    notify_role("responder", "shelter_status", "high",
                f"Shelter status changed to {new_status}: "
                f"{shelter['name']}.", shelter_id=shelter_id)
    flash(f"{shelter['name']} is now {new_status}.", "success")
    return redirect(url_for("admin_shelters"))


@app.route("/admin/approvals")
@security.role_required("admin")
def admin_approvals():
    return render_template(
        "admin_approvals.html",
        approvals=database.list_approvals(),
    )


@app.route("/admin/approvals/<int:approval_id>/decide", methods=["POST"])
@security.role_required("admin")
def admin_decide_approval(approval_id):
    """Second-person approval: the approver must differ from the requester."""
    security.ensure_csrf()
    approval = database.get_approval(approval_id)
    if approval is None or approval["status"] != "pending":
        abort(404)
    decision = request.form.get("decision", "")
    if decision not in ("approved", "rejected"):
        abort(400)
    me = g.current_user
    if approval["requested_by"] == me["id"]:
        flash("Approvals need a second person: you cannot approve your own "
              "request.", "error")
        return redirect(url_for("admin_approvals"))

    database.decide_approval(approval_id, decision, me["id"])

    if decision == "approved":
        target = database.get_shelter(approval["target_id"])
        if approval["action_type"] == "shelter_deactivate" and target:
            database.set_shelter_status(approval["target_id"], "inactive")
            audit("shelter deactivated (approved)", target["name"],
                  previous=target.get("status"), new="inactive",
                  reason=approval["reason"], reference=f"approval #{approval_id}")
            notify_role("admin", "shelter_status", "high",
                        f"Shelter deactivated: {target['name']}.",
                        shelter_id=target["id"])
            notify_role("responder", "shelter_status", "high",
                        f"Shelter deactivated: {target['name']}.",
                        shelter_id=target["id"])
        elif approval["action_type"] == "shelter_delete" and target:
            database.delete_shelter(approval["target_id"])
            audit("shelter deleted (approved)", target["name"],
                  previous="registered", new="deleted",
                  reason=approval["reason"], reference=f"approval #{approval_id}")
    else:
        audit("approval rejected", approval["summary"],
              reason=approval["reason"], reference=f"approval #{approval_id}")

    flash("Approval recorded.", "success")
    return redirect(url_for("admin_approvals"))


@app.route("/admin/announcements")
@security.role_required("admin")
def admin_announcements():
    return render_template(
        "admin_announcements.html",
        announcements=database.list_announcements(active_only=False))


@app.route("/admin/announcements/create", methods=["POST"])
@security.role_required("admin")
def admin_create_announcement():
    security.ensure_csrf()
    title = (request.form.get("title") or "").strip()
    body = (request.form.get("body") or "").strip()
    title_hi = (request.form.get("title_hi") or "").strip()
    body_hi = (request.form.get("body_hi") or "").strip()
    if len(title) < 3 or len(body) < 10:
        flash("Announcement needs a title and a body of at least "
              "10 characters.", "error")
    else:
        database.add_announcement(
            title, body, g.current_user["id"],
            title_hi or None, body_hi or None)
        audit("announcement published", title)
        flash("Announcement published.", "success")
    return redirect(url_for("admin_announcements"))


@app.route("/admin/announcements/<int:announcement_id>/toggle",
           methods=["POST"])
@security.role_required("admin")
def admin_toggle_announcement(announcement_id):
    security.ensure_csrf()
    active = int(request.form.get("active", "0"))
    database.toggle_announcement(announcement_id, active)
    audit("announcement activated" if active
          else "announcement deactivated", f"#{announcement_id}")
    flash("Announcement updated.", "success")
    return redirect(url_for("admin_announcements"))


# ---------------------------------------------------------------------------
# MANAGER PORTAL (occupancy + category inventory + requests)
# ---------------------------------------------------------------------------

@app.route("/manager")
@security.role_required("manager")
def manager_home():
    assigned = database.assigned_shelter_ids(g.current_user["id"])
    shelters = []
    for sid in assigned:
        shelter = database.get_shelter(sid)
        if shelter is None:
            continue
        shelter = dict(shelter)
        rows = []
        for row in database.list_inventory(sid):
            row = dict(row)
            row["status"] = classify_resource(row)
            row["meta"] = database.CATEGORY_BY_KEY.get(row["category"], {})
            rows.append(row)
        shelter["inventory"] = rows
        shelter["history"] = database.list_inventory_history(
            sid, limit=10)
        shelters.append(shelter)
    requests_list = [r for r in database.list_resource_requests()
                     if r["user_id"] == g.current_user["id"]]
    reports = [r for r in database.list_reports()
               if r["shelter_id"] in assigned]
    return render_template("manager_home.html", shelters=shelters,
                           resource_requests=requests_list,
                           reports=reports)


@app.route("/manager/shelters/<int:shelter_id>/occupancy",
           methods=["POST"])
@security.role_required("manager")
def manager_update_occupancy(shelter_id):
    security.ensure_csrf()
    shelter = database.get_shelter(shelter_id)
    if shelter is None:
        abort(404)
    if shelter_id not in database.assigned_shelter_ids(g.current_user["id"]):
        abort(403)

    try:
        available = int(request.form.get("available_spaces", ""))
    except ValueError:
        available = None

    errors = []
    if available is None:
        errors.append("Available spaces must be a whole number.")
    elif available < 0 or available > shelter["total_capacity"]:
        errors.append(
            f"Available spaces must stay between 0 and "
            f"{shelter['total_capacity']} for this shelter.")

    if errors:
        for message in errors:
            flash(message, "error")
    else:
        database.update_shelter_availability(shelter_id, available)
        audit("occupancy updated",
              f"{shelter['name']} available={available}",
              previous=shelter["available_spaces"], new=available,
              reason=(request.form.get("reason") or "")[:300])
        notify_role("admin", "occupancy", "normal",
                    f"Occupancy updated for {shelter['name']}: "
                    f"{available} spaces free.", shelter_id=shelter_id)
        flash("Occupancy updated.", "success")
    return redirect(url_for("manager_home"))


@app.route("/manager/shelters/<int:shelter_id>/inventory",
           methods=["POST"])
@security.role_required("manager")
def manager_update_inventory(shelter_id):
    security.ensure_csrf()
    shelter = database.get_shelter(shelter_id)
    if shelter is None:
        abort(404)
    if shelter_id not in database.assigned_shelter_ids(g.current_user["id"]):
        abort(403)

    category_key = request.form.get("category") or ""
    meta = database.CATEGORY_BY_KEY.get(category_key)
    if meta is None:
        flash("Please choose a resource category.", "error")
        return redirect(url_for("manager_home"))
    if meta.get("restricted"):
        flash("Restricted medical stock may only be updated by the "
              "administrator portal for this demonstration.", "error")
        return redirect(url_for("manager_home"))

    unit = (request.form.get("unit") or meta["unit"]).strip() or meta["unit"]
    notes = (request.form.get("notes") or "").strip()[:400]
    try:
        quantity = int(request.form.get("quantity", ""))
        min_required = int(request.form.get("min_required",
                                            str(meta["min_required"])))
    except ValueError:
        flash("Quantity and minimum must be whole numbers.", "error")
        return redirect(url_for("manager_home"))
    if quantity < 0 or min_required < 0:
        flash("Quantity and minimum cannot be negative.", "error")
        return redirect(url_for("manager_home"))

    old_quantity = database.set_inventory(
        shelter_id, category_key, quantity, unit, min_required,
        notes, g.current_user["username"])

    status = classify_resource({
        "quantity": quantity, "min_required": min_required,
        "updated_at": database.utc_now_iso()})
    audit("inventory updated",
          f"{shelter['name']}: {meta['label']} x{quantity}{'' if unit == 'units' else ' ' + unit}",
          previous=old_quantity, new=quantity,
          reason=(request.form.get("reason") or "")[:300],
          reference=f"shelter #{shelter_id} category {category_key}")

    if status in ("low", "critical", "unavailable"):
        notify_role("admin", "inventory_threshold", "urgent" if status != "low" else "high",
                    f"{meta['label']} at {shelter['name']} is {status} "
                    f"({quantity} {unit}).", shelter_id=shelter_id)
        notify_role("responder", "inventory_threshold",
                    "urgent" if status != "low" else "high",
                    f"{meta['label']} at {shelter['name']} is {status} "
                    f"({quantity} {unit}).", shelter_id=shelter_id)
    else:
        notify_role("admin", "inventory_change", "normal",
                    f"{meta['label']} at {shelter['name']} updated to "
                    f"{quantity} {unit}.", shelter_id=shelter_id)

    flash("Inventory updated.", "success")
    return redirect(url_for("manager_home"))


@app.route("/manager/requests", methods=["POST"])
@security.role_required("manager")
def manager_submit_request():
    security.ensure_csrf()
    shelter_id_text = request.form.get("shelter_id", "")
    item = (request.form.get("item") or "").strip()
    try:
        shelter_id = int(shelter_id_text)
        quantity = int(request.form.get("quantity", ""))
    except ValueError:
        shelter_id, quantity = None, None

    errors = []
    shelter = database.get_shelter(shelter_id) if shelter_id else None
    if shelter is None:
        errors.append("Please choose one of your assigned shelters.")
    elif shelter_id not in database.assigned_shelter_ids(
            g.current_user["id"]):
        errors.append("You may only submit requests for assigned shelters.")
    if len(item) < 2:
        errors.append("Item name must be at least 2 characters.")
    if quantity is None or quantity < 1:
        errors.append("Quantity must be a whole number of 1 or more.")

    if errors:
        for message in errors:
            flash(message, "error")
    else:
        database.add_resource_request(
            shelter_id, g.current_user["id"], item, quantity)
        audit("resource request submitted",
              f"{shelter['name']}: {item} x{quantity}")
        notify_role("responder", "resource_request", "normal",
                    f"Resource request from {g.current_user['username']}: "
                    f"{item} x{quantity} for {shelter['name']}.",
                    shelter_id=shelter_id)
        flash("Resource request submitted.", "success")
    return redirect(url_for("manager_home"))


# ---------------------------------------------------------------------------
# RESPONDER PORTAL (report workflow, Part 5)
# ---------------------------------------------------------------------------

@app.route("/responder")
@security.role_required("responder", "admin")
def responder_home():
    reports = database.list_reports()
    requests_list = database.list_resource_requests()
    responders = [u for u in database.list_users()
                  if u["role"] in ("responder", "admin") and u["active"]]
    managers = [u for u in database.list_users()
                if u["role"] == "manager" and u["active"]]

    overdue = []
    for report in reports:
        if report["severity"] != "critical" or report["status"] in (
                "resolved", "rejected"):
            continue
        hours = _hours_between(report["created_at"], database.utc_now_iso())
        if hours is not None and hours > RESPONSE_TARGET_HOURS:
            overdue.append(report)
            if not database.notification_exists(
                    "report_overdue", report_id=report["id"]):
                database.add_notification(
                    role="responder", report_id=report["id"],
                    category="report_overdue", priority="urgent",
                    message=(f"Critical report #{report['id']} has passed "
                             f"the {RESPONSE_TARGET_HOURS}-hour response "
                             f"target."))

    return render_template("responder_home.html", reports=reports,
                           resource_requests=requests_list,
                           responders=responders, managers=managers,
                           overdue_reports=overdue,
                           response_target_hours=RESPONSE_TARGET_HOURS)


@app.route("/responder/reports/<int:report_id>/action", methods=["POST"])
@security.role_required("responder", "admin")
def responder_report_action(report_id):
    security.ensure_csrf()
    report = database.get_report(report_id)
    if report is None:
        abort(404)

    action = request.form.get("action", "")
    me = g.current_user

    if action == "review":
        database.update_report(report_id, status="under_review")
        audit("report under review", f"report #{report_id}",
              reference=f"report #{report_id}")
    elif action == "verify":
        database.update_report(report_id, status="verified",
                               verified_by=me["id"])
        audit("report verified", f"report #{report_id}",
              reference=f"report #{report_id}",
              reason=request.form.get("reason"))
        notify_role("admin", "report_verified", "high",
                    f"Report #{report_id} verified by {me['username']}.",
                    report_id=report_id)
        notify_role("manager", "report_verified", "high",
                    f"Report #{report_id} verified for "
                    f"{report['shelter_name']}.", report_id=report_id)
    elif action == "reject":
        database.update_report(report_id, status="rejected",
                               outcome=(request.form.get("outcome") or ""))
        audit("report rejected", f"report #{report_id}",
              reference=f"report #{report_id}",
              reason=(request.form.get("outcome") or "")[:300])
    elif action == "assign":
        try:
            assigned_to = int(request.form.get("assigned_to", ""))
        except ValueError:
            assigned_to = None
        target = database.get_user(assigned_to) if assigned_to else None
        if target is None or target["role"] not in (
                "manager", "responder", "admin") or not target["active"]:
            flash("Assign to an active manager, responder or "
                  "administrator.", "error")
            return redirect(url_for("responder_home"))
        database.update_report(report_id, status="assigned",
                               assigned_to=target["id"])
        audit("report assigned",
              f"report #{report_id} -> {target['username']}",
              reference=f"report #{report_id}")
        database.add_notification(
            user_id=target["id"], report_id=report_id,
            category="report_assigned", priority="high",
            message=f"Report #{report_id} for {report['shelter_name']} "
                    f"was assigned to you.")
    elif action == "start":
        database.update_report(report_id, status="in_progress")
        audit("response started", f"report #{report_id}",
              reference=f"report #{report_id}")
    elif action == "resolve":
        outcome = (request.form.get("outcome") or "").strip()
        if len(outcome) < 5:
            flash("Please record an outcome of at least 5 characters.",
                  "error")
            return redirect(url_for("responder_home"))
        database.update_report(report_id, status="resolved",
                                outcome=outcome)
        audit("report resolved", f"report #{report_id}",
              reference=f"report #{report_id}", reason=outcome[:300])
        notify_role("admin", "report_resolved", "normal",
                    f"Report #{report_id} resolved.", report_id=report_id)
    elif action == "escalate":
        database.update_report(report_id, escalated=1)
        audit("report escalated",
              f"report #{report_id} ({report['severity']})",
              reference=f"report #{report_id}",
              reason="verified critical shortage")
        notify_role("admin", "report_escalated", "urgent",
                    f"Report #{report_id} escalated for follow-up through "
                    f"approved channels.", report_id=report_id)
        flash("Escalation recorded in the audit log.", "success")
        return redirect(url_for("responder_home"))
    else:
        abort(400)

    flash("Report updated.", "success")
    return redirect(url_for("responder_home"))


@app.route("/responder/requests/<int:request_id>/status", methods=["POST"])
@security.role_required("responder", "admin")
def responder_request_status(request_id):
    security.ensure_csrf()
    status = request.form.get("status", "")
    if status not in ("approved", "fulfilled"):
        abort(400)
    database.set_resource_request_status(request_id, status)
    audit("resource request " + status, f"request #{request_id}",
          reference=f"request #{request_id}")
    flash("Resource request updated.", "success")
    return redirect(url_for("responder_home"))


# ---------------------------------------------------------------------------
# AUDITOR PORTAL (read-only + filters, Part 7)
# ---------------------------------------------------------------------------

@app.route("/auditor")
@security.role_required("auditor", "admin")
def auditor_home():
    return render_template(
        "auditor_home.html",
        audit_entries=database.list_audit(
            limit=300,
            username=request.args.get("user") or None,
            shelter=request.args.get("shelter") or None,
            action=request.args.get("action") or None,
            date_from=request.args.get("from") or None,
            date_to=request.args.get("to") or None),
        reports=database.list_reports(),
        resource_requests=database.list_resource_requests(),
        approvals=database.list_approvals(),
        history=database.list_inventory_history(limit=50),
        filters={
            "user": request.args.get("user", ""),
            "shelter": request.args.get("shelter", ""),
            "action": request.args.get("action", ""),
            "from": request.args.get("from", ""),
            "to": request.args.get("to", ""),
        },
    )


# ---------------------------------------------------------------------------
# SHARED STAFF: notifications centre + analytics (Parts 6 and 10)
# ---------------------------------------------------------------------------

@app.route("/notifications")
@security.login_required
def notifications_home():
    user = g.current_user
    return render_template(
        "notifications.html",
        notifications=database.list_notifications(user["role"], user["id"]))


@app.route("/notifications/read", methods=["POST"])
@security.login_required
def notifications_mark_read():
    security.ensure_csrf()
    user = g.current_user
    database.mark_all_notifications_read(user["role"], user["id"])
    flash("All notifications marked as read.", "success")
    return redirect(url_for("notifications_home"))


@app.route("/analytics")
@security.role_required("admin", "auditor")
def analytics_home():
    # Filters (all optional): date range, shelter, resource category,
    # report status, region (address substring).
    shelters = database.get_all_shelters(active_only=False,
                                         region=request.args.get("region"))
    shelter_filter = request.args.get("shelter")
    category_filter = request.args.get("category")
    report_status = request.args.get("report_status")
    date_from = request.args.get("from") or ""
    date_to = request.args.get("to") or ""

    def in_range(ts):
        if not ts:
            return False
        stamp = ts[:10]
        if date_from and stamp < date_from:
            return False
        if date_to and stamp > date_to:
            return False
        return True

    if shelter_filter:
        shelters = [s for s in shelters
                    if str(s["id"]) == shelter_filter]

    active = [s for s in shelters if s.get("status") == "active"]
    capacity = sum(s["total_capacity"] for s in shelters)
    occupied = sum(s["total_capacity"] - s["available_spaces"]
                   for s in shelters)
    available = sum(s["available_spaces"] for s in shelters)
    full = sum(1 for s in active if s["available_spaces"] == 0)

    rows = database.all_inventory_rows()
    if shelter_filter:
        rows = [r for r in rows if str(r["shelter_id"]) == shelter_filter]
    if category_filter:
        rows = [r for r in rows if r["category"] == category_filter]
    for row in rows:
        row["status"] = classify_resource(row)
    critical_shortages = [r for r in rows
                          if r["status"] in ("critical", "unavailable")]
    low_rows = [r for r in rows if r["status"] == "low"]

    reports = database.list_reports()
    if shelter_filter:
        reports = [r for r in reports
                   if str(r["shelter_id"]) == shelter_filter]
    if report_status:
        reports = [r for r in reports if r["status"] == report_status]
    if date_from or date_to:
        reports = [r for r in reports if in_range(r["created_at"])]

    pending = sum(1 for r in reports
                  if r["status"] in ("submitted", "under_review"))
    verified = sum(1 for r in reports if r["status"] == "verified")
    resolved_durations = []
    for report in database.list_reports(status="resolved"):
        hours = _hours_between(report["created_at"], report.get("resolved_at"))
        if hours is not None:
            resolved_durations.append(hours)
    avg_resolution = (sum(resolved_durations) / len(resolved_durations)
                       if resolved_durations else None)

    history = database.list_inventory_history(limit=400)
    if shelter_filter:
        history = [h for h in history
                   if str(h["shelter_id"]) == shelter_filter]
    if category_filter:
        history = [h for h in history if h["category"] == category_filter]
    if date_from or date_to:
        history = [h for h in history if in_range(h["created_at"])]
    trends = {}
    for entry in history:
        old = entry["old_quantity"]
        new = entry["new_quantity"]
        delta = (new - old) if old is not None else new
        trends[entry["category"]] = trends.get(entry["category"], 0) + delta

    return render_template(
        "analytics.html",
        shelters_for_filter=database.get_all_shelters(active_only=False),
        active_shelters=len(active), total_capacity=capacity,
        occupied=occupied, available=available, full_shelters=full,
        total_rows=len(rows), low_count=len(low_rows),
        critical_count=len(critical_shortages),
        pending_reports=pending, verified_reports=verified,
        resolved_reports=len(resolved_durations),
        avg_resolution_hours=avg_resolution,
        low_rows=low_rows, critical_rows=critical_shortages,
        trends=trends,
        filters={
            "shelter": shelter_filter or "", "category": category_filter or "",
            "report_status": report_status or "", "region":
                request.args.get("region", ""),
            "from": date_from, "to": date_to,
        },
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
