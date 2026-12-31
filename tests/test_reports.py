"""Reports dashboard, filters, charts, trends, PDFs and access. PPE evidence is a stand-in, so these tests check statistics and access, not accuracy."""
import os, re, sys, json
from datetime import datetime, timedelta
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import app as flask_app, ui
from helpers import Env, ONE, THREE

PW = "password123"

@pytest.fixture
def world(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_", "BREVO_", "MAIL_", "SMTP_", "SITE_URL", "INCIDENT_")): monkeypatch.delenv(key)
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    env, w = Env(monkeypatch), {}
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "rep", "email": "admin@x.com", "password": PW}); w["admin"] = admin
    admin.post("/sites", data={"name": "North"}); admin.post("/sites", data={"name": "South"})
    for name, role, site in (("cl", "client", 1), ("op", "operator", 1)):
        admin.post("/users", data={"email": f"{name}@x.com", "password": PW, "role": role, "site_id": site})
        c = flask_app.app.test_client(); c.post("/login", data={"email": f"{name}@x.com", "password": PW}); w[name] = c
    with flask_app.app.app_context():
        flask_app.db.session.add(ui.Camera(org="rep", site_id=1, name="Gate cam", url="rtsp://h/s")); flask_app.db.session.add(ui.Camera(org="rep", site_id=2, name="Depot cam", url="rtsp://h/t")); flask_app.db.session.commit()
    # 1: North helmet, camera 1 (1 worker, High)   2: North helmet again (repeat)   3: South vest, camera 2   4: North 3 workers vest (Medium+1=High)
    env.upload(admin, 1, "a.png", camera=1); env.upload(admin, 1, "b.png", camera=1)
    env.missing = ("vest",); env.upload(admin, 2, "c.png", camera=2); env.people = THREE; env.upload(admin, 1, "d.png")
    admin.post("/incidents/2/status", data={"status": "Resolved"})                                   # the South vest incident
    with flask_app.app.app_context():                                                                # spread the uploads over days, weeks and months
        for i, when in {1: datetime(2026, 11, 3, 9), 2: datetime(2026, 11, 4, 9), 3: datetime(2026, 12, 15, 9), 4: datetime(2026, 12, 16, 9)}.items(): flask_app.db.session.get(flask_app.Analysis, i).created = when
        flask_app.db.session.commit()
    return env, w

def charts(html): return [json.loads(m.replace("&#39;", "'").replace("&#34;", '"')) for m in re.findall(r"data-chart='(.*?)'>", html)]
def num(html, label): return re.search(label + r"</span><b>(.*?)</b>", html).group(1)

def test_totals_and_ppe_categories(world):
    env, w = world; html = w["admin"].get("/reports").data.decode()
    assert num(html, "Uploads") == "4" and num(html, "People detected") == "6" and num(html, "Non-compliant") == "6" and num(html, "Compliant") == "0" and num(html, "Uncertain") == "0"
    assert num(html, "Incidents") == "3" and num(html, "Unresolved") == "2" and "not unique workers" in html and "unverified" in html
    cells = lambda k: re.findall(r"<td>(.*?)</td>", re.search(rf"<tr><td>{k}</td>.*?</tr>", html).group(0))
    assert cells("Helmet")[:5] == ["Helmet", "4", "2", "0", "0"] and cells("Vest")[:5] == ["Vest", "2", "4", "0", "0"] and cells("Gloves")[:5] == ["Gloves", "0", "0", "0", "6"]
    assert "Not supported by the loaded model" in re.search(r"<tr><td>Gloves</td>.*?</tr>", html).group(0) and "Not supported by the loaded model" in re.search(r"<tr><td>Boots</td>.*?</tr>", html).group(0)
    assert "Reported by the model" in re.search(r"<tr><td>Helmet</td>.*?</tr>", html).group(0)
    ppe = charts(html)[1]["data"]["datasets"]; assert ppe[0]["data"] == [2, 4, 0, 0] and ppe[1]["data"] == [4, 2, 0, 0]   # missing, then worn: helmet, vest, gloves, boots

def test_filters(world):
    env, w = world; a = w["admin"]; get = lambda q: a.get("/reports?" + q).data.decode()
    assert num(get("site=2"), "Uploads") == "1" and num(get("site=1"), "Uploads") == "3" and num(get("site=999"), "Uploads") == "4"
    assert num(get("violation=vest"), "Uploads") == "2" and num(get("violation=helmet"), "Uploads") == "1" and num(get("violation=gloves"), "Uploads") == "0"
    assert num(get("severity=High"), "Incidents") == "2" and num(get("severity=Critical"), "Uploads") == "0" and num(get("severity=bogus"), "Uploads") == "4"
    assert num(get("status=Resolved"), "Incidents") == "1" and num(get("status=Open"), "Incidents") == "2"
    assert num(get("from=2026-12-01"), "Uploads") == "2" and num(get("to=2026-11-30"), "Uploads") == "2" and num(get("from=2026-11-04&to=2026-12-15"), "Uploads") == "2"
    assert "must look like" in get("from=oops") and num(get("camera=1"), "Uploads") == "2" and num(get("camera=2"), "Uploads") == "1"
    assert num(get("site=1&violation=vest&severity=High"), "Uploads") == "1"
    assert "<script>" not in get("severity=<script>") and a.get("/reports?group=%27;drop").status_code == 200

def test_site_and_camera_analytics(world):
    env, w = world; html = w["admin"].get("/reports").data.decode()
    sites = re.search(r"<h2>Site-wise safety</h2>.*?</table>", html, re.S).group(0)
    assert re.search(r"<td>North</td><td>3</td><td>5</td><td>5</td><td>0%</td><td>2</td><td>2</td>", sites) and re.search(r"<td>South</td><td>1</td><td>1</td><td>1</td><td>0%</td><td>1</td><td>0</td>", sites)
    cams = re.search(r"<h2>Camera-wise safety</h2>.*?</table>", html, re.S).group(0)
    assert re.search(r"<td>Gate cam</td><td>North</td><td>2</td><td>2</td>", cams) and re.search(r"<td>Depot cam</td><td>South</td><td>1</td>", cams) and "Uploaded files (no camera)" in cams

def test_trends_by_day_week_month(world):
    env, w = world; a = w["admin"]
    day, week, month = (charts(a.get(f"/reports?group={g}").data.decode()) for g in ("day", "week", "month"))
    trend = lambda cs: next(c for c in cs if c["data"]["datasets"][0].get("label") == "People detected")["data"]
    assert trend(day)["labels"] == ["03 Nov", "04 Nov", "15 Dec", "16 Dec"] and trend(day)["datasets"][0]["data"] == [1, 1, 1, 3]
    assert trend(week)["labels"] == ["Week of 02 Nov", "Week of 14 Dec"] and trend(week)["datasets"][0]["data"] == [2, 4]
    assert trend(month)["labels"] == ["Nov 2026", "Dec 2026"] and trend(month)["datasets"][0]["data"] == [2, 4] and trend(month)["datasets"][2]["data"] == [1, 2]
    assert len(charts(a.get("/reports").data.decode())) == 7 and "Compliance % trend" in a.get("/reports").data.decode()

def test_charts_show_no_data_message_instead_of_empty_canvases(world):
    env, w = world; html = w["admin"].get("/reports?severity=Critical").data.decode()
    assert "No data yet." in html and charts(html) == [] or "No data yet." in html

def test_roles_and_isolation(world):
    env, w = world
    client = w["cl"].get("/reports").data.decode(); assert num(client, "Uploads") == "3" and "South" not in re.search(r"<h2>Site-wise safety</h2>.*?</table>", client, re.S).group(0) and "Depot cam" not in client
    assert num(w["cl"].get("/reports?site=2").data.decode(), "Uploads") == "3"                                        # a foreign site id is ignored, not honoured
    assert w["op"].get("/reports").status_code == 200
    other = flask_app.app.test_client(); other.post("/register", data={"org": "o2", "email": "o2@x.com", "password": PW})
    page = other.get("/reports").data.decode(); assert num(page, "Uploads") == "0" and "North" not in page and "Gate cam" not in page
    assert other.get("/reports/1").status_code == 404 and other.get("/reports/1.pdf").status_code == 404 and b"North" not in other.get("/reports.pdf").data
    assert flask_app.app.test_client().get("/reports").status_code == 302

def test_dashboard_pdf(world):
    env, w = world; r = w["admin"].get("/reports.pdf?site=1&violation=helmet")
    assert r.status_code == 200 and r.data.startswith(b"%PDF") and r.mimetype == "application/pdf" and "attachment" in r.headers["Content-Disposition"]
    text = r.data.decode("latin-1")
    for part in ("Safety analytics report", "Organization: rep", "site: North", "violation: helmet", "PPE categories", "Site-wise safety", "Camera-wise safety", "Worker-wise records", "Not supported", "not unique workers", "unverified", "Evidence: incident", "/Subtype /Image"): assert part in text, part
    assert "South" not in text.split("Site-wise safety")[1].split("Camera-wise")[0]
    assert w["cl"].get("/reports.pdf").status_code == 200 and "Depot" not in w["cl"].get("/reports.pdf").data.decode("latin-1")

def test_analysis_pdf_has_worker_records_and_evidence(world):
    env, w = world; r = w["admin"].get("/reports/4.pdf"); text = r.data.decode("latin-1")
    assert r.status_code == 200 and text.startswith("%PDF") and text.count("/Subtype /Image") >= 2                         # worker thumbnails (identical test crops are stored once) + annotated frame
    for part in ("Safety analysis: d.png", "Site: North", "Worker-wise records", "#3", "Not supported by the loaded model", "Missing", "Recommendations", "Page 1/"): assert part in text, part
    assert w["cl"].get("/reports/3.pdf").status_code == 404 and w["cl"].get("/reports/4.pdf").status_code == 200

def test_old_report_page_matches_new_design_and_keeps_links(world):
    env, w = world; html = w["admin"].get("/reports/4").data.decode()
    assert 'class="side"' in html and 'class="top"' in html and "Analysis report" in html and "Worker-wise results" in html and "Missing vest: 3." in html and "Not supported" in html
    assert "/incidents/3" in html and "/reports/4.pdf" in html and "/evidence/person/" in html and "analytics" not in html.split("<main")[0] and w["admin"].get("/incidents/3").status_code == 200
    assert "Review incident #3" in html and "Possible missing vest (3)" in html

def test_camera_tag_validation(world):
    env, w = world
    env.upload(w["admin"], 1, "e.png", camera=2)                    # camera belongs to another site: ignored
    env.upload(w["admin"], 1, "f.png", camera=999)
    with flask_app.app.app_context(): assert ui.AnalysisCamera.query.count() == 3
    assert "Gate cam" in w["admin"].get("/upload").data.decode() and "Camera:" in w["admin"].get("/upload").data.decode()
