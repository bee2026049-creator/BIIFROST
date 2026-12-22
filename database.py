"""
BIFROST - database.py
=====================

The ONLY file that talks to SQLite. Keeping every query here keeps the
project readable and safe to change.

Migration approach (documented per project rules):
  - init_db() creates any missing tables and ALTERs existing tables to
    add new columns. Nothing is dropped, so shelter and account records
    created in earlier phases always survive an upgrade.
  - Seeding happens only for tables (or rows) that are EMPTY, so
    operator-entered data is never overwritten.

Tables (see init_db for full column lists):
  shelters, users, assignments            - core register and staff
  inventory, inventory_history            - Part 4 resource module
  reports                                 - Part 5 public shortage reports
  resource_requests                       - manager supply requests
  notifications                           - Part 6 in-app notifications
  audit_log                              - Part 7 append-only trail
  approvals                               - Part 7 second-person approvals
  announcements                           - verified public notices (bilingual)
"""

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("BIFROST_DB", str(PROJECT_ROOT / "shelters.db")))

UPLOAD_DIR = Path(os.environ.get(
    "BIFROST_UPLOADS", str(PROJECT_ROOT / "uploads")))

STATUS_STALE_HOURS = 24


def utc_now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------------------
# Canonical resource categories (Part 4). key is stable storage id;
# label/unit/min feed forms and tables; restricted rows are updated only by
# managers/admins (enforced in the routes).
# ---------------------------------------------------------------------------
RESOURCE_CATEGORIES = [
    {"key": "food_packets", "label": "Food packets", "unit": "packets",
     "min_required": 50, "restricted": False},
    {"key": "drinking_water", "label": "Drinking water", "unit": "litres",
     "min_required": 200, "restricted": False},
    {"key": "blankets", "label": "Blankets", "unit": "blankets",
     "min_required": 50, "restricted": False},
    {"key": "first_aid", "label": "First-aid supplies", "unit": "kits",
     "min_required": 10, "restricted": False},
    {"key": "beds", "label": "Beds", "unit": "beds",
     "min_required": 40, "restricted": False},
    {"key": "hygiene_kits", "label": "Hygiene kits", "unit": "kits",
     "min_required": 20, "restricted": False},
    {"key": "medical_restricted", "label": "Medicines & medical supplies",
     "unit": "units", "min_required": 10, "restricted": True},
    {"key": "electricity", "label": "Electricity availability", "unit": "hours",
     "min_required": 8, "restricted": False},
    {"key": "other_supplies", "label": "Other essential supplies",
     "unit": "units", "min_required": 0, "restricted": False},
]

CATEGORY_BY_KEY = {c["key"]: c for c in RESOURCE_CATEGORIES}
CATEGORY_BY_LABEL = {c["label"]: c for c in RESOURCE_CATEGORIES}

# Quantities used to seed demo inventory per shelter id (1..4).
DEMO_INVENTORY = {
    1: {"food_packets": 400, "drinking_water": 800, "blankets": 200,
        "first_aid": 25, "beds": 100, "hygiene_kits": 80,
        "medical_restricted": 20, "electricity": 20, "other_supplies": 50},
    2: {"food_packets": 150, "drinking_water": 300, "blankets": 90,
        "first_aid": 8, "beds": 60, "hygiene_kits": 40,
        "medical_restricted": 10, "electricity": 20, "other_supplies": 20},
    3: {"food_packets": 500, "drinking_water": 900, "blankets": 260,
        "first_aid": 30, "beds": 150, "hygiene_kits": 120,
        "medical_restricted": 30, "electricity": 24, "other_supplies": 60},
    4: {"food_packets": 60, "drinking_water": 150, "blankets": 40,
        "first_aid": 5, "beds": 30, "hygiene_kits": 20,
        "medical_restricted": 4, "electricity": 20, "other_supplies": 10},
}

# Legacy inventory item names from earlier phases -> canonical category.
LEGACY_ITEM_MAP = {
    "Water (litres)": "drinking_water",
    "Food (meals)": "food_packets",
    "Blankets": "blankets",
    "Medical kits": "first_aid",
}

DEMO_SHELTERS = [
    ("Demo Shelter 1 - Maple Street School (fictional)",
     "12 Fiction Lane, Sampletown", 200, 150, 52.9550, -1.1550,
     "Water, Food, Medical Aid, Blankets, Sanitation",
     "Wheelchair accessible, step-free entrance",
     "active", "public demo line 555-0101", 1, 1, 1, 1, 1, 1),
    ("Demo Shelter 2 - Northside Community Hall (fictional)",
     "48 Notreal Road, Sampletown", 120, 40, 52.9650, -1.1200,
     "Water, Food, Blankets, Pet-friendly",
     "Step-free entrance", "active", "public demo line 555-0102",
     1, 0, 0, 1, 1, 0),
    ("Demo Shelter 3 - Harbor View Sports Centre (fictional)",
     "7 Imaginary Avenue, Sampletown", 300, 0, 52.9450, -1.1750,
     "Water, Food, Medical Aid, Power, Sanitation",
     "Wheelchair accessible", "active", "public demo line 555-0103",
     1, 1, 1, 1, 1, 1),
    ("Demo Shelter 4 - Hilltop Library Annex (fictional)",
     "99 Madeup Crescent, Sampletown", 80, 65, 52.9700, -1.1500,
     "Water, Blankets, Power",
     "Hearing loop, wheelchair accessible", "active", "public demo line 555-0104",
     1, 1, 0, 1, 1, 1),
]

DEMO_ANNOUNCEMENT = (
    "Demonstration announcement (fictional)",
    "This is a sample verified announcement used to show how public "
    "notices appear. In a real deployment this area would carry "
    "verified emergency information.",
    "प्रदर्शन घोषणा (काल्पनिक)",
    "यह एक नमूना सत्यापित घोषणा है। वास्तविक तैनाती में यहाँ सत्यापित "
    "आपातकालीन जानकारी प्रकाशित होगी।",
)


def get_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _columns(conn, table):
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return {row["name"] for row in rows}


def _add_missing_columns(conn, table, additions):
    """Add columns that do not exist yet; return the names added.

    Callers use the returned names to run one-time backfills for the rows
    that existed before the column appeared (ALTER ... DEFAULT fills
    those rows with the default, not with NULL).
    """
    have = _columns(conn, table)
    added = []
    for column, col_type, default in additions:
        if column not in have:
            conn.execute(
                f"ALTER TABLE {table} ADD COLUMN {column} {col_type} "
                f"DEFAULT {default}")
            added.append(column)
    return added


def init_db():
    """Create/upgrade every table, then seed only what is empty."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shelters (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                name             TEXT    NOT NULL,
                address          TEXT    NOT NULL,
                total_capacity   INTEGER NOT NULL CHECK (total_capacity > 0),
                available_spaces INTEGER NOT NULL CHECK (
                    available_spaces >= 0
                    AND available_spaces <= total_capacity
                )
            )
            """
        )
        acc_columns = ["acc_wheelchair", "acc_toilet", "acc_medical",
                       "acc_family", "acc_water", "acc_assistance"]
        added = _add_missing_columns(conn, "shelters", [
            ("latitude", "REAL", "NULL"),
            ("longitude", "REAL", "NULL"),
            ("facilities", "TEXT", "NULL"),
            ("accessibility", "TEXT", "NULL"),
            ("status", "TEXT", "'active'"),
            ("last_updated", "TEXT", "NULL"),
            ("contact_public", "TEXT", "NULL"),
        ] + [(name, "INTEGER", "0") for name in acc_columns])
        acc_newly_added = any(c in added for c in acc_columns)
        last_updated_newly_added = "last_updated" in added

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL CHECK (role IN
                    ('manager', 'responder', 'admin', 'auditor')),
                active        INTEGER NOT NULL DEFAULT 1,
                created_at    TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS assignments (
                user_id    INTEGER NOT NULL REFERENCES users(id),
                shelter_id INTEGER NOT NULL REFERENCES shelters(id),
                PRIMARY KEY (user_id, shelter_id)
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS reports (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                shelter_id      INTEGER NOT NULL REFERENCES shelters(id),
                reporter_name   TEXT,
                reporter_contact TEXT,
                description     TEXT NOT NULL,
                severity        TEXT NOT NULL CHECK (severity IN
                    ('low', 'medium', 'critical')),
                status          TEXT NOT NULL DEFAULT 'submitted'
                                CHECK (status IN
                    ('submitted', 'under_review', 'verified', 'assigned',
                     'in_progress', 'resolved', 'rejected')),
                escalated       INTEGER NOT NULL DEFAULT 0,
                verified_by     INTEGER,
                assigned_to     INTEGER,
                outcome         TEXT,
                created_at      TEXT NOT NULL,
                updated_at      TEXT NOT NULL,
                category        TEXT,
                photo_filename  TEXT,
                verified_at     TEXT,
                assigned_at     TEXT,
                resolved_at     TEXT
            )
            """
        )
        _add_missing_columns(conn, "reports", [
            ("category", "TEXT", "NULL"),
            ("photo_filename", "TEXT", "NULL"),
            ("verified_at", "TEXT", "NULL"),
            ("assigned_at", "TEXT", "NULL"),
            ("resolved_at", "TEXT", "NULL"),
        ])

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS resource_requests (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                shelter_id INTEGER NOT NULL REFERENCES shelters(id),
                user_id    INTEGER NOT NULL REFERENCES users(id),
                item       TEXT NOT NULL,
                quantity   INTEGER NOT NULL CHECK (quantity > 0),
                status     TEXT NOT NULL DEFAULT 'submitted'
                           CHECK (status IN
                    ('submitted', 'approved', 'fulfilled')),
                created_at TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventory (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                shelter_id   INTEGER NOT NULL REFERENCES shelters(id),
                item         TEXT NOT NULL,
                quantity     INTEGER NOT NULL CHECK (quantity >= 0),
                UNIQUE (shelter_id, item)
            )
            """
        )
        # Richer inventory columns (category key, unit, minimum, notes,
        # updater, timestamp). "item" keeps the human-readable category
        # label so the earlier UNIQUE constraint still protects rows.
        _add_missing_columns(conn, "inventory", [
            ("category", "TEXT", "NULL"),
            ("unit", "TEXT", "'units'"),
            ("min_required", "INTEGER", "0"),
            ("notes", "TEXT", "NULL"),
            ("updated_by", "TEXT", "NULL"),
            ("updated_at", "TEXT", "NULL"),
        ])

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS inventory_history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                shelter_id INTEGER NOT NULL REFERENCES shelters(id),
                category   TEXT NOT NULL,
                old_quantity INTEGER,
                new_quantity INTEGER NOT NULL,
                changed_by TEXT,
                note      TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER REFERENCES users(id),
                role       TEXT,
                shelter_id INTEGER REFERENCES shelters(id),
                report_id  INTEGER,
                category   TEXT NOT NULL,
                priority   TEXT NOT NULL DEFAULT 'normal'
                           CHECK (priority IN ('normal', 'high', 'urgent')),
                message    TEXT NOT NULL,
                read       INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                username   TEXT,
                role       TEXT,
                action     TEXT NOT NULL,
                details    TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        _add_missing_columns(conn, "audit_log", [
            ("previous_value", "TEXT", "NULL"),
            ("new_value", "TEXT", "NULL"),
            ("reason", "TEXT", "NULL"),
            ("reference", "TEXT", "NULL"),
        ])

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS approvals (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                action_type  TEXT NOT NULL,
                target_id    INTEGER NOT NULL,
                summary      TEXT NOT NULL,
                reason       TEXT NOT NULL,
                requested_by INTEGER NOT NULL REFERENCES users(id),
                status       TEXT NOT NULL DEFAULT 'pending'
                             CHECK (status IN
                    ('pending', 'approved', 'rejected')),
                decided_by   INTEGER,
                decided_at   TEXT,
                created_at   TEXT NOT NULL
            )
            """
        )

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS announcements (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                title      TEXT NOT NULL,
                body       TEXT NOT NULL,
                verified   INTEGER NOT NULL DEFAULT 1,
                active     INTEGER NOT NULL DEFAULT 1,
                created_by INTEGER,
                created_at TEXT NOT NULL
            )
            """
        )
        _add_missing_columns(conn, "announcements", [
            ("title_hi", "TEXT", "NULL"),
            ("body_hi", "TEXT", "NULL"),
        ])

        # Helpful indexes for the filter/lookup patterns used by the app.
        for statement in (
            "CREATE INDEX IF NOT EXISTS idx_assignments_shelter "
                "ON assignments(shelter_id)",
            "CREATE INDEX IF NOT EXISTS idx_reports_status ON reports(status)",
            "CREATE INDEX IF NOT EXISTS idx_reports_shelter "
                "ON reports(shelter_id)",
            "CREATE INDEX IF NOT EXISTS idx_inventory_shelter "
                "ON inventory(shelter_id)",
            "CREATE INDEX IF NOT EXISTS idx_history_shelter "
                "ON inventory_history(shelter_id)",
            "CREATE INDEX IF NOT EXISTS idx_notifications_role "
                "ON notifications(role)",
            "CREATE INDEX IF NOT EXISTS idx_audit_created "
                "ON audit_log(created_at)",
        ):
            conn.execute(statement)

        # ---------------------- seeding / migration data ---------------
        row = conn.execute("SELECT COUNT(*) AS n FROM shelters").fetchone()
        if row["n"] == 0:
            conn.executemany(
                """
                INSERT INTO shelters
                    (name, address, total_capacity, available_spaces,
                     latitude, longitude, facilities, accessibility,
                     status, contact_public, acc_wheelchair, acc_toilet,
                     acc_medical, acc_family, acc_water, acc_assistance,
                     last_updated)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [demo[:2] + demo[2:4] + demo[4:10]
                 + tuple(int(flag) for flag in demo[10:16])
                 + (utc_now_iso(),) for demo in DEMO_SHELTERS],
            )
        else:
            # Existing shelters: backfill newly added columns only when
            # NULL, mapping demo positions by row order as before.
            ids = [r["id"] for r in conn.execute(
                "SELECT id FROM shelters ORDER BY id").fetchall()]
            for position, shelter_id in enumerate(ids):
                demo = DEMO_SHELTERS[min(position, len(DEMO_SHELTERS) - 1)]
                conn.execute(
                    """
                    UPDATE shelters SET
                        latitude = COALESCE(latitude, ?),
                        longitude = COALESCE(longitude, ?),
                        facilities = COALESCE(facilities, ?),
                        accessibility = COALESCE(accessibility, ?),
                        status = COALESCE(NULLIF(status, ''), ?),
                        contact_public = COALESCE(contact_public, ?)
                     WHERE id = ?
                    """,
                    (demo[4], demo[5], demo[6], demo[7], demo[8], demo[9],
                     shelter_id),
                )

            # One-time backfills for rows older than a new column:
            if last_updated_newly_added:
                conn.execute(
                    "UPDATE shelters SET last_updated = ? "
                    "WHERE last_updated IS NULL", (utc_now_iso(),))
            if acc_newly_added:
                # Only fill rows that still carry the ALTER-time zero.
                for position, shelter_id in enumerate(ids):
                    demo = DEMO_SHELTERS[
                        min(position, len(DEMO_SHELTERS) - 1)]
                    conn.execute(
                        """
                        UPDATE shelters SET
                            acc_wheelchair = ?, acc_toilet = ?,
                            acc_medical = ?, acc_family = ?,
                            acc_water = ?, acc_assistance = ?
                         WHERE id = ? AND acc_wheelchair = 0
                           AND acc_toilet = 0 AND acc_medical = 0
                           AND acc_family = 0 AND acc_water = 0
                           AND acc_assistance = 0
                        """,
                        (demo[10], demo[11], demo[12], demo[13],
                         demo[14], demo[15], shelter_id),
                    )

        # Any shelter without a timestamp would show as UNKNOWN forever;
        # stamp such rows once so freshness tracking starts meaningfully.
        conn.execute(
            "UPDATE shelters SET last_updated = ? WHERE last_updated IS NULL",
            (utc_now_iso(),))

        # Legacy inventory rows -> canonical categories, then fill any
        # missing canonical rows (INSERT OR IGNORE respects uniqueness).
        for legacy_item, category_key in LEGACY_ITEM_MAP.items():
            meta = CATEGORY_BY_KEY[category_key]
            conn.execute(
                """
                UPDATE inventory
                   SET item = ?, category = ?, unit = ?,
                       min_required = COALESCE(NULLIF(min_required, 0), ?),
                       updated_at = COALESCE(updated_at, ?)
                 WHERE item = ? AND category IS NULL
                """,
                (meta["label"], category_key, meta["unit"],
                 meta["min_required"], utc_now_iso(), legacy_item),
            )

        have = {r["id"] for r in conn.execute(
            "SELECT id FROM shelters ORDER BY id").fetchall()}
        for shelter_id in have:
            for meta in RESOURCE_CATEGORIES:
                demo_quantities = DEMO_INVENTORY.get(
                    shelter_id, DEMO_INVENTORY[4])
                conn.execute(
                    """
                    INSERT OR IGNORE INTO inventory
                        (shelter_id, item, quantity, category, unit,
                         min_required, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'demo-seed', ?)
                    """,
                    (shelter_id, meta["label"],
                     demo_quantities.get(meta["key"], 0), meta["key"],
                     meta["unit"], meta["min_required"], utc_now_iso()),
                )

        row = conn.execute(
            "SELECT COUNT(*) AS n FROM announcements").fetchone()
        if row["n"] == 0:
            conn.execute(
                """
                INSERT INTO announcements (title, body, title_hi, body_hi,
                                           verified, active, created_by,
                                           created_at)
                VALUES (?, ?, ?, ?, 1, 1, NULL, ?)
                """,
                DEMO_ANNOUNCEMENT + (utc_now_iso(),),
            )


# ===========================================================================
# Shelters
# ===========================================================================

def get_all_shelters(active_only=False, region=None):
    """All shelters ordered by id; optional active-only and region text filter.

    Region matching is a substring test over the address, which keeps the
    demo simple while powering the analytics region filter.
    """
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM shelters ORDER BY id").fetchall()
    shelters = [dict(row) for row in rows]
    if active_only:
        shelters = [s for s in shelters if s.get("status") == "active"]
    if region:
        region = region.strip().lower()
        shelters = [s for s in shelters
                    if region in (s.get("address") or "").lower()]
    return shelters


def get_shelter(shelter_id):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM shelters WHERE id = ?", (shelter_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def add_shelter(name, address, total_capacity, available_spaces,
                latitude=None, longitude=None, facilities=None,
                accessibility=None, contact_public=None,
                acc_flags=None):
    flags = acc_flags or {}
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO shelters
                (name, address, total_capacity, available_spaces,
                 latitude, longitude, facilities, accessibility,
                 status, contact_public, acc_wheelchair, acc_toilet,
                 acc_medical, acc_family, acc_water, acc_assistance,
                 last_updated)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (name, address, total_capacity, available_spaces,
             latitude, longitude, facilities, accessibility,
             contact_public,
             int(flags.get("wheelchair", 0)), int(flags.get("toilet", 0)),
             int(flags.get("medical", 0)), int(flags.get("family", 0)),
             int(flags.get("water", 0)), int(flags.get("assistance", 0)),
             utc_now_iso()),
        )


def update_shelter(shelter_id, name, address, total_capacity,
                   available_spaces, latitude=None, longitude=None,
                   facilities=None, accessibility=None, contact_public=None,
                   acc_flags=None):
    flags = acc_flags or {}
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE shelters SET
                name = ?, address = ?, total_capacity = ?,
                available_spaces = ?, latitude = ?, longitude = ?,
                facilities = ?, accessibility = ?, contact_public = ?,
                acc_wheelchair = ?, acc_toilet = ?, acc_medical = ?,
                acc_family = ?, acc_water = ?, acc_assistance = ?,
                last_updated = ?
             WHERE id = ?
            """,
            (name, address, total_capacity, available_spaces,
             latitude, longitude, facilities, accessibility,
             contact_public,
             int(flags.get("wheelchair", 0)), int(flags.get("toilet", 0)),
             int(flags.get("medical", 0)), int(flags.get("family", 0)),
             int(flags.get("water", 0)), int(flags.get("assistance", 0)),
             utc_now_iso(), shelter_id),
        )


def update_shelter_availability(shelter_id, available_spaces):
    with get_connection() as conn:
        conn.execute(
            "UPDATE shelters SET available_spaces = ?, last_updated = ? "
            "WHERE id = ?",
            (available_spaces, utc_now_iso(), shelter_id),
        )


def set_shelter_status(shelter_id, status):
    with get_connection() as conn:
        conn.execute(
            "UPDATE shelters SET status = ?, last_updated = ? WHERE id = ?",
            (status, utc_now_iso(), shelter_id),
        )


def delete_shelter(shelter_id):
    """Remove a shelter and its dependent operational rows.

    Hard deletion only happens after a second-admin approval (see the
    approval route). The append-only audit log and approval records are
    deliberately KEPT so the deletion itself stays traceable.
    """
    with get_connection() as conn:
        # Dependent rows first, so foreign keys never block the delete.
        conn.execute(
            "DELETE FROM assignments WHERE shelter_id = ?", (shelter_id,))
        conn.execute(
            "DELETE FROM inventory WHERE shelter_id = ?", (shelter_id,))
        conn.execute(
            "DELETE FROM inventory_history WHERE shelter_id = ?",
            (shelter_id,))
        conn.execute(
            "DELETE FROM reports WHERE shelter_id = ?", (shelter_id,))
        conn.execute(
            "DELETE FROM resource_requests WHERE shelter_id = ?",
            (shelter_id,))
        conn.execute(
            "DELETE FROM notifications WHERE shelter_id = ?",
            (shelter_id,))
        cursor = conn.execute(
            "DELETE FROM shelters WHERE id = ?", (shelter_id,))
    return cursor.rowcount > 0


# ===========================================================================
# Users / assignments
# ===========================================================================

def create_user(username, password_hash, role):
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, active, "
            "created_at) VALUES (?, ?, ?, 1, ?)",
            (username, password_hash, role, utc_now_iso()),
        )


def get_user(user_id):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row is not None else None


def get_user_by_username(username):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()
    return dict(row) if row is not None else None


def list_users():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, username, role, active, created_at FROM users "
            "ORDER BY id").fetchall()
    return [dict(row) for row in rows]


def count_users():
    with get_connection() as conn:
        return conn.execute("SELECT COUNT(*) AS n FROM users").fetchone()["n"]


def set_user_active(user_id, active):
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET active = ? WHERE id = ?", (active, user_id))


def set_user_password(user_id, password_hash):
    with get_connection() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, user_id))


def assign_manager(user_id, shelter_id):
    with get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO assignments (user_id, shelter_id) "
            "VALUES (?, ?)", (user_id, shelter_id))


def unassign_manager(user_id, shelter_id):
    with get_connection() as conn:
        conn.execute(
            "DELETE FROM assignments WHERE user_id = ? AND shelter_id = ?",
            (user_id, shelter_id))


def assigned_shelter_ids(user_id):
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT shelter_id FROM assignments WHERE user_id = ?",
            (user_id,)).fetchall()
    return [row["shelter_id"] for row in rows]


def list_assignments():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT a.user_id, a.shelter_id, u.username,
                   s.name AS shelter_name
              FROM assignments a
              JOIN users u    ON u.id = a.user_id
              JOIN shelters s ON s.id = a.shelter_id
             ORDER BY u.username, s.name
            """
        ).fetchall()
    return [dict(row) for row in rows]


# ===========================================================================
# Inventory (Part 4) + history
# ===========================================================================

def list_inventory(shelter_id):
    """All canonical category rows for a shelter, including missing ones.

    Rows that do not exist yet are synthesized with quantity 0 and
    updated_at NULL so every shelter shows the complete category set;
    app.py computes the display status for each row.
    """
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM inventory WHERE shelter_id = ? ORDER BY id",
            (shelter_id,)).fetchall()
    stored = {row["category"]: dict(row) for row in rows
              if row["category"] in CATEGORY_BY_KEY}
    result = []
    for meta in RESOURCE_CATEGORIES:
        row = stored.get(meta["key"])
        if row is None:
            row = {
                "shelter_id": shelter_id, "category": meta["key"],
                "item": meta["label"], "quantity": 0,
                "unit": meta["unit"], "min_required": meta["min_required"],
                "notes": None, "updated_by": None, "updated_at": None,
            }
        result.append(row)
    return result


def get_inventory_row(shelter_id, category_key):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM inventory WHERE shelter_id = ? AND category = ?",
            (shelter_id, category_key)).fetchone()
    return dict(row) if row is not None else None


def set_inventory(shelter_id, category_key, quantity, unit, min_required,
                 notes, updated_by_username):
    """Upsert one category row and append a history entry.

    The previous quantity is preserved in inventory_history; nothing is
    silently overwritten.
    """
    meta = CATEGORY_BY_KEY[category_key]
    label = meta["label"]
    with get_connection() as conn:
        old_row = conn.execute(
            "SELECT quantity FROM inventory WHERE shelter_id = ? "
            "AND item = ?", (shelter_id, label)).fetchone()
        old_quantity = old_row["quantity"] if old_row else None
        conn.execute(
            """
            INSERT INTO inventory
                (shelter_id, item, quantity, category, unit,
                 min_required, notes, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(shelter_id, item)
            DO UPDATE SET quantity = excluded.quantity,
                          unit = excluded.unit,
                          min_required = excluded.min_required,
                          notes = excluded.notes,
                          updated_by = excluded.updated_by,
                          updated_at = excluded.updated_at
            """,
            (shelter_id, label, quantity, category_key, unit,
             min_required, notes or None, updated_by_username,
             utc_now_iso()),
        )
        conn.execute(
            """
            INSERT INTO inventory_history
                (shelter_id, category, old_quantity, new_quantity,
                 changed_by, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (shelter_id, category_key, old_quantity, quantity,
             updated_by_username, notes, utc_now_iso()),
        )
    return old_quantity


def list_inventory_history(shelter_id=None, limit=100):
    query = """
        SELECT h.*, s.name AS shelter_name
          FROM inventory_history h
          JOIN shelters s ON s.id = h.shelter_id
    """
    params = []
    if shelter_id:
        query += " WHERE h.shelter_id = ?"
        params.append(shelter_id)
    query += " ORDER BY h.id DESC LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def all_inventory_rows():
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT i.*, s.name AS shelter_name FROM inventory i "
            "JOIN shelters s ON s.id = i.shelter_id "
            "WHERE i.category IS NOT NULL ORDER BY s.name, i.item"
        ).fetchall()
    return [dict(row) for row in rows]


# ===========================================================================
# Reports (Part 5)
# ===========================================================================

def add_report(shelter_id, reporter_name, reporter_contact,
               description, severity, category=None, photo_filename=None):
    now = utc_now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO reports (shelter_id, reporter_name,
                                 reporter_contact, description, severity,
                                 status, category, photo_filename,
                                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'submitted', ?, ?, ?, ?)
            """,
            (shelter_id, reporter_name, reporter_contact,
             description, severity, category, photo_filename, now, now),
        )


def list_reports(status=None):
    query = """
        SELECT r.*, s.name AS shelter_name
          FROM reports r
          JOIN shelters s ON s.id = r.shelter_id
    """
    params = []
    if status:
        query += " WHERE r.status = ?"
        params.append(status)
    query += " ORDER BY r.id DESC"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_report(report_id):
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT r.*, s.name AS shelter_name
              FROM reports r
              JOIN shelters s ON s.id = r.shelter_id
             WHERE r.id = ?
            """,
            (report_id,),
        ).fetchone()
    return dict(row) if row is not None else None


_STATUS_TIMESTAMPS = {
    "verified": "verified_at",
    "assigned": "assigned_at",
    "resolved": "resolved_at",
}


def update_report(report_id, status=None, verified_by=None,
                  assigned_to=None, outcome=None, escalated=None):
    fields, params = [], []
    if status is not None:
        fields.append("status = ?")
        params.append(status)
        stamp = _STATUS_TIMESTAMPS.get(status)
        if stamp:
            fields.append(f"{stamp} = ?")
            params.append(utc_now_iso())
    for column, value in (("verified_by", verified_by),
                          ("assigned_to", assigned_to),
                          ("outcome", outcome)):
        if value is not None:
            fields.append(f"{column} = ?")
            params.append(value)
    if escalated is not None:
        fields.append("escalated = ?")
        params.append(escalated)
    if not fields:
        return
    fields.append("updated_at = ?")
    params.append(utc_now_iso())
    params.append(report_id)
    with get_connection() as conn:
        conn.execute(
            f"UPDATE reports SET {', '.join(fields)} WHERE id = ?", params)


# ===========================================================================
# Resource requests
# ===========================================================================

def add_resource_request(shelter_id, user_id, item, quantity):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO resource_requests
                (shelter_id, user_id, item, quantity, status, created_at)
            VALUES (?, ?, ?, ?, 'submitted', ?)
            """,
            (shelter_id, user_id, item, quantity, utc_now_iso()),
        )


def list_resource_requests():
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT rr.*, s.name AS shelter_name, u.username
              FROM resource_requests rr
              JOIN shelters s ON s.id = rr.shelter_id
              JOIN users u    ON u.id = rr.user_id
             ORDER BY rr.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def set_resource_request_status(request_id, status):
    with get_connection() as conn:
        conn.execute(
            "UPDATE resource_requests SET status = ? WHERE id = ?",
            (status, request_id))


# ===========================================================================
# Notifications (Part 6)
# ===========================================================================

def add_notification(role=None, user_id=None, shelter_id=None,
                     report_id=None, category="", priority="normal",
                     message=""):
    """Queue one in-app notification. Target a role, a user, or both."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO notifications
                (user_id, role, shelter_id, report_id, category,
                 priority, message, read, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (user_id, role, shelter_id, report_id, category,
             priority, message, utc_now_iso()),
        )


def list_notifications(role, user_id):
    """Notifications addressed to this user directly or to their role."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM notifications
             WHERE (user_id = ?) OR (user_id IS NULL AND role = ?)
             ORDER BY id DESC LIMIT 100
            """,
            (user_id, role),
        ).fetchall()
    return [dict(row) for row in rows]


def unread_notification_count(role, user_id):
    with get_connection() as conn:
        return conn.execute(
            """
            SELECT COUNT(*) AS n FROM notifications
             WHERE read = 0
               AND ((user_id = ?) OR (user_id IS NULL AND role = ?))
            """,
            (user_id, role),
        ).fetchone()["n"]


def notification_exists(category, report_id=None):
    """True when a notification of this category/reference already exists."""
    query = "SELECT COUNT(*) AS n FROM notifications WHERE category = ?"
    params = [category]
    if report_id is not None:
        query += " AND report_id = ?"
        params.append(report_id)
    with get_connection() as conn:
        return conn.execute(query, params).fetchone()["n"] > 0


def mark_all_notifications_read(role, user_id):
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE notifications SET read = 1
             WHERE read = 0
               AND ((user_id = ?) OR (user_id IS NULL AND role = ?))
            """,
            (user_id, role),
        )


# ===========================================================================
# Announcements (bilingual)
# ===========================================================================

def add_announcement(title, body, created_by, title_hi=None, body_hi=None):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO announcements
                (title, body, title_hi, body_hi, verified, active,
                 created_by, created_at)
            VALUES (?, ?, ?, ?, 1, 1, ?, ?)
            """,
            (title, body, title_hi, body_hi, created_by, utc_now_iso()),
        )


def list_announcements(active_only=True):
    query = "SELECT * FROM announcements"
    if active_only:
        query += " WHERE active = 1 AND verified = 1"
    query += " ORDER BY id DESC"
    with get_connection() as conn:
        rows = conn.execute(query).fetchall()
    return [dict(row) for row in rows]


def toggle_announcement(announcement_id, active):
    with get_connection() as conn:
        conn.execute(
            "UPDATE announcements SET active = ? WHERE id = ?",
            (active, announcement_id))


# ===========================================================================
# Approvals (Part 7 second-person workflow)
# ===========================================================================

def create_approval(action_type, target_id, summary, reason, requested_by):
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO approvals (action_type, target_id, summary, reason,
                                  requested_by, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'pending', ?)
            """,
            (action_type, target_id, summary, reason, requested_by,
             utc_now_iso()),
        )


def list_approvals(status=None):
    query = """
        SELECT a.*, u.username AS requested_by_name,
               d.username AS decided_by_name
          FROM approvals a
          JOIN users u ON u.id = a.requested_by
          LEFT JOIN users d ON d.id = a.decided_by
    """
    params = []
    if status:
        query += " WHERE a.status = ?"
        params.append(status)
    query += " ORDER BY a.id DESC"
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_approval(approval_id):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def decide_approval(approval_id, decision, decided_by):
    """Mark an approval approved/rejected; the caller applies the effect."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE approvals SET status = ?, decided_by = ?, decided_at = ? "
            "WHERE id = ? AND status = 'pending'",
            (decision, decided_by, utc_now_iso(), approval_id),
        )


# ===========================================================================
# Audit log (append-only; extended fields for prev/new/reason/reference)
# ===========================================================================

def log_action(username, role, action, details="",
               previous_value=None, new_value=None, reason=None,
               reference=None):
    """Append one audit entry. Nothing in the app deletes these rows."""
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO audit_log (username, role, action, details,
                                  previous_value, new_value, reason,
                                  reference, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (username, role, action, details,
             str(previous_value) if previous_value is not None else None,
             str(new_value) if new_value is not None else None,
             reason, reference, utc_now_iso()),
        )


def list_audit(limit=200, username=None, shelter=None, action=None,
               date_from=None, date_to=None):
    """Audit rows newest-first with optional filters (Part 7 dashboard)."""
    query = "SELECT * FROM audit_log"
    clauses, params = [], []
    if username:
        clauses.append("username LIKE ?")
        params.append(f"%{username}%")
    if action:
        clauses.append("action LIKE ?")
        params.append(f"%{action}%")
    if shelter:
        clauses.append("(details LIKE ? OR previous_value LIKE ? "
                        "OR new_value LIKE ?)")
        params += [f"%{shelter}%", f"%{shelter}%", f"%{shelter}%"]
    if date_from:
        clauses.append("created_at >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("created_at <= ?")
        params.append(date_to + "Z")
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]
