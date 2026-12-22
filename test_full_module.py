"""
BIFROST - test_full_module.py
=============================

Self-checks for the later project parts: shelter details and availability
states (Part 3), inventory thresholds/history/restricted stock (Part 4),
report statuses, uploads and overdue targets (Part 5), notifications
(Part 6), audit filters and approvals (Part 7), accessibility fields and
bilingual support (Parts 8-9), analytics figures (Part 10) and error pages
(Part 12).

Run from the project folder:

    D:\\BIFROST\\.venv\\Scripts\\python.exe test_full_module.py

Uses a throwaway database; shelters.db is never touched.
"""

import io
import os
import re
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

_TEST_DIR = tempfile.mkdtemp(prefix="bifrost_full_test_")
os.environ["BIFROST_DB"] = os.path.join(_TEST_DIR, "test_shelters.db")
os.environ["BIFROST_UPLOADS"] = os.path.join(_TEST_DIR, "uploads")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database   # noqa: E402
import security   # noqa: E402
from app import app  # noqa: E402

PASSWORD = "fulltest123"

database.create_user("boss", security.hash_password(PASSWORD), "admin")
database.create_user("boss2", security.hash_password(PASSWORD), "admin")
database.create_user("mgrA", security.hash_password(PASSWORD), "manager")
database.create_user("respA", security.hash_password(PASSWORD), "responder")
database.create_user("audA", security.hash_password(PASSWORD), "auditor")
database.assign_manager(
    database.get_user_by_username("mgrA")["id"], 1)

client = app.test_client()
passed = 0
failed = 0
TOKENS = {}


def check(label, condition):
    global passed, failed
    if condition:
        passed += 1
        print(f"PASS: {label}")
    else:
        failed += 1
        print(f"FAIL: {label}")


def csrf_from(html):
    match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', html)
    return match.group(1) if match else ""


def login(username):
    new_client = app.test_client()
    token = csrf_from(new_client.get("/login").get_data(as_text=True))
    new_client.post("/login", data={
        "username": username, "password": PASSWORD,
        "csrf_token": token})
    TOKENS[username] = csrf_from(
        new_client.get("/report-shortage").get_data(as_text=True))
    return new_client


def public_report(description="Full-suite demonstration report body.",
                  category="food_packets", urgency="low", photo=None,
                  filename="photo.png"):
    """Paced public report submission through a fresh anonymous session."""
    pub = app.test_client()
    token = csrf_from(pub.get("/report-shortage").get_data(as_text=True))
    time.sleep(2.1)
    data = {
        "csrf_token": token, "shelter_id": "1",
        "category": category, "urgency": urgency,
        "description": description,
    }
    if photo is not None:
        data["photo"] = (io.BytesIO(photo), filename)
    return pub.post("/report-shortage", data=data,
                    content_type="multipart/form-data",
                    follow_redirects=True)


admin = login("boss")
admin2 = login("boss2")
manager = login("mgrA")
responder = login("respA")
auditor = login("audA")
pub_anon = app.test_client()

# ---------------------------------------------------------------------------
# Part 3 - shelter details: ID, occupancy, contact, coordinates, states.
# ---------------------------------------------------------------------------
body = pub_anon.get("/shelter/1").get_data(as_text=True)
check("Details page shows the shelter ID", "Shelter ID" in body)
check("Details page shows current occupancy", "Current occupancy" in body)
check("Details page shows the public contact", "555-0101" in body)
check("Details page shows coordinates", "52.955" in body)
check("Details page lists accessibility facilities", "Accessible toilets" in body)
check("Details page marks an open shelter OPEN", ">OPEN<" in body)

full_body = pub_anon.get("/shelter/3").get_data(as_text=True)
check("Details page marks the FULL demo shelter", ">FULL<" in full_body)

# Limited capacity: drop shelter 2 to 20/120 free (below the 25% line).
admin.post("/shelters/2/edit", data={
    "csrf_token": TOKENS["boss"], "name": database.get_shelter(2)["name"],
    "address": database.get_shelter(2)["address"],
    "total_capacity": "120", "available_spaces": "20",
    "facilities": database.get_shelter(2)["facilities"] or "",
    "accessibility": database.get_shelter(2)["accessibility"] or "",
    "reason": "limited-state check"})
body = pub_anon.get("/shelter/2").get_data(as_text=True)
check("Details page marks limited availability", ">LIMITED<" in body)

closed = pub_anon.get("/shelter/3").status_code
check("FULL shelter still has a public details page", closed == 200)

# ---------------------------------------------------------------------------
# Part 4 - inventory statuses, thresholds, history and public labels.
# ---------------------------------------------------------------------------
body = pub_anon.get("/shelter/1").get_data(as_text=True)
check("Public details show general resource statuses", "Sufficient" in body)
check("Public details never expose stock quantities",
      "800 litres" not in body and "400 packets" not in body)
check("Restricted medical stock is hidden from the public",
      "Medicines &amp; medical supplies" not in body
      and "Medicines & medical supplies" not in body)

mgr_token = TOKENS["mgrA"]
response = manager.post("/manager/shelters/1/inventory", data={
    "csrf_token": mgr_token, "category": "beds",
    "unit": "beds", "quantity": "25", "min_required": "40",
    "notes": "wards rearranged"}, follow_redirects=True)
body = response.get_data(as_text=True)
check("Manager can lower a stocked resource", "Inventory updated." in body)
bed_row = next(r for r in database.list_inventory(1)
               if r["category"] == "beds")
check("Below-minimum quantity is stored exactly", bed_row["quantity"] == 25)
check("Below-minimum resource is flagged LOW",
      ">LOW<" in body and ">CRITICAL<" not in body)

response = manager.post("/manager/shelters/1/inventory", data={
    "csrf_token": mgr_token, "category": "beds",
    "unit": "beds", "quantity": "0", "min_required": "40"},
    follow_redirects=True)
body = response.get_data(as_text=True)
check("Zero quantity is flagged UNAVAILABLE", ">UNAVAILABLE<" in body)
check("Critical threshold notification raised for admins",
      any(n["category"] == "inventory_threshold"
          for n in database.list_notifications(
              "admin", database.get_user_by_username("boss")["id"])))
check("Responder also received the threshold alert",
      any(n["category"] == "inventory_threshold"
          for n in database.list_notifications(
              "responder", database.get_user_by_username("respA")["id"])))

history = database.list_inventory_history(1, limit=20)
check("Inventory history keeps both the old and new quantity",
      any(h["category"] == "beds" and h["old_quantity"] == 25
          and h["new_quantity"] == 0 for h in history))
check("History records who changed the stock",
      any(h["changed_by"] == "mgrA" for h in history))

audit_rows = database.list_audit(action="inventory")
check("Audit log captures previous and new quantity",
      any(r["previous_value"] == "25" and r["new_value"] == "0"
          for r in audit_rows))

bad = manager.post("/manager/shelters/1/inventory", data={
    "csrf_token": mgr_token, "category": "beds",
    "unit": "beds", "quantity": "-4", "min_required": "40"},
    follow_redirects=True)
check("Negative inventory quantities are refused",
      "cannot be negative" in bad.get_data(as_text=True))
bad = manager.post("/manager/shelters/1/inventory", data={
    "csrf_token": mgr_token, "category": "beds",
    "unit": "beds", "quantity": "abc", "min_required": "40"},
    follow_redirects=True)
check("Non-numeric inventory quantities are refused",
      "whole numbers" in bad.get_data(as_text=True))

# ---------------------------------------------------------------------------
# Part 5 - report statuses, uploads and overdue targets.
# ---------------------------------------------------------------------------
response = public_report(description="Beds exhausted at entrance hall.")
check("Public report accepted", response.status_code == 200)
report = database.list_reports()[0]
check("New report starts in 'submitted'", report["status"] == "submitted")
check("Report stores its resource category",
      report["category"] == "food_packets")

# Upload handling: valid tiny PNG, wrong extension, wrong content.
png_bytes = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
response = public_report(
    description="Photo evidence attached for beds.",
    photo=png_bytes, filename="evidence.png")
check("Valid PNG upload accepted", response.status_code == 200)
report = database.list_reports()[0]
check("Stored report references the uploaded photo",
      bool(report["photo_filename"]))
resp_body = responder.get("/responder").get_data(as_text=True)
check("Responder portal links the evidence photo",
      "view evidence photo" in resp_body)
photo_url = "/uploads/" + report["photo_filename"]
check("Responder can fetch the evidence photo",
      responder.get(photo_url).status_code == 200)
check("Auditor can fetch the evidence photo",
      auditor.get(photo_url).status_code == 200)
check("Manager cannot fetch evidence photos (403)",
      manager.get(photo_url).status_code == 403)
check("Anonymous visitors cannot fetch evidence photos (403)",
      pub_anon.get(photo_url).status_code == 403)

response = public_report(
    description="Bad extension upload attempt.",
    photo=b"not an image", filename="notes.txt")
check("Non-image upload extension refused",
      "Photos must be PNG, JPG or WEBP" in response.get_data(as_text=True))
response = public_report(
    description="Fake content upload attempt.",
    photo=b"plain text bytes", filename="fake.png")
check("Disguised non-image upload refused",
      "Photos must be PNG, JPG or WEBP" in response.get_data(as_text=True))

# Full workflow through every status.
resp_token = TOKENS["respA"]
rid = report["id"]
for action, extra in (("review", {}), ("verify", {}), ("start", {}),
                      ("resolve", {"outcome": "Beds restocked from depot."})):
    responder.post(f"/responder/reports/{rid}/action",
                   data={"csrf_token": resp_token, "action": action,
                         **extra})
report = database.get_report(rid)
check("Report walks through the full workflow",
      report["status"] == "resolved"
      and report["outcome"] == "Beds restocked from depot.")
check("Workflow timestamps recorded",
      bool(report["verified_at"]) and bool(report["resolved_at"]))

# Escalation of a critical report.
response = public_report(
    description="Critical drinking water failure reported.",
        category="drinking_water", urgency="critical")
critical_report = database.list_reports()[0]
responder.post(f"/responder/reports/{critical_report['id']}/action",
              data={"csrf_token": resp_token, "action": "verify"})
response = responder.post(
    f"/responder/reports/{critical_report['id']}/action",
    data={"csrf_token": resp_token, "action": "escalate"},
    follow_redirects=True)
check("Escalation recorded on the report",
      database.get_report(critical_report["id"])["escalated"] == 1)
check("Escalation raises an urgent admin notification",
      any(n["category"] == "report_escalated"
          for n in database.list_notifications(
              "admin", database.get_user_by_username("boss")["id"])))

# Overdue target: age the unresolved critical report, reload the portal.
with database.get_connection() as conn:
    old = (datetime.now(timezone.utc) - timedelta(hours=30)).strftime(
        "%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE reports SET created_at = ? WHERE id = ?",
                 (old, critical_report["id"]))
resp_body = responder.get("/responder").get_data(as_text=True)
check("Overdue urgent reports are surfaced in the portal",
      "past the response target" in resp_body)
check("Overdue alert lands in responder notifications",
      any(n["category"] == "report_overdue"
          for n in database.list_notifications(
              "responder", database.get_user_by_username("respA")["id"])))

# Assignment targets a manager and notifies that user directly.
responder.post(f"/responder/reports/{rid}/action", data={
    "csrf_token": resp_token, "action": "assign",
    "assigned_to": str(database.get_user_by_username("mgrA")["id"])})
mgr_notifs = database.list_notifications(
    "manager", database.get_user_by_username("mgrA")["id"])
check("Assigned manager receives a personal notification",
      any(n["user_id"] == database.get_user_by_username("mgrA")["id"]
          and n["category"] == "report_assigned" for n in mgr_notifs))

# ---------------------------------------------------------------------------
# Part 7 - audit filters and approvals records for auditors.
# ---------------------------------------------------------------------------
aud_body = auditor.get(
    "/auditor?action=inventory&user=mgrA").get_data(as_text=True)
check("Audit filters narrow by action and user",
      "inventory updated" in aud_body)
aud_body = auditor.get(
    "/auditor?user=nonexistent-user").get_data(as_text=True)
check("Audit filters can return zero rows cleanly",
      "No audit entries match" in aud_body)
check("Auditor page shows approval records section",
      "Approval records" in auditor.get("/auditor").get_data(as_text=True))
check("Auditor page shows inventory history section",
      "Inventory history" in auditor.get("/auditor").get_data(as_text=True))

# ---------------------------------------------------------------------------
# Parts 8-9 - accessibility data, emergency page, bilingual switching.
# ---------------------------------------------------------------------------
adm_token = TOKENS["boss"]
response = admin.post("/admin/shelters/create", data={
    "csrf_token": adm_token,
    "name": "Full-suite Accessible Shelter (fictional)",
    "address": "7 Access Way, Sampletown",
    "total_capacity": "40", "available_spaces": "40",
    "latitude": "52.9500", "longitude": "-1.1000",
    "facilities": "Water, Food",
    "accessibility": "Hearing loop",
    "contact_public": "public line 555-0999",
    "acc_wheelchair": "1", "acc_toilet": "1", "acc_medical": "1",
    "acc_family": "1", "acc_water": "1", "acc_assistance": "1",
    "reason": "full-suite check"},
    follow_redirects=True)
new_shelter = database.get_all_shelters()[-1]
check("Admin add form stores accessibility flags",
      all(new_shelter[f"acc_{flag}"] == 1 for flag in
          ("wheelchair", "toilet", "medical", "family", "water",
           "assistance")))
body = pub_anon.get(
    f"/shelter/{new_shelter['id']}").get_data(as_text=True)
check("New shelter's details page shows accessibility ticks",
      body.count("✓") >= 6)

check("Emergency information page is public",
      pub_anon.get("/emergency-info").status_code == 200)

# Bilingual announcements: publish one, then read both languages.
response = admin.post("/admin/announcements/create", data={
    "csrf_token": adm_token,
    "title": "Full-suite English announcement",
    "body": "English body used by the bilingual self-check.",
    "title_hi": "पूर्ण-सूट हिन्दी घोषणा",
    "body_hi": "हिन्दी पाठ।"},
    follow_redirects=True)
pub = app.test_client()
en_body = pub.get("/announcements").get_data(as_text=True)
check("English announcement visible by default",
      "Full-suite English announcement" in en_body)
pub.get("/set-lang?lang=hi")
hi_body = pub.get("/announcements").get_data(as_text=True)
check("Hindi announcement shown when Hindi is selected",
      "पूर्ण-सूट हिन्दी घोषणा" in hi_body)
check("Navigation switches to Hindi",
      "आश्रय खोजें" in pub.get("/shelters").get_data(as_text=True))
pub.get("/set-lang?lang=en")
check("Switching back to English restores labels",
      "Find a shelter" in pub.get("/shelters").get_data(as_text=True))
hi_client = app.test_client()
hi_client.get("/set-lang?lang=hi")
hi_token = csrf_from(
    hi_client.get("/report-shortage").get_data(as_text=True))
time.sleep(2.1)
response = hi_client.post("/report-shortage", data={
    "csrf_token": hi_token, "shelter_id": "1",
    "category": "food_packets", "urgency": "low",
    "description": "short"}, follow_redirects=True)
check("Hindi report validation message appears in Hindi",
      "कम से कम 10 अक्षरों" in response.get_data(as_text=True))

# ---------------------------------------------------------------------------
# Part 10 - analytics figures derived from real rows.
# ---------------------------------------------------------------------------
analytics_body = admin.get("/analytics").get_data(as_text=True)
check("Analytics lists tracked resource rows",
      "Tracked resource rows" in analytics_body)
check("Analytics reports critical shortages",
      "Critical resource shortages" in analytics_body)
beds_row = next(r for r in database.all_inventory_rows()
                if r["shelter_id"] == 1 and r["category"] == "beds")
check("Analytics sees the zeroed beds row", beds_row["quantity"] == 0)
filtered = admin.get(
    "/analytics?category=beds&shelter=1").get_data(as_text=True)
check("Analytics filters accept shelter + resource",
      "Critical shortages" in filtered)
avg_present = "Avg. resolution" in analytics_body
check("Analytics shows the average-resolution tile", avg_present)

# ---------------------------------------------------------------------------
# Part 12 - error pages and preserved landing page.
# ---------------------------------------------------------------------------
check("404 page renders for unknown shelter",
      "Page not found" in pub_anon.get("/shelter/999999").get_data(as_text=True))
check("Analytics redirects anonymous visitors (never a 403 leak)",
      pub_anon.get("/analytics").status_code == 302)
home_body = pub_anon.get("/").get_data(as_text=True)
check("Landing page preserved", "Safer routes" in home_body)
check("500 template exists for the error handler",
      os.path.exists(os.path.join(
          os.path.dirname(os.path.abspath(__file__)),
          "templates", "500.html")))

print()
print(f"RESULT: {passed} checks passed, {failed} checks failed.")
print(f"(Tests used a temporary database at: {os.environ['BIFROST_DB']})")
sys.exit(0 if failed == 0 else 1)
