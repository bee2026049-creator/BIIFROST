"""
BIFROST - test_shelter_module.py
================================

Self-checks for the Shelter Management Dashboard module. Since the
module moved behind administrator authentication, the suite first
creates an administrator account in the temporary database and signs
in, exactly the way a real staff member would (including the CSRF
token from the login form).

Run from the project folder:

    D:\\BIFROST\\.venv\\Scripts\\python.exe test_shelter_module.py

Tests run against a throwaway database, so shelters.db is untouched.
"""

import os
import re
import sys
import tempfile

_TEST_DIR = tempfile.mkdtemp(prefix="bifrost_test_")
os.environ["BIFROST_DB"] = os.path.join(_TEST_DIR, "test_shelters.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database   # noqa: E402
import security   # noqa: E402
from app import app  # noqa: E402

ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "adminpass123"
APPROVER_USERNAME = "admin2"          # second administrator for approvals
APPROVER_PASSWORD = "approverpass123"

database.create_user(ADMIN_USERNAME,
                     security.hash_password(ADMIN_PASSWORD), "admin")
database.create_user(APPROVER_USERNAME,
                     security.hash_password(APPROVER_PASSWORD), "admin")

client = app.test_client()
passed = 0
failed = 0


def check(label, condition):
    global passed, failed
    if condition:
        passed += 1
        print(f"PASS: {label}")
    else:
        failed += 1
        print(f"FAIL: {label}")


def csrf_token_from(html):
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', html)
    return match.group(1) if match else ""


def find_shelter_by_name(name):
    for shelter in database.get_all_shelters():
        if shelter["name"] == name:
            return shelter
    return None


# ---------------------------------------------------------------------------
# 0. Access control baseline: anonymous visitors are redirected to login.
# ---------------------------------------------------------------------------
response = client.get("/dashboard")
check("Anonymous /dashboard redirects to login (302)", response.status_code == 302)
check("Redirect points at the login page", "/login" in response.headers.get("Location", ""))

# ---------------------------------------------------------------------------
# 0b. Sign in as the administrator (login rate limiter stays untouched).
# ---------------------------------------------------------------------------
login_html = client.get("/login").get_data(as_text=True)
token = csrf_token_from(login_html)
check("Login page exposes a CSRF token", bool(token))
response = client.post("/login", data={
    "username": ADMIN_USERNAME,
    "password": ADMIN_PASSWORD,
    "csrf_token": token,
}, follow_redirects=False)
check("Administrator login redirects (302)", response.status_code == 302)

# The login flow rotates the CSRF token, so capture the fresh one from
# a page rendered after signing in (its forms embed the current token).
token = csrf_token_from(client.get("/dashboard").get_data(as_text=True))
check("Post-login page exposes a fresh CSRF token", bool(token))

# Sign in a second administrator as well: high-impact deletions need a
# different person to approve them (Part 7 second-person workflow).
approver = app.test_client()
approver_login_html = approver.get("/login").get_data(as_text=True)
approver.post("/login", data={
    "username": APPROVER_USERNAME,
    "password": APPROVER_PASSWORD,
    "csrf_token": csrf_token_from(approver_login_html),
})
approver_token = csrf_token_from(
    approver.get("/dashboard").get_data(as_text=True))
check("Second administrator can also sign in", bool(approver_token))

# ---------------------------------------------------------------------------
# 1. The landing page is preserved and still served at "/".
# ---------------------------------------------------------------------------
response = client.get("/")
check("Landing page still returns HTTP 200", response.status_code == 200)
body = response.get_data(as_text=True)
check("Landing page still shows the BIFROST hero title", "Safer routes" in body)
check("Landing page still shows the About section copy", "About the platform" in body)

# ---------------------------------------------------------------------------
# 2. The admin dashboard renders seeded shelters and summary tiles.
#    Seed data: 4 shelters, capacity 700, available 255, one FULL.
# ---------------------------------------------------------------------------
response = client.get("/dashboard")
body = response.get_data(as_text=True)
check("Dashboard returns HTTP 200 for the admin", response.status_code == 200)
check("Dashboard shows its title", "Shelter Management Dashboard" in body)
check("Dashboard lists demo shelter 1", "Demo Shelter 1 - Maple Street School" in body)
check("Dashboard lists demo shelter 3", "Demo Shelter 3 - Harbor View Sports Centre" in body)
check("Dashboard lists demo shelter 4", "Demo Shelter 4 - Hilltop Library Annex" in body)
check("Dashboard shows all four summary tiles",
      all(label in body for label in
          ["Registered shelters", "Total capacity", "Available spaces", "Full shelters"]))
check("Registered shelters stat equals 4", '<p class="stat-value">4</p>' in body)
check("Total capacity stat equals 700 (200+120+300+80)", '<p class="stat-value">700</p>' in body)
check("Available spaces stat equals 255 (150+40+0+65)", '<p class="stat-value">255</p>' in body)
check("Full shelters stat equals 1", '<p class="stat-value">1</p>' in body)
check("Seeded shelter with zero availability is marked FULL", "FULL" in body)
check("Open shelters are marked OPEN", "OPEN" in body)

# ---------------------------------------------------------------------------
# 3. Adding a shelter through the form (happy path).
# ---------------------------------------------------------------------------
response = client.post("/dashboard/add", data={
    "csrf_token": token,
    "name": "Test Shelter Alpha (fictional)",
    "address": "1 Test Way, Demo City",
    "total_capacity": "100",
    "available_spaces": "90",
}, follow_redirects=True)
body = response.get_data(as_text=True)
check("Add shelter shows the success message", "Shelter added successfully." in body)
check("Added shelter appears in the table", "Test Shelter Alpha (fictional)" in body)
alpha = find_shelter_by_name("Test Shelter Alpha (fictional)")
check("Added shelter exists in the database", alpha is not None)
if alpha:
    check("Added shelter stored capacity 100", alpha["total_capacity"] == 100)
    check("Added shelter stored availability 90", alpha["available_spaces"] == 90)

response = client.get("/dashboard")
body = response.get_data(as_text=True)
check("Registered shelters stat updated to 5", '<p class="stat-value">5</p>' in body)
check("Total capacity stat updated to 800", '<p class="stat-value">800</p>' in body)
check("Available spaces stat updated to 345", '<p class="stat-value">345</p>' in body)

# ---------------------------------------------------------------------------
# 4. Automatic FULL marking: a shelter with zero available spaces.
# ---------------------------------------------------------------------------
client.post("/dashboard/add", data={
    "csrf_token": token,
    "name": "Test Shelter Beta-Full (fictional)",
    "address": "2 Test Way, Demo City",
    "total_capacity": "50",
    "available_spaces": "0",
})
beta = find_shelter_by_name("Test Shelter Beta-Full (fictional)")
check("Zero-availability shelter exists", beta is not None)
response = client.get("/dashboard")
body = response.get_data(as_text=True)
check("Full shelters stat updated to 2", '<p class="stat-value">2</p>' in body)

# ---------------------------------------------------------------------------
# 5. Validation: bad submissions are rejected and nothing is saved.
# ---------------------------------------------------------------------------
before = len(database.get_all_shelters())

client.post("/dashboard/add", data={
    "csrf_token": token,
    "name": "Bad Shelter Oversubscribed",
    "address": "3 Test Way, Demo City",
    "total_capacity": "10",
    "available_spaces": "11",
}, follow_redirects=True)
check("Oversubmitted shelter was not saved",
      find_shelter_by_name("Bad Shelter Oversubscribed") is None)

client.post("/dashboard/add", data={
    "csrf_token": token,
    "name": "Bad Shelter Negative",
    "address": "4 Test Way, Demo City",
    "total_capacity": "10",
    "available_spaces": "-3",
}, follow_redirects=True)
check("Negative availability was rejected",
      find_shelter_by_name("Bad Shelter Negative") is None)

client.post("/dashboard/add", data={
    "csrf_token": token,
    "name": "Bad Shelter Text",
    "address": "5 Test Way, Demo City",
    "total_capacity": "ten",
    "available_spaces": "5",
}, follow_redirects=True)
check("Non-numeric capacity was rejected",
      find_shelter_by_name("Bad Shelter Text") is None)

client.post("/dashboard/add", data={
    "csrf_token": token,
    "name": "",
    "address": "",
    "total_capacity": "30",
    "available_spaces": "30",
}, follow_redirects=True)
check("Empty name/address submission was rejected",
      len(database.get_all_shelters()) == before)

# A POST without a CSRF token is refused outright (HTTP 400).
response = client.post("/dashboard/add", data={
    "name": "No Token Shelter", "address": "x",
    "total_capacity": "10", "available_spaces": "5"})
check("POST without a CSRF token is rejected (400)", response.status_code == 400)
check("CSRF-less submission saved nothing",
      find_shelter_by_name("No Token Shelter") is None)

# ---------------------------------------------------------------------------
# 6. Editing a shelter (happy path + validation).
# ---------------------------------------------------------------------------
alpha_id = alpha["id"] if alpha else 999999
response = client.get(f"/shelters/{alpha_id}/edit")
body = response.get_data(as_text=True)
check("Edit page returns HTTP 200", response.status_code == 200)
check("Edit form is pre-filled with the shelter name",
      "Test Shelter Alpha (fictional)" in body)

response = client.post(f"/shelters/{alpha_id}/edit", data={
    "csrf_token": token,
    "name": "Test Shelter Alpha-Renamed (fictional)",
    "address": "1 Renamed Road, Demo City",
    "total_capacity": "120",
    "available_spaces": "110",
}, follow_redirects=True)
body = response.get_data(as_text=True)
check("Edit save shows the success message", "Shelter updated successfully." in body)
renamed = find_shelter_by_name("Test Shelter Alpha-Renamed (fictional)")
check("Edited shelter exists under its new name", renamed is not None)
if renamed:
    check("Edited shelter no longer exists under its old name",
          find_shelter_by_name("Test Shelter Alpha (fictional)") is None)
    check("Edited shelter stored new capacity 120", renamed["total_capacity"] == 120)
    check("Edited shelter stored new availability 110", renamed["available_spaces"] == 110)

response = client.post(f"/shelters/{alpha_id}/edit", data={
    "csrf_token": token,
    "name": "Test Shelter Alpha-Renamed (fictional)",
    "address": "1 Renamed Road, Demo City",
    "total_capacity": "100",
    "available_spaces": "150",   # greater than capacity: must fail
}, follow_redirects=True)
body = response.get_data(as_text=True)
check("Invalid edit shows the validation error",
      "Available spaces cannot exceed total capacity" in body)
after_bad_edit = find_shelter_by_name("Test Shelter Alpha-Renamed (fictional)")
if after_bad_edit:
    check("Invalid edit left stored values unchanged",
          after_bad_edit["total_capacity"] == 120
          and after_bad_edit["available_spaces"] == 110)

response = client.get("/shelters/999999/edit")
check("Editing an unknown shelter id returns HTTP 404", response.status_code == 404)

# ---------------------------------------------------------------------------
# 7. Deleting a shelter: reason + confirmation + second-admin approval.
# ---------------------------------------------------------------------------
beta_id = beta["id"] if beta else 999999
response = client.get(f"/shelters/{beta_id}/delete")
body = response.get_data(as_text=True)
check("Delete confirmation page returns HTTP 200", response.status_code == 200)
check("Confirmation page names the shelter",
      "Test Shelter Beta-Full (fictional)" in body)
check("Confirmation page asks before deleting", "Delete this shelter?" in body)
check("Confirmation page requires an audited reason",
      "Reason for deletion" in body)
check("GET alone does not delete the shelter (confirmation required)",
      find_shelter_by_name("Test Shelter Beta-Full (fictional)") is not None)

# A deletion POST without a reason is refused and deletes nothing.
response = client.post(f"/shelters/{beta_id}/delete", data={
    "csrf_token": token, "reason": ""}, follow_redirects=True)
check("Reasonless deletion request is refused",
      "requires a reason" in response.get_data(as_text=True))
check("Shelter still present after reasonless request",
      find_shelter_by_name("Test Shelter Beta-Full (fictional)") is not None)

# The proper request records a pending approval instead of deleting.
response = client.post(f"/shelters/{beta_id}/delete", data={
    "csrf_token": token, "reason": "test cleanup"}, follow_redirects=True)
body = response.get_data(as_text=True)
check("Deletion request recorded for second approval",
      "another administrator must approve" in body)
check("Shelter still present until approval lands",
      find_shelter_by_name("Test Shelter Beta-Full (fictional)") is not None)

approvals_page = client.get("/admin/approvals").get_data(as_text=True)
check("Approvals page lists the pending request",
      "Delete shelter: Test Shelter Beta-Full (fictional)" in approvals_page)

pending_delete = next(
    a for a in database.list_approvals(status="pending")
    if a["action_type"] == "shelter_delete"
    and a["target_id"] == beta_id)

# The requester cannot approve their own request...
response = client.post(
    f"/admin/approvals/{pending_delete['id']}/decide",
    data={"csrf_token": token, "decision": "approved"},
    follow_redirects=True)
check("Self-approval is refused",
      "cannot approve your own request" in response.get_data(as_text=True))
check("Shelter still present after refused self-approval",
      find_shelter_by_name("Test Shelter Beta-Full (fictional)") is not None)

# ...but the second administrator can, which applies the deletion.
response = approver.post(
    f"/admin/approvals/{pending_delete['id']}/decide",
    data={"csrf_token": approver_token, "decision": "approved"},
    follow_redirects=True)
check("Second-admin approval succeeds",
      "Approval recorded." in response.get_data(as_text=True))
check("Deleted shelter is gone from the database",
      find_shelter_by_name("Test Shelter Beta-Full (fictional)") is None)
response = client.get("/dashboard")
check("Deleted shelter no longer appears on the dashboard page",
      "Test Shelter Beta-Full"
      not in response.get_data(as_text=True))

response = client.post("/shelters/999999/delete", data={"csrf_token": token})
check("Deleting an unknown shelter id returns HTTP 404", response.status_code == 404)

response = client.get("/dashboard")
body = response.get_data(as_text=True)
check("Full shelters stat back to 1 after deletion", '<p class="stat-value">1</p>' in body)

# ---------------------------------------------------------------------------
# 8. Database safety net: CHECK constraint refuses impossible rows.
# ---------------------------------------------------------------------------
try:
    database.add_shelter("Impossible Row", "Nowhere", 10, 20)
    constraint_blocked = False
except Exception:
    constraint_blocked = True
    check("SQLite CHECK constraint blocks availability above capacity", True)
if not constraint_blocked:
    check("SQLite CHECK constraint blocks availability above capacity", False)

# ---------------------------------------------------------------------------
# Final summary.
# ---------------------------------------------------------------------------
print()
print(f"RESULT: {passed} checks passed, {failed} checks failed.")
print(f"(Tests used a temporary database at: {os.environ['BIFROST_DB']})")
sys.exit(0 if failed == 0 else 1)
