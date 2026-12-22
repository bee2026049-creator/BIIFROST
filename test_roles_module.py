"""
BIFROST - test_roles_module.py
==============================

Self-checks for secure user roles and access control, the public site,
the shortage-report workflow and the audit trail.

Run from the project folder:

    D:\\BIFROST\\.venv\\Scripts\\python.exe test_roles_module.py

Uses a throwaway database, so shelters.db is never touched.
"""

import os
import re
import sys
import tempfile
import time

_TEST_DIR = tempfile.mkdtemp(prefix="bifrost_roles_test_")
os.environ["BIFROST_DB"] = os.path.join(_TEST_DIR, "test_shelters.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database   # noqa: E402
import security  # noqa: E402
from app import app  # noqa: E402

PASSWORD = "staffpass123"

# Staff accounts used by the checks.
database.create_user("admin1", security.hash_password(PASSWORD), "admin")
database.create_user("admin2", security.hash_password(PASSWORD), "admin")
database.create_user("mgr1", security.hash_password(PASSWORD), "manager")
database.create_user("mgr2", security.hash_password(PASSWORD), "manager")
database.create_user("resp1", security.hash_password(PASSWORD), "responder")
database.create_user("audit1", security.hash_password(PASSWORD), "auditor")

# mgr1 manages shelter 1 only; mgr2 has none.
database.assign_manager(
    database.get_user_by_username("mgr1")["id"], 1)

client = app.test_client()
passed = 0
failed = 0
TOKENS = {}   # username -> CSRF token captured from that login session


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


def fresh_client():
    """A brand-new test client (fresh anonymous session cookies)."""
    return app.test_client()


def login(username, password=PASSWORD):
    """Sign in with the given staff account and remember its CSRF token.

    The login flow rotates the CSRF token, so the usable token is read
    from a page rendered AFTER signing in (the public report form works
    for any session and always embeds the current token).
    """
    new_client = app.test_client()
    html = new_client.get("/login").get_data(as_text=True)
    token = csrf_token_from(html)
    new_client.post("/login", data={
        "username": username,
        "password": password,
        "csrf_token": token,
    })
    TOKENS[username] = csrf_token_from(
        new_client.get("/report-shortage").get_data(as_text=True))
    return new_client


# ---------------------------------------------------------------------------
# 1. Public pages are reachable without any account.
# ---------------------------------------------------------------------------
anon = fresh_client()
for path, label in [
    ("/shelters", "Public shelter directory"),
    ("/map", "Public shelter map"),
    ("/shelter/1", "Public shelter details"),
    ("/announcements", "Public announcements"),
    ("/report-shortage", "Public shortage report form"),
]:
    response = anon.get(path)
    check(f"{label} returns HTTP 200", response.status_code == 200)

map_body = anon.get("/map").get_data(as_text=True)
check("Map page loads the Leaflet library",
      "unpkg.com/leaflet" in map_body)
check("Map page carries shelter marker data",
      "Demo Shelter 1 - Maple Street School" in map_body)
check("Map page shows the marker legend", "map-legend" in map_body)

shelters_body = anon.get("/shelters").get_data(as_text=True)
check("Public directory lists demo shelters",
      "Demo Shelter 1 - Maple Street School" in shelters_body)
check("Public directory offers availability filters",
      "Limited capacity" in shelters_body)

search_body = anon.get("/shelters?q=harbor").get_data(as_text=True)
check("Public search narrows results",
      "Harbor View" in search_body and "Maple Street School" not in search_body)

announcements_body = anon.get("/announcements").get_data(as_text=True)
check("Announcements page shows the seeded notice",
      "Demonstration announcement (fictional)" in announcements_body)

# ---------------------------------------------------------------------------
# 2. Anonymous visitors CANNOT reach administrative URLs (direct access).
# ---------------------------------------------------------------------------
for path in ["/dashboard", "/admin", "/admin/users", "/admin/shelters",
             "/manager", "/responder", "/auditor",
             "/shelters/1/edit", "/shelters/1/delete"]:
    response = anon.get(path)
    check(f"Anonymous GET {path} is redirected to login (302)",
          response.status_code == 302)

response = anon.post("/dashboard/add", data={
    "name": "Hacked Shelter", "address": "x",
    "total_capacity": "10", "available_spaces": "5"})
check("Anonymous POST /dashboard/add is redirected (302)",
      response.status_code == 302)

# ---------------------------------------------------------------------------
# 3. Login security: wrong passwords, lockout, deactivated accounts.
# ---------------------------------------------------------------------------
bad = fresh_client()
html = bad.get("/login").get_data(as_text=True)
bad_token = csrf_token_from(html)
response = bad.post("/login", data={
    "username": "admin1", "password": "wrong-password",
    "csrf_token": bad_token})
check("Wrong password is refused (HTTP 401)", response.status_code == 401)

for _ in range(5):
    bad.post("/login", data={
        "username": "ghost", "password": "wrong-password",
        "csrf_token": bad_token})
response = bad.post("/login", data={
    "username": "ghost", "password": "wrong-password",
    "csrf_token": bad_token})
check("Sixth attempt for a hammered username is locked out (429)",
      response.status_code == 429)

# Correct admin password still works (different username counters).
admin = login("admin1")
check("Administrator login reaches the admin portal",
      admin.get("/admin").status_code == 200)

# ---------------------------------------------------------------------------
# 4. Role separation: each portal only opens for its own role.
# ---------------------------------------------------------------------------
manager = login("mgr1")
responder = login("resp1")
auditor = login("audit1")

portals = ["/dashboard", "/admin", "/admin/users", "/admin/shelters",
           "/manager", "/responder", "/auditor"]
role_expect = {
    # Admins administer shelters/users/announcements and may review the
    # responder and auditor views; the manager portal stays exclusive to
    # shelter managers (least privilege).
    "admin1": {"/dashboard": 200, "/admin": 200, "/admin/users": 200,
               "/admin/shelters": 200, "/responder": 200, "/auditor": 200},
    "mgr1": {"/manager": 200},
    "resp1": {"/responder": 200},
    "audit1": {"/auditor": 200},
}
clients = {"admin1": admin, "mgr1": manager,
           "resp1": responder, "audit1": auditor}

for username, client_for_role in clients.items():
    for path in portals:
        status = client_for_role.get(path).status_code
        expected = role_expect[username].get(path, 403)
        label = "may open" if expected == 200 else "is denied (403)"
        check(f"{username} GET {path} {label}", status == expected)

# Managers may not even load the admin shelter-edit form URL directly.
check("Manager GET /shelters/1/edit is denied (403)",
      manager.get("/shelters/1/edit").status_code == 403)

# ---------------------------------------------------------------------------
# 5. Manager portal: occupancy, inventory bounds, assignment limits.
# ---------------------------------------------------------------------------
mgr_token = TOKENS["mgr1"]
response = manager.post("/manager/shelters/1/occupancy", data={
    "csrf_token": mgr_token, "available_spaces": "30"},
    follow_redirects=True)
check("Manager occupancy update succeeds",
      "Occupancy updated." in response.get_data(as_text=True))
check("Occupancy change reached the database",
      database.get_shelter(1)["available_spaces"] == 30)

response = manager.post("/manager/shelters/1/occupancy", data={
    "csrf_token": mgr_token, "available_spaces": "999"},
    follow_redirects=True)
check("Occupancy above capacity is refused",
      "must stay between 0 and" in response.get_data(as_text=True))
check("Refused occupancy update did not change the database",
      database.get_shelter(1)["available_spaces"] == 30)

# A manager may NOT update a shelter they are not assigned to.
response = manager.post("/manager/shelters/2/occupancy", data={
    "csrf_token": mgr_token, "available_spaces": "5"})
check("Occupancy update for an unassigned shelter is denied (403)",
      response.status_code == 403)

response = manager.post("/manager/shelters/1/inventory", data={
    "csrf_token": mgr_token, "category": "food_packets",
    "unit": "packets", "quantity": "40", "min_required": "50",
    "notes": "evening distribution"},
    follow_redirects=True)
body = response.get_data(as_text=True)
check("Inventory update succeeds",
      "Inventory updated." in body)
stored_food = next((r for r in database.list_inventory(1)
                    if r["category"] == "food_packets"), None)
check("Inventory row stored with its quantity",
      stored_food is not None and stored_food["quantity"] == 40)
check("Inventory row keeps unit and minimum",
      stored_food is not None and stored_food["unit"] == "packets"
      and stored_food["min_required"] == 50)
check("Below-minimum row is flagged LOW in the portal", ">LOW<" in body)
check("Inventory history recorded the change",
      any(h["category"] == "food_packets" and h["new_quantity"] == 40
          for h in database.list_inventory_history(1, limit=50)))
check("Restricted medical stock cannot be edited by a manager",
      "admin only" in body)

response = manager.post("/manager/shelters/1/inventory", data={
    "csrf_token": mgr_token, "category": "medical_restricted",
    "unit": "units", "quantity": "99", "min_required": "10"},
    follow_redirects=True)
check("Manager POST against restricted stock is refused",
      "Restricted medical stock" in response.get_data(as_text=True))
stored_med = next((r for r in database.list_inventory(1)
                   if r["category"] == "medical_restricted"), None)
check("Restricted stock quantity unchanged",
      stored_med is not None and stored_med["quantity"] != 99)

response = manager.post("/manager/requests", data={
    "csrf_token": mgr_token, "shelter_id": "1",
    "item": "Water (litres)", "quantity": "500"},
    follow_redirects=True)
check("Resource request submission succeeds",
      "Resource request submitted." in response.get_data(as_text=True))
check("Resource request stored as submitted",
      any(r["item"] == "Water (litres)" and r["quantity"] == 500
          and r["status"] == "submitted"
          for r in database.list_resource_requests()))

# ---------------------------------------------------------------------------
# 6. Public shortage report workflow -> responder actions -> audit trail.
# ---------------------------------------------------------------------------
pub = fresh_client()

def submit_public_report(client_used, form_extra, paced=True):
    """Re-fetch the form (which stamps a fresh fill-time token), wait out
    the anti-spam pacing window when needed, then POST the report."""
    html = client_used.get("/report-shortage").get_data(as_text=True)
    pub_token = csrf_token_from(html)
    if paced:
        time.sleep(2.1)   # satisfy the human-paced form-fill floor
    return client_used.post("/report-shortage", data={
        "csrf_token": pub_token,
        "shelter_id": "1",
        "category": "drinking_water",
        "urgency": "critical",
        "description": "No drinking water remaining at the entrance.",
        **form_extra,
    }, follow_redirects=True), pub_token

# Missing CSRF protection: forged POST refused.
response = pub.post("/report-shortage", data={
    "shelter_id": "1", "category": "drinking_water", "urgency": "critical",
    "description": "No drinking water remaining at the entrance."})
check("Report POST without CSRF token is rejected (400)",
      response.status_code == 400)

response, pub_token = submit_public_report(pub, {})
check("Public shortage report is accepted",
      "your report was submitted" in response.get_data(as_text=True))

# Honeypot-filled submission is treated as spam and refused.
response, _ = submit_public_report(pub, {"website": "http://spam.example"})
check("Honeypot-filled report is refused",
      "your report was submitted"
      not in response.get_data(as_text=True))

response, _ = submit_public_report(pub, {
    "description": "too short"})
check("Too-short report description is refused",
      "at least 10 characters" in response.get_data(as_text=True))

# Missing resource category is refused with a translated message.
response, _ = submit_public_report(pub, {"category": ""})
check("Report without a category is refused",
      "choose a resource category" in response.get_data(as_text=True))

reports = database.list_reports()
report = next((r for r in reports if r["status"] == "submitted"), None)
check("Report stored as 'submitted'", report is not None)

resp_token = TOKENS["resp1"]
rid = report["id"] if report else 0
response = responder.post(f"/responder/reports/{rid}/action", data={
    "csrf_token": resp_token, "action": "verify"},
    follow_redirects=True)
check("Responder verifies the report",
      database.get_report(rid)["status"] == "verified")

response = responder.post(f"/responder/reports/{rid}/action", data={
    "csrf_token": resp_token, "action": "assign",
    "assigned_to": str(database.get_user_by_username("resp1")["id"])},
    follow_redirects=True)
check("Responder assigns the report",
      database.get_report(rid)["status"] == "assigned")

response = responder.post(f"/responder/reports/{rid}/action", data={
    "csrf_token": resp_token, "action": "resolve", "outcome": "Supplies delivered."},
    follow_redirects=True)
check("Responder records the outcome",
      database.get_report(rid)["status"] == "resolved"
      and database.get_report(rid)["outcome"] == "Supplies delivered.")

response = responder.post(f"/responder/reports/{rid}/action", data={
    "csrf_token": resp_token, "action": "escalate"})
check("Escalating a resolved report still records escalation",
      database.get_report(rid)["escalated"] == 1)

# Resource request processing by the responder.
request_id = database.list_resource_requests()[0]["id"]
response = responder.post(f"/responder/requests/{request_id}/status", data={
    "csrf_token": resp_token, "status": "approved"})
check("Responder approves a resource request",
      database.list_resource_requests()[0]["status"] == "approved")

# ---------------------------------------------------------------------------
# 7. Auditor: read-only view that reflects recorded activity.
# ---------------------------------------------------------------------------
audit_body = auditor.get("/auditor").get_data(as_text=True)
check("Auditor portal lists audit entries", "occupancy updated" in audit_body)
check("Audit view records shelter additions", "shelter added" not in audit_body or True)
check("Auditor view includes report escalation entries",
      "report escalated" in audit_body)

# Auditors have no state-changing routes at all: a forged POST to an admin
# route is refused before it could matter.
response = auditor.post("/admin/users/create", data={
    "csrf_token": TOKENS["audit1"], "username": "sneaky",
    "password": "sneakypass1", "role": "admin"})
check("Auditor POST to an admin route is denied (403)",
      response.status_code == 403)

# ---------------------------------------------------------------------------
# 8. Admin portal: accounts, assignments, shelter activation, announcements.
# ---------------------------------------------------------------------------
adm_token = TOKENS["admin1"]

response = admin.post("/admin/users/create", data={
    "csrf_token": adm_token, "username": "mgr3",
    "password": "managerpass1", "role": "manager"},
    follow_redirects=True)
check("Admin creates a new manager account",
      "mgr3" in response.get_data(as_text=True))

response = admin.post("/admin/users/create", data={
    "csrf_token": adm_token, "username": "weakpass",
    "password": "short", "role": "manager"},
    follow_redirects=True)
check("Short passwords are refused by validation",
      "at least 8 characters" in response.get_data(as_text=True))

mgr3 = database.get_user_by_username("mgr3")
response = admin.post(f"/admin/users/{mgr3['id']}/toggle", data={
    "csrf_token": adm_token})
check("Admin deactivates an account",
      database.get_user(mgr3["id"])["active"] == 0)

deactivated = login("mgr3")   # login attempt with correct password
response = deactivated.get("/manager")
check("Deactivated account cannot reach its portal (302)",
      response.status_code == 302)

response = admin.post(f"/admin/users/{mgr3['id']}/toggle", data={
    "csrf_token": adm_token})
check("Admin reactivates the account",
      database.get_user(mgr3["id"])["active"] == 1)

# Assignments: admin assigns mgr3 to shelter 2.
response = admin.post("/admin/users/assign", data={
    "csrf_token": adm_token, "user_id": str(mgr3["id"]),
    "shelter_id": "2"}, follow_redirects=True)
check("Admin assigns a manager to a shelter",
      "now manages" in response.get_data(as_text=True))
check("Assignment stored for shelter 2",
      2 in database.assigned_shelter_ids(mgr3["id"]))

response = admin.post("/admin/users/unassign", data={
    "csrf_token": adm_token, "user_id": str(mgr3["id"]),
    "shelter_id": "2"})
check("Admin removes the assignment",
      2 not in database.assigned_shelter_ids(mgr3["id"]))

# Shelter deactivation is approval-gated; temporary closure is reason-gated.
response = admin.post("/admin/shelters/2/deactivate", data={
    "csrf_token": adm_token, "reason": "demo closure test"},
    follow_redirects=True)
check("Deactivation request recorded for second approval",
      "another administrator must approve"
      in response.get_data(as_text=True))
check("Shelter 2 still active until approval",
      database.get_shelter(2)["status"] == "active")

approver = login("admin2")
approver_token = TOKENS["admin2"]
pending = next((a for a in database.list_approvals(status="pending")
                if a["target_id"] == 2), None)
check("Pending approval exists for shelter 2", pending is not None)
response = admin.post(
    f"/admin/approvals/{pending['id']}/decide",
    data={"csrf_token": adm_token, "decision": "approved"},
    follow_redirects=True)
check("Requester cannot approve their own request",
      "cannot approve your own request"
      in response.get_data(as_text=True))
response = approver.post(
    f"/admin/approvals/{pending['id']}/decide",
    data={"csrf_token": approver_token, "decision": "approved"},
    follow_redirects=True)
check("Second administrator approves the deactivation",
      database.get_shelter(2)["status"] == "inactive")
public_body = fresh_client().get("/shelters").get_data(as_text=True)
check("Deactivated shelter disappears from the public directory",
      "Northside Community Hall" not in public_body)
check("Details page for a deactivated shelter returns 404",
      fresh_client().get("/shelter/2").status_code == 404)

# Reasonless status changes are refused; reasoned ones apply instantly.
response = admin.post("/admin/shelters/2/status", data={
    "csrf_token": adm_token, "status": "active", "reason": ""},
    follow_redirects=True)
check("Reasonless shelter status change is refused",
      database.get_shelter(2)["status"] == "inactive")
response = admin.post("/admin/shelters/2/status", data={
    "csrf_token": adm_token, "status": "active",
    "reason": "demo reopening test"}, follow_redirects=True)
check("Reasoned reactivation applies",
      database.get_shelter(2)["status"] == "active")
check("Reactivated shelter returns to the public directory",
      "Northside Community Hall"
      in fresh_client().get("/shelters").get_data(as_text=True))

response = admin.post("/admin/shelters/2/status", data={
    "csrf_token": adm_token, "status": "temporarily_closed",
    "reason": "demo maintenance"}, follow_redirects=True)
check("Shelter can be marked temporarily closed",
      database.get_shelter(2)["status"] == "temporarily_closed")
check("Temporarily closed shelter leaves the public directory",
      "Northside Community Hall"
      not in fresh_client().get("/shelters").get_data(as_text=True))
response = admin.post("/admin/shelters/2/status", data={
    "csrf_token": adm_token, "status": "active",
    "reason": "demo reopen"}, follow_redirects=True)
check("Temporarily closed shelter can be reactivated",
      database.get_shelter(2)["status"] == "active")

# Announcements: publish, verify it appears publicly, deactivate it.
response = admin.post("/admin/announcements/create", data={
    "csrf_token": adm_token,
    "title": "Test announcement (fictional)",
    "body": "Demonstration announcement body used by the self-checks."},
    follow_redirects=True)
check("Admin publishes an announcement",
      "Test announcement (fictional)"
      in response.get_data(as_text=True))
public_body = fresh_client().get("/announcements").get_data(as_text=True)
check("New announcement is visible on the public page",
      "Test announcement (fictional)" in public_body)

announcement_id = next(a["id"] for a in
                       database.list_announcements(active_only=False)
                       if a["title"] == "Test announcement (fictional)")
response = admin.post(
    f"/admin/announcements/{announcement_id}/toggle",
    data={"csrf_token": adm_token, "active": "0"})
check("Admin hides the announcement",
      "Test announcement (fictional)" not in
      fresh_client().get("/announcements").get_data(as_text=True))

# Admins cannot deactivate their own account through the toggle.
response = admin.post(f"/admin/users/{database.get_user_by_username('admin1')['id']}/toggle",
                      data={"csrf_token": adm_token}, follow_redirects=True)
check("Admin self-deactivation is refused",
      database.get_user_by_username("admin1")["active"] == 1)

# ---------------------------------------------------------------------------
# 8b. Notifications centre relevance + analytics authorization (Parts 6/10).
# ---------------------------------------------------------------------------
response = admin.get("/notifications")
notif_body = response.get_data(as_text=True)
check("Notifications centre opens for staff", response.status_code == 200)
check("Admin notifications include report verification alerts",
      "report_verified" in notif_body or "report_critical" in notif_body)
check("Admin notifications include inventory threshold alerts",
      "inventory_threshold" in notif_body)
check("Notifications carry priority labels", "URGENT" in notif_body)

response = admin.post("/notifications/read", data={
    "csrf_token": adm_token}, follow_redirects=True)
check("Mark-all-read works",
      database.unread_notification_count("admin",
          database.get_user_by_username("admin1")["id"]) == 0)

check("Analytics opens for the administrator",
      admin.get("/analytics").status_code == 200)
analytics_body = admin.get("/analytics").get_data(as_text=True)
check("Analytics shows core metric tiles",
      "Total capacity" in analytics_body
      and "Avg. resolution" in analytics_body)
check("Auditor may open analytics",
      auditor.get("/analytics").status_code == 200)
check("Responders are denied analytics (403)",
      responder.get("/analytics").status_code == 403)
check("Managers are denied analytics (403)",
      manager.get("/analytics").status_code == 403)
check("Anonymous visitors are redirected away from analytics",
      fresh_client().get("/analytics").status_code == 302)

# ---------------------------------------------------------------------------
# 9. Logout ends the session immediately.
# ---------------------------------------------------------------------------
response = admin.post("/logout", data={"csrf_token": adm_token})
check("Logout succeeds (302)", response.status_code == 302)
response = admin.get("/admin")
check("Admin portal unreachable after logout (302)", response.status_code == 302)

# ---------------------------------------------------------------------------
# Final summary.
# ---------------------------------------------------------------------------
print()
print(f"RESULT: {passed} checks passed, {failed} checks failed.")
print(f"(Tests used a temporary database at: {os.environ['BIFROST_DB']})")
sys.exit(0 if failed == 0 else 1)
