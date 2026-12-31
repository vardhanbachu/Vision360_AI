"""Incidents and alerts. PPE evidence and the Brevo HTTP call are stand-ins (mocked), so these tests check our logic, not model accuracy or real delivery."""
import io, json, os, sys, urllib.error
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2, numpy as np, pytest
import app as flask_app, detector, incidents, mailer, person_detector as pd

PW = "password123"
ONE = [((100, 50, 200, 400), 0.91)]
THREE = ONE + [((330, 50, 200, 400), 0.8), ((560, 50, 200, 400), 0.7)]
HEAD = {"helmet": [[170, 60, 60, 50]], "vest": [[170, 200, 60, 80]]}
def png(): return cv2.imencode(".png", np.full((600, 800, 3), 80, np.uint8))[1].tobytes()

class Env:
    def __init__(self, monkeypatch):
        self.mp, self.people, self.missing = monkeypatch, ONE, ("helmet",)
        monkeypatch.setattr(pd, "detect_people", lambda img: self.people)
        monkeypatch.setattr(detector, "model_path", lambda: "stand-in")
        monkeypatch.setattr(detector, "yolo", self.yolo)
    def yolo(self, img, path, conf=None):
        found = []
        for i, (box, _) in enumerate(self.people):
            x = box[0]
            for item, label_no, label_yes, y in (("helmet", "nohardhat", "hardhat", 60), ("vest", "nosafetyvest", "safetyvest", 200)):
                found.append((label_no if item in self.missing else label_yes, [x + 70, y, 60, 50 if item == "helmet" else 80], 0.9))
        return found, ["person", "hardhat", "nohardhat", "safetyvest", "nosafetyvest"]
    def upload(self, client, site=1, name="cam.png"):
        return client.post("/analyze", data={"site_id": site, "file": (io.BytesIO(png()), name)})

@pytest.fixture
def world(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_", "BREVO_", "MAIL_", "SMTP_", "SITE_URL", "INCIDENT_")): monkeypatch.delenv(key)
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    env, w = Env(monkeypatch), {}
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "inc", "email": "admin@x.com", "password": PW}); w["admin"] = admin
    admin.post("/sites", data={"name": "North"}); admin.post("/sites", data={"name": "South"})
    for name, role, site in (("mgr", "manager", 1), ("mgr_south", "manager", 2), ("mgr_all", "manager", 1), ("safe", "safety", 1), ("op", "operator", 1), ("cl", "client", 1), ("cl_south", "client", 2)):
        admin.post("/users", data={"email": f"{name}@x.com", "password": PW, "role": role, "site_id": site})
        c = flask_app.app.test_client(); c.post("/login", data={"email": f"{name}@x.com", "password": PW}); w[name] = c
    ids = {}
    with flask_app.app.app_context(): ids = {u.email.split("@")[0]: u.id for u in flask_app.User.query}
    admin.post("/users/assign", data={"user_id": ids["mgr"], "site_id": 1}); admin.post("/users/assign", data={"user_id": ids["mgr_south"], "site_id": 2})
    w["ids"] = ids
    return env, w

def notes(email):
    with flask_app.app.app_context():
        u = flask_app.User.query.filter_by(email=email).one()
        return [(n.message, n.email_status) for n in flask_app.Notification.query.filter_by(user_id=u.id)]

def test_violation_creates_one_incident_with_details_and_targeted_alerts(world):
    env, w = world; env.upload(w["admin"])
    with flask_app.app.app_context():
        inc = flask_app.Incident.query.one(); info = incidents.IncidentInfo.query.one()
        assert (inc.severity, inc.status, info.violation_type, info.worker_count) == ("High", "Open", "missing_helmet", 1) and info.workers == "#1 (0.91)" and inc.evidence[:2] == b"\xff\xd8"
        assert incidents.IncidentEvent.query.one().kind == "created" and flask_app.Analysis.query.one().site.name == "North"
    for who in ("admin", "mgr", "mgr_all", "safe", "cl"):
        msgs = [m for m, _ in notes(f"{who}@x.com") if "missing helmet" in m]
        assert len(msgs) == 1 and "[High] North" in msgs[0] and "cam.png" in msgs[0], who
    for who in ("mgr_south", "cl_south", "op"):
        assert not [m for m, _ in notes(f"{who}@x.com") if "missing" in m], who                  # other site, or not an alert recipient
    assert [status for m, status in notes("cl@x.com") if "missing" in m] == ["not configured"]                      # honest: no email provider configured

def test_alert_links_open_for_authorized_users_only(world):
    env, w = world; env.upload(w["admin"])
    page = w["cl"].get("/notifications").data.decode()
    assert "Open incident" in page and "/incidents/1" in page
    for who in ("admin", "mgr", "safe", "cl"): assert w[who].get("/incidents/1").status_code == 200, who
    for who in ("mgr_south", "cl_south"): assert w[who].get("/incidents/1").status_code == 404, who
    assert w["op"].get("/incidents/1").status_code == 403 and w["mgr_south"].get("/evidence/incident/1").status_code == 404
    other = flask_app.app.test_client(); other.post("/register", data={"org": "o2", "email": "o2@x.com", "password": PW})
    assert other.get("/incidents/1").status_code == 404 and "missing" not in other.get("/notifications").data.decode()
    assert "Possible missing helmet" in w["cl"].get("/incidents").data.decode() and "Possible missing" not in w["cl_south"].get("/incidents").data.decode()

@pytest.mark.parametrize("missing, people, expected", [(("helmet",), ONE, "High"), (("helmet",), THREE, "Critical"), (("vest",), ONE, "Medium"), (("vest",), THREE, "High")])
def test_severity_levels(world, missing, people, expected):
    env, w = world; env.missing, env.people = missing, people; env.upload(w["admin"])
    with flask_app.app.app_context(): assert flask_app.Incident.query.one().severity == expected
def test_low_level_and_escalation_function(): assert incidents.severity("gloves", 1) == "Low" and incidents.severity("boots", 5) == "Medium" and incidents.severity("helmet", 9) == "Critical"

def test_repeat_detections_do_not_create_duplicate_incidents_or_alerts(world, monkeypatch):
    env, w = world; env.upload(w["admin"]); before = len(notes("cl@x.com"))
    env.upload(w["admin"], name="again.png"); env.upload(w["admin"], name="third.png")
    with flask_app.app.app_context():
        assert flask_app.Incident.query.count() == 1 and incidents.IncidentInfo.query.one().repeats == 2
        assert sum(e.kind == "repeat" for e in incidents.IncidentEvent.query) == 2
    assert len(notes("cl@x.com")) == before + 2 and "Repeat detections" in w["admin"].get("/incidents/1").data.decode()       # only the two "analysis completed" notices
    assert [m for m, _ in notes("cl@x.com")].count([m for m, _ in notes("cl@x.com") if "missing helmet" in m][0]) == 1
    env.upload(w["admin"], site=2, name="south.png")                                                  # another site is a different incident
    env.missing = ("vest",); env.upload(w["admin"], name="vest.png")                                  # another violation type too
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 3

def test_resolved_incidents_and_expired_windows_start_new_incidents(world, monkeypatch):
    env, w = world; env.upload(w["admin"])
    w["admin"].post("/incidents/1/status", data={"status": "Resolved"}); env.upload(w["admin"], name="b.png")
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 2
    monkeypatch.setenv("INCIDENT_DEDUPE_MINUTES", "0"); env.upload(w["admin"], name="c.png")
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 3

def test_unknown_results_create_no_incident(world, monkeypatch):
    env, w = world; env.missing = (); env.upload(w["admin"])
    monkeypatch.setattr(detector, "model_path", lambda: None); env.upload(w["admin"], name="nomodel.png")
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 0

def test_assignment_by_manager_notifies_only_the_assignee(world):
    env, w = world; env.upload(w["admin"]); safe = w["ids"]["safe"]; before = {u: len(notes(f"{u}@x.com")) for u in ("safe", "cl", "mgr")}
    assert "Assigned to" in w["mgr"].post("/incidents/1/assign", data={"user_id": safe}, follow_redirects=True).data.decode()
    with flask_app.app.app_context():
        assert flask_app.Incident.query.one().status == "Assigned" and incidents.IncidentInfo.query.one().assignee_id == safe
        assert "safe@x.com" in [e.text for e in incidents.IncidentEvent.query if e.kind == "assign"][0]
    assert len(notes("safe@x.com")) == before["safe"] + 1 and len(notes("cl@x.com")) == before["cl"] and notes("safe@x.com")[-1][0].startswith("Assigned to you")
    assert "safe@x.com" in w["mgr"].get("/incidents").data.decode()
    for bad in (w["ids"]["cl"], w["ids"]["mgr_south"], w["ids"]["op"], 999):
        assert "Choose a manager" in w["admin"].post("/incidents/1/assign", data={"user_id": bad}, follow_redirects=True).data.decode()
    assert w["safe"].post("/incidents/1/assign", data={"user_id": safe}).status_code == 403 and w["cl"].post("/incidents/1/assign", data={"user_id": safe}).status_code == 403
    assert w["mgr_south"].post("/incidents/1/assign", data={"user_id": safe}).status_code == 404

def test_status_comments_history_and_permissions(world):
    env, w = world; env.upload(w["admin"])
    assert "Assign the incident" in w["mgr"].post("/incidents/1/status", data={"status": "Assigned"}, follow_redirects=True).data.decode()
    w["safe"].post("/incidents/1/status", data={"status": "Under Review", "comment": "looking"}); w["safe"].post("/incidents/1/comment", data={"text": "Spoke to the foreman"})
    assert "Only a manager" in w["safe"].post("/incidents/1/status", data={"status": "Closed"}, follow_redirects=True).data.decode()
    assert w["safe"].post("/incidents/1/status", data={"status": "bogus"}).status_code == 400
    before = len(notes("cl@x.com")); w["mgr"].post("/incidents/1/status", data={"status": "Resolved", "comment": "fixed"})
    page = w["cl"].get("/incidents/1").data.decode()
    assert "Spoke to the foreman" in page and "Under Review" in page and "safe@x.com" in page and "Status changed to Resolved. fixed" in page
    assert len(notes("cl@x.com")) == before + 1 and "resolved" in notes("cl@x.com")[-1][0] and "Mark done" not in page and "Update status" not in page
    for url in ("status", "comment", "actions"): assert w["cl"].post(f"/incidents/1/{url}", data={"status": "Closed", "text": "x"}).status_code == 403
    assert w["op"].post("/incidents/1/comment", data={"text": "x"}).status_code == 403

def test_corrective_actions(world):
    env, w = world; env.upload(w["admin"])
    w["mgr"].post("/incidents/1/actions", data={"text": "Toolbox talk on helmets", "due": "2030-01-31", "user_id": w["ids"]["safe"]})
    assert "must look like" in w["mgr"].post("/incidents/1/actions", data={"text": "x", "due": "soon"}, follow_redirects=True).data.decode()
    page = w["cl"].get("/incidents/1").data.decode(); assert "Toolbox talk on helmets" in page and "2030-01-31" in page and "safe@x.com" in page
    assert w["cl"].post("/actions/1/done").status_code == 403 and w["mgr_south"].post("/actions/1/done").status_code == 404
    w["safe"].post("/actions/1/done"); assert "Done " in w["admin"].get("/incidents/1").data.decode() and "Mark done" not in w["admin"].get("/incidents/1").data.decode()
    with flask_app.app.app_context(): assert [e.kind for e in incidents.IncidentEvent.query][-2:] == ["action", "action"]

def test_staff_site_assignment_limits_access_and_alerts(world):
    env, w = world
    assert "North" in w["mgr"].get("/sites").data.decode() and "South" not in w["mgr"].get("/sites").data.decode()     # assigned to North only
    assert "South" in w["mgr_all"].get("/sites").data.decode()                                                         # no assignment means all sites
    assert w["mgr"].post("/users/assign", data={"user_id": 1, "site_id": 1}).status_code == 403
    w["admin"].post("/users/unassign", data={"user_id": w["ids"]["mgr"]}); assert "South" in w["mgr"].get("/sites").data.decode()
    assert "Managers and safety officers with no site assignment" in w["admin"].get("/users").data.decode()

def test_legacy_incident_without_new_fields_still_opens_and_can_be_managed(world):
    env, w = world
    with flask_app.app.app_context():
        a = flask_app.Analysis(site_id=1, filename="old.jpg", total=1, compliant=0, non_compliant=0, uncertain=1, engine="old", evidence=png())
        flask_app.db.session.add(a); flask_app.db.session.add(flask_app.Incident(analysis=a, title="Old incident", severity="High", status="Open", evidence=png())); flask_app.db.session.commit()
    assert "recorded before incident tracking" in w["admin"].get("/incidents/1").data.decode()
    w["admin"].post("/incidents/1/status", data={"status": "Under Review"}); assert "Under Review" in w["admin"].get("/incidents/1").data.decode()

class FakeResponse:
    def __init__(self, status=201): self.status = status
    def __enter__(self): return self
    def __exit__(self, *a): return False

def test_brevo_request_is_built_correctly_and_status_is_honest(world, monkeypatch):  # mocked HTTP: no real email is sent
    env, w = world; sent = []
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: sent.append(req) or FakeResponse(201))
    monkeypatch.setenv("BREVO_API_KEY", "test-key"); monkeypatch.setenv("MAIL_FROM_EMAIL", "alerts@example.com"); monkeypatch.setenv("SITE_URL", "https://v360.example.com/")
    env.upload(w["admin"])
    req = next(r for r in sent if "cl@x.com" in r.data.decode()); body = json.loads(req.data)
    assert req.full_url == "https://api.brevo.com/v3/smtp/email" and req.get_header("Api-key") == "test-key" and body["sender"]["email"] == "alerts@example.com"
    for part in ("Site: North", "missing helmet", "Severity: High", "Affected workers: 1 (detections #1 (0.91))", "cam.png", "Detected:", "https://v360.example.com/incidents/1", "needs human review"): assert part in body["textContent"], part
    assert body["attachment"][0]["content"][:4] == "/9j/" and body["subject"].startswith("VISION360 AI")                  # base64 JPEG evidence
    assert len(sent) == 5 and {s for _, s in notes("cl@x.com")} == {"accepted by Brevo (delivery not confirmed)", "in-app only"}
    assert "delivered" not in " ".join(s for _, s in notes("cl@x.com") if "accepted" in s).replace("delivery not confirmed", "")

def test_email_failures_never_block_incidents_or_in_app_alerts(world, monkeypatch):  # mocked HTTP
    env, w = world
    def boom(req, timeout=None): raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
    monkeypatch.setattr("urllib.request.urlopen", boom); monkeypatch.setenv("BREVO_API_KEY", "bad"); monkeypatch.setenv("MAIL_FROM_EMAIL", "a@example.com")
    env.upload(w["admin"])
    assert "failed: HTTP 401" in [s for m, s in notes("cl@x.com") if "missing" in m] and "bad" not in " ".join(s for _, s in notes("cl@x.com"))
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 1
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: (_ for _ in ()).throw(OSError("down")))
    assert mailer.send_brevo("x@x.com", "s", "t") == "failed: no response from Brevo"

@pytest.mark.parametrize("env_vars, expected", [({}, "not configured"), ({"BREVO_API_KEY": "k"}, "not configured: MAIL_FROM_EMAIL missing")])
def test_brevo_not_configured_states(monkeypatch, env_vars, expected):
    for k in ("BREVO_API_KEY", "MAIL_FROM_EMAIL", "SMTP_HOST"): monkeypatch.delenv(k, raising=False)
    for k, v in env_vars.items(): monkeypatch.setenv(k, v)
    assert mailer.send_alert("x@x.com", "s", "t") == expected
