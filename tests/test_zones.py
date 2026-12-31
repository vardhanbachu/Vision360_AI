"""Restricted zones, hazard status and duplicate suppression. Person detections and PPE evidence are stand-ins for the models,
so these tests check the zone rule, alerts, permissions and evidence, not detection accuracy."""
import io, json, os, sys, urllib.error
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2, numpy as np, pytest
import app as flask_app, cameras, hazards, incidents, ui, zones
from helpers import Env, ONE, THREE, png

PW = "password123"
LEFT = [[0.1, 0.6], [0.4, 0.6], [0.4, 0.95], [0.1, 0.95]]        # contains the first person's feet (0.25, 0.75)
RIGHT = [[0.7, 0.6], [0.95, 0.6], [0.95, 0.95], [0.7, 0.95]]     # contains the third person's feet (0.825, 0.75)
CONCAVE = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.5, 0.3], [0.0, 1.0]]

@pytest.fixture
def world(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_", "BREVO_", "MAIL_", "SMTP_", "SITE_URL", "INCIDENT_", "CAMERA_")): monkeypatch.delenv(key)
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    env, w = Env(monkeypatch), {}; env.missing = ()
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "zn", "email": "admin@x.com", "password": PW}); w["admin"] = admin
    admin.post("/sites", data={"name": "North"}); admin.post("/sites", data={"name": "South"})
    for name, role, site in (("mgr", "manager", 1), ("mgr_south", "manager", 2), ("safe", "safety", 1), ("op", "operator", 1), ("cl", "client", 1), ("cl_south", "client", 2)):
        admin.post("/users", data={"email": f"{name}@x.com", "password": PW, "role": role, "site_id": site})
        c = flask_app.app.test_client(); c.post("/login", data={"email": f"{name}@x.com", "password": PW}); w[name] = c
    with flask_app.app.app_context():
        ids = {u.email.split("@")[0]: u.id for u in flask_app.User.query}
        for name, site, cam in (("Gate", 1, 1), ("Yard", 1, 2), ("Depot", 2, 3)): flask_app.db.session.add(ui.Camera(org="zn", site_id=site, name=name, url="rtsp://h/s"))
        flask_app.db.session.commit()
    admin.post("/users/assign", data={"user_id": ids["mgr"], "site_id": 1}); admin.post("/users/assign", data={"user_id": ids["mgr_south"], "site_id": 2})
    w["ids"] = ids
    return env, w

def make_zone(client, name="Crane area", site=1, camera="", severity="High", polygon=LEFT):
    return client.post("/zones/save", data={"name": name, "site_id": site, "camera_id": camera, "severity": severity, "polygon": json.dumps(polygon)}, follow_redirects=False)
def zone_incidents():
    with flask_app.app.app_context(): return [(i.id, i.title, i.severity, db_info(i.id)) for i in flask_app.Incident.query.order_by(flask_app.Incident.id)]
def db_info(i): return flask_app.db.session.get(incidents.IncidentInfo, i)
def notes(email):
    with flask_app.app.app_context():
        u = flask_app.User.query.filter_by(email=email).one(); return [(n.message, n.email_status) for n in flask_app.Notification.query.filter_by(user_id=u.id)]

# ---------- geometry ----------
@pytest.mark.parametrize("poly, point, expected", [(LEFT, (0.25, 0.75), True), (LEFT, (0.5, 0.75), False), (LEFT, (0.25, 0.3), False), (CONCAVE, (0.5, 0.1), True), (CONCAVE, (0.5, 0.9), False), (CONCAVE, (0.03, 0.9), True), (CONCAVE, (0.1, 0.9), False)])
def test_point_in_polygon(poly, point, expected): assert zones.inside(poly, *point) is expected

@pytest.mark.parametrize("text, message", [("not json", "could not be read"), (json.dumps([[0, 0], [1, 1]]), "between 3 and 50"), (json.dumps([[0, 0], [1, 0], [2, 1]]), "inside the frame"),
    (json.dumps([[0, 0], [0.5, 0.5], [1, 1]]), "no area"), (json.dumps([[0.1, 0.1], [0.1001, 0.1], [0.1, 0.1001]]), "too small"), ('[["a", 1], [0, 0], [1, 1]]', "could not be read"),
    (json.dumps([[0, 0]] * 60), "between 3 and 50"), ('[[NaN, 0], [1, 0], [1, 1]]', "inside the frame"), (None, "could not be read")])
def test_invalid_polygons_are_rejected(text, message):
    with pytest.raises(ValueError, match=message): zones.parse_polygon(text)
def test_valid_polygon_is_accepted(): assert zones.parse_polygon(json.dumps(LEFT)) == LEFT

# ---------- creation, editing, permissions ----------
def test_admin_and_manager_can_create_edit_and_disable_zones(world):
    env, w = world
    assert make_zone(w["admin"]).status_code == 302 and make_zone(w["mgr"], "Pit edge", severity="Critical", polygon=RIGHT).status_code == 302
    with flask_app.app.app_context():
        z = flask_app.db.session.get(zones.Zone, 2); assert (z.name, z.severity, z.site_id, z.camera_id, json.loads(z.polygon), z.updated_by, z.enabled) == ("Pit edge", "Critical", 1, None, RIGHT, "mgr@x.com", True)
    w["mgr"].post("/zones/save", data={"id": 2, "name": "Pit edge (renamed)", "site_id": 1, "camera_id": 1, "severity": "Low", "polygon": json.dumps(LEFT)})
    with flask_app.app.app_context():
        z = flask_app.db.session.get(zones.Zone, 2); assert (z.name, z.severity, z.camera_id, json.loads(z.polygon)) == ("Pit edge (renamed)", "Low", 1, LEFT)
    assert "Pit edge (renamed)" in w["safe"].get("/zones").data.decode() and "Draw a new zone" not in w["safe"].get("/zones").data.decode() and "Draw a new zone" in w["admin"].get("/zones").data.decode()
    w["admin"].post("/zones/2/toggle")
    with flask_app.app.app_context(): assert flask_app.db.session.get(zones.Zone, 2).enabled is False
    assert "Disabled" in w["admin"].get("/zones").data.decode()

@pytest.mark.parametrize("data, message", [({"name": ""}, "Enter a zone name"), ({"severity": "Huge"}, "Choose a severity"), ({"site_id": 999}, "Choose one of your sites"), ({"polygon": "[]"}, "between 3 and 50")])
def test_invalid_zone_forms_are_refused_with_a_message(world, data, message):
    env, w = world; form = {"name": "Z", "site_id": 1, "camera_id": "", "severity": "High", "polygon": json.dumps(LEFT), **data}
    assert message in w["admin"].post("/zones/save", data=form, follow_redirects=True).data.decode()
    with flask_app.app.app_context(): assert zones.Zone.query.count() == 0

def test_permissions_and_site_isolation(world):
    env, w = world; make_zone(w["admin"], "North zone", site=1); make_zone(w["admin"], "South zone", site=2)
    for who in ("safe", "op", "cl", "cl_south"):
        assert w[who].post("/zones/save", data={"name": "x", "site_id": 1, "severity": "High", "polygon": json.dumps(LEFT)}).status_code == 403 and w[who].post("/zones/1/toggle").status_code == 403, who
        assert w[who].get("/zones/new").status_code == 403, who
    for who in ("op", "cl"): assert w[who].get("/zones").status_code == 403 and w[who].get("/zones/1").status_code == 403
    assert w["safe"].get("/zones/1").status_code == 200
    assert "South zone" not in w["mgr"].get("/zones").data.decode() and "North zone" in w["mgr"].get("/zones").data.decode()          # manager assigned to North only
    assert w["mgr"].get("/zones/2").status_code == 404 and w["mgr"].post("/zones/2/toggle").status_code == 404
    assert w["mgr"].post("/zones/save", data={"name": "x", "site_id": 2, "severity": "High", "polygon": json.dumps(LEFT)}, follow_redirects=True).data.decode().count("Choose one of your sites") == 1
    assert w["mgr"].post("/zones/save", data={"id": 2, "name": "hijack", "site_id": 1, "severity": "High", "polygon": json.dumps(LEFT)}).status_code == 404
    other = flask_app.app.test_client(); other.post("/register", data={"org": "o2", "email": "o2@x.com", "password": PW})
    assert other.get("/zones/1").status_code == 404 and "North zone" not in other.get("/zones").data.decode() and other.post("/zones/1/toggle").status_code == 404
    assert other.get("/zones/reference?site=1").status_code == 404
    make_zone(w["admin"], "Foreign camera", site=1, camera="3")                                                                        # camera of another site is ignored, not honoured
    with flask_app.app.app_context(): assert flask_app.db.session.get(zones.Zone, 3).camera_id is None

def test_zone_names_are_escaped_and_forms_need_csrf(world):
    env, w = world; make_zone(w["admin"], "<script>alert(1)</script>")
    html = w["admin"].get("/zones").data.decode() + w["admin"].get("/zones/1").data.decode()
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    flask_app.app.config["WTF_CSRF_ENABLED"] = True
    try: assert w["admin"].post("/zones/save", data={"name": "x"}).status_code == 400 and w["admin"].post("/zones/1/toggle").status_code == 400
    finally: flask_app.app.config["WTF_CSRF_ENABLED"] = False

def test_reference_image_is_a_real_analysis_image_or_missing(world):
    env, w = world; assert w["admin"].get("/zones/reference?site=1").status_code == 404
    env.upload(w["admin"]); r = w["admin"].get("/zones/reference?site=1"); assert r.status_code == 200 and r.mimetype == "image/jpeg" and r.data[:2] == b"\xff\xd8"
    assert w["mgr_south"].get("/zones/reference?site=1").status_code == 404 and w["admin"].get("/zones/reference?site=2").status_code == 404

# ---------- detection ----------
def test_person_inside_zone_creates_an_incident_with_evidence_and_details(world):
    env, w = world; make_zone(w["admin"], "Crane area", severity="High"); env.upload(w["admin"], name="plain.png"); env.upload(w["admin"], site=2, name="south.png")
    (iid, title, level, info), = [r for r in zone_incidents() if r[3].violation_type.startswith("restricted_zone")]
    assert title == "Restricted zone entry: Crane area (1)" and level == "High" and info.violation_type == "restricted_zone_1" and info.workers == "#1 (0.91)" and info.worker_count == 1
    page = w["admin"].get(f"/incidents/{iid}").data.decode()
    assert "Restricted-zone entry" in page and "Rule-based" in page and "plain.png" in page and "North" in page and "AI detection (unverified)" not in page
    evidence = w["admin"].get(f"/evidence/incident/{iid}"); assert evidence.mimetype == "image/jpeg"
    drawn = cv2.imdecode(np.frombuffer(evidence.data, np.uint8), 1); plain = cv2.imdecode(np.frombuffer(w["admin"].get("/evidence/analysis/1").data, np.uint8), 1)
    assert drawn.shape == plain.shape and np.abs(drawn.astype(int) - plain.astype(int)).sum() > 0 and drawn[int(0.75 * drawn.shape[0]), int(0.12 * drawn.shape[1]), 2] > plain[int(0.75 * plain.shape[0]), int(0.12 * plain.shape[1]), 2]   # red zone overlay
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 1                                                    # South upload: the zone belongs to North

@pytest.mark.parametrize("polygon, people, count", [(LEFT, ONE, 1), (LEFT, THREE, 1), (RIGHT, THREE, 1), (RIGHT, ONE, 0), ([[0.0, 0.0], [1.0, 0.0], [1.0, 0.5], [0.0, 0.5]], THREE, 0), ([[0, 0], [1, 0], [1, 1], [0, 1]], THREE, 3)])
def test_only_people_whose_feet_are_inside_are_counted(world, polygon, people, count):
    env, w = world; env.people = people; make_zone(w["admin"], polygon=polygon); env.upload(w["admin"])
    rows = zone_incidents(); assert len(rows) == (1 if count else 0) and (not rows or rows[0][1].endswith(f"({count})"))

def test_disabled_zone_and_unknown_results_create_nothing(world):
    env, w = world; make_zone(w["admin"]); w["admin"].post("/zones/1/toggle"); env.upload(w["admin"]); assert zone_incidents() == []
    env.people = []; w["admin"].post("/zones/1/toggle"); env.upload(w["admin"], name="empty.png"); assert zone_incidents() == []       # nobody detected: nothing invented

def test_camera_scoped_and_site_wide_zones(world):
    env, w = world; make_zone(w["admin"], "Gate only", camera="1"); make_zone(w["admin"], "Everywhere", polygon=LEFT)
    env.upload(w["admin"], name="untagged.png"); titles = [t for _, t, _, _ in zone_incidents()]; assert titles == ["Restricted zone entry: Everywhere (1)"]
    env.upload(w["admin"], name="gate.png", camera=1); assert sorted(t for _, t, _, _ in zone_incidents()) == ["Restricted zone entry: Everywhere (1)", "Restricted zone entry: Gate only (1)"]
    env.upload(w["admin"], name="yard.png", camera=2); assert len(zone_incidents()) == 2                                                  # Yard camera: no new zone, repeats only

def test_ppe_and_zone_incidents_are_separate_and_labelled(world):
    env, w = world; env.missing = ("helmet",); make_zone(w["admin"]); env.upload(w["admin"])
    kinds = sorted(r[3].violation_type for r in zone_incidents()); assert kinds == ["missing_helmet", "restricted_zone_1"]
    page = w["admin"].get("/incidents/1").data.decode(); assert "AI detection (unverified)" in page and "Rule-based" not in page

# ---------- alerts and duplicates ----------
def test_alerts_go_to_the_right_people_and_say_it_is_rule_based(world, monkeypatch):
    env, w = world; sent = []; monkeypatch.setenv("BREVO_API_KEY", "k"); monkeypatch.setenv("MAIL_FROM_EMAIL", "a@example.com"); monkeypatch.setenv("SITE_URL", "https://v360.example.com")
    class R:
        status = 201
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: sent.append(req) or R())                                   # mocked HTTP: no real email
    make_zone(w["admin"], "Crane area", severity="Critical"); env.upload(w["admin"], name="cam.png", camera=1)
    for who in ("admin", "mgr", "safe", "cl"): assert [m for m, _ in notes(f"{who}@x.com") if "Restricted zone entry" in m and m.startswith("[Critical] North")], who
    for who in ("mgr_south", "cl_south", "op"): assert not [m for m, _ in notes(f"{who}@x.com") if "Restricted" in m], who
    mail = next(json.loads(r.data) for r in sent if "cl@x.com" in r.data.decode() and "Restricted" in r.data.decode())
    for part in ("Site: North", "Restricted zone entry: Crane area (1)", "Severity: Critical", "rule-based zone check on AI person detections", "Restricted zone: Crane area", "cam.png", "https://v360.example.com/incidents/1", "#1 (0.91)"): assert part in mail["textContent"], part
    assert mail["attachment"][0]["content"][:4] == "/9j/" and "accepted by Brevo (delivery not confirmed)" in [s for m, s in notes("cl@x.com") if "Restricted" in m]
    assert "Open incident" in w["cl"].get("/notifications").data.decode() and w["cl"].get("/incidents/1").status_code == 200 and w["cl_south"].get("/incidents/1").status_code == 404

def test_repeat_entries_do_not_duplicate_incidents_or_alerts(world):
    env, w = world; make_zone(w["admin"]); env.upload(w["admin"]); before = len(notes("cl@x.com"))
    env.upload(w["admin"], name="b.png"); env.upload(w["admin"], name="c.png")
    rows = zone_incidents(); assert len(rows) == 1 and rows[0][3].repeats == 2
    alerts = [m for m, _ in notes("cl@x.com") if "Restricted" in m]; assert len(alerts) == 1 and len(notes("cl@x.com")) == before + 2     # only the two "analysis completed" notices
    with flask_app.app.app_context(): assert sum(e.kind == "repeat" for e in incidents.IncidentEvent.query) == 2
    make_zone(w["admin"], "Second zone", polygon=LEFT); env.upload(w["admin"], name="d.png"); assert len(zone_incidents()) == 2           # another zone is another incident
    w["admin"].post("/incidents/1/status", data={"status": "Resolved"}); env.upload(w["admin"], name="e.png"); assert len(zone_incidents()) == 3   # resolved: a new entry is a new incident

# ---------- live cameras ----------
def test_live_snapshot_and_agent_frames_use_the_same_zone_rule(world, monkeypatch):
    env, w = world; monkeypatch.setattr(ui, "camera_url_error", lambda u: None); monkeypatch.setattr(cameras, "camera_url_error", lambda u: None, raising=False)
    monkeypatch.setattr(ui, "grab_frame", lambda url: cv2.imdecode(np.frombuffer(png(), np.uint8), 1)); make_zone(w["admin"], "Gate zone", camera="1")
    w["admin"].post("/cameras/1/capture"); rows = zone_incidents(); assert len(rows) == 1 and rows[0][1] == "Restricted zone entry: Gate zone (1)"
    with flask_app.app.app_context(): assert cameras.LiveCapture.query.count() == 1 and ui.AnalysisCamera.query.one().camera_id == 1
    assert "Restricted zone entry" in w["admin"].get("/cameras/1").data.decode()
    w["admin"].post("/cameras/2/capture"); assert len(zone_incidents()) == 1                                                            # the Yard camera has no zone
    w["admin"].post("/cameras/1/capture"); assert len(zone_incidents()) == 1 and zone_incidents()[0][3].repeats == 1                       # repeat suppressed on live frames too

# ---------- dashboard, incidents and reports ----------
def test_zone_incidents_appear_in_dashboards_lists_and_reports(world):
    env, w = world; make_zone(w["admin"]); env.upload(w["admin"], name="a.png"); env.upload(w["admin"], site=2, name="s.png"); make_zone(w["admin"], "South zone", site=2); env.upload(w["admin"], site=2, name="s2.png")
    for who in ("admin", "mgr", "safe"): assert "Open zone entries" in w[who].get("/").data.decode(), who
    assert "<span>Open zone entries</span><b>1</b>" in w["mgr"].get("/").data.decode().replace("\n", "")
    assert "Restricted zone entry: Crane area" in w["cl"].get("/incidents").data.decode() and "South zone" not in w["cl"].get("/incidents").data.decode()
    page = w["admin"].get("/reports").data.decode(); assert "Restricted-zone entries" in page and re_kpi(page) == "2"
    assert re_kpi(w["admin"].get("/reports?violation=restricted_zone").data.decode()) == "2" and re_kpi(w["admin"].get("/reports?violation=helmet").data.decode()) == "0"
    assert re_kpi(w["admin"].get("/reports?violation=restricted_zone&site=1").data.decode()) == "1" and "South zone" not in w["cl"].get("/reports").data.decode()
    pdf = w["admin"].get("/reports.pdf?violation=restricted_zone").data.decode("latin-1"); assert "Restricted-zone incidents" in pdf and "rule-based" in pdf and "Restricted zone entry" in pdf
    assert "Restricted zone entry: South zone" not in w["cl"].get("/reports.pdf").data.decode("latin-1")
def re_kpi(html):
    import re; return re.search(r"Restricted-zone entries</span><b>(\d+)</b>", html).group(1)

# ---------- hazards: honest status and a tested plug-in point ----------
def test_unavailable_hazards_are_labelled_and_never_detected(world, monkeypatch):
    env, w = world; page = w["admin"].get("/zones").data.decode()
    assert "Smoking" in page and "Unavailable" in page and "Unsafe proximity to machinery" in page and "validated smoking or action-recognition model" in page and "Active" in page and "not an AI judgement" in page
    monkeypatch.setenv("SMOKING_MODEL_PATH", "/tmp/anything.onnx"); assert "no validated integration" in w["admin"].get("/zones").data.decode()
    assert all(not d.available() and d.detect(None, []) == [] for d in hazards.PLACEHOLDERS) and hazards.run_all(None, []) == []
    env.upload(w["admin"]); assert zone_incidents() == []

def test_a_registered_real_detector_would_create_incidents_through_the_same_pipeline(world, monkeypatch):  # stand-in detector: tests the plumbing only
    env, w = world
    class Standin:
        key, label, requirement = "standin", "Stand-in hazard", "n/a"
        def available(self): return True
        def reason(self): return ""
        def detect(self, img, people): return [{"key": "standin", "label": "Stand-in hazard", "severity": "Medium", "count": 1, "workers": [(1, 0.8)]}]
    monkeypatch.setattr(hazards, "REGISTRY", [Standin()]); env.upload(w["admin"]); env.upload(w["admin"], name="again.png")
    rows = zone_incidents(); assert len(rows) == 1 and rows[0][1] == "Stand-in hazard (1)" and rows[0][3].violation_type == "hazard_standin" and rows[0][3].repeats == 1
    assert "Stand-in hazard" in w["admin"].get("/zones").data.decode() and "AI hazard model" in incidents.basis("hazard_standin")
