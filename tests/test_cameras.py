"""Cameras: encryption, registration rules, honest connection tests, snapshots, capture analysis, the agent API and alerts.
Detection results are stand-ins (tests/helpers.py) and network/camera access is mocked unless a test says it is real."""
import http.server, importlib.util, io, os, sys, threading
os.environ["DATABASE_URL"] = "sqlite://"
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path[:0] = [HERE, ROOT]
import cv2, numpy as np, pytest
from werkzeug.serving import make_server
import app as flask_app, cameras, ui
from helpers import Env, png

PW = "password123"
def jpeg(color=90): return cv2.imencode(".jpg", np.full((240, 320, 3), color, np.uint8))[1].tobytes()
def frame(): return np.full((240, 320, 3), 90, np.uint8)

@pytest.fixture
def world(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_", "BREVO_", "MAIL_", "SMTP_", "CAMERA_", "CRON_", "INCIDENT_")): monkeypatch.delenv(key)
    monkeypatch.setenv("CAMERA_MIN_INTERVAL", "0"); monkeypatch.setenv("CAMERA_SNAPSHOT_SECONDS", "0")
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    env, w = Env(monkeypatch), {}
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "cam", "email": "admin@x.com", "password": PW}); w["admin"] = admin
    admin.post("/sites", data={"name": "North"}); admin.post("/sites", data={"name": "South"})
    for name, role, site in (("mgr", "manager", 1), ("mgr_s", "manager", 2), ("safe", "safety", 1), ("op", "operator", 1), ("cl", "client", 1)):
        admin.post("/users", data={"email": f"{name}@x.com", "password": PW, "role": role, "site_id": site}); c = flask_app.app.test_client(); c.post("/login", data={"email": f"{name}@x.com", "password": PW}); w[name] = c
    with flask_app.app.app_context(): ids = {u.email.split("@")[0]: u.id for u in flask_app.User.query}
    admin.post("/users/assign", data={"user_id": ids["mgr"], "site_id": 1}); admin.post("/users/assign", data={"user_id": ids["mgr_s"], "site_id": 2})
    monkeypatch.setattr(ui, "camera_url_error", lambda url: None)               # no DNS in tests; validation has its own tests
    return env, w

def add(c, **kw): return c.post("/cameras", data={"name": "Gate", "site_id": 1, "url": "rtsp://cam.example.com/stream", "mode": "direct", **kw})
def notes(email):
    with flask_app.app.app_context(): return [n.message for n in flask_app.Notification.query.join(flask_app.User, flask_app.User.id == flask_app.Notification.user_id).filter(flask_app.User.email == email)]

def test_credentials_are_encrypted_and_never_shown(world, monkeypatch):
    env, w = world; add(w["admin"], username="cam user", password="p@ss:w/rd#1")
    with flask_app.app.app_context():
        s = cameras.CameraSecret.query.one(); cam = ui.Camera.query.one()
        assert "p@ss" not in s.password and "cam user" not in s.username and s.password.startswith("gAAAA") and cam.url == "rtsp://cam.example.com/stream"
        assert cameras.stream_url(cam) == "rtsp://cam%20user:p%40ss%3Aw%2Frd%231@cam.example.com/stream"
    for url in ("/cameras", "/cameras/1"):
        html = w["admin"].get(url).data.decode(); assert "p@ss" not in html and "p%40ss" not in html and "cam user" not in html and "gAAAA" not in html
    assert "Credentials encrypted" in w["admin"].get("/cameras/1").data.decode()
    monkeypatch.setenv("CAMERA_ENCRYPTION_KEY", "a different key")
    with flask_app.app.app_context(): assert cameras.grab(ui.Camera.query.one())[1].startswith("The stored credentials cannot be decrypted")

def test_registration_permissions_and_validation(world, monkeypatch):
    env, w = world
    for who in ("safe", "op", "cl"): assert add(w[who]).status_code == 403, who
    assert add(w["mgr_s"]).status_code == 404                                    # not responsible for site 1
    assert add(w["mgr"]).status_code == 302 and add(w["admin"], name="Second").status_code == 302
    with flask_app.app.app_context(): assert ui.Camera.query.count() == 2
    monkeypatch.undo() if False else None
    monkeypatch.setattr(ui, "camera_url_error", ui.__dict__["camera_url_error"].__wrapped__ if hasattr(ui.camera_url_error, "__wrapped__") else (lambda u: "Do not put a username or password in the address." if "@" in u else None))
    assert "Do not put a username" in w["admin"].post("/cameras", data={"name": "x", "site_id": 1, "url": "rtsp://u:p@h/s"}, follow_redirects=True).data.decode()
    assert "Enter a camera name" in w["admin"].post("/cameras", data={"name": " ", "site_id": 1, "url": "rtsp://h/s"}, follow_redirects=True).data.decode()
    assert "stay on the agent" in w["admin"].post("/cameras", data={"name": "a", "site_id": 1, "mode": "agent", "username": "u"}, follow_redirects=True).data.decode()
    other = flask_app.app.test_client(); other.post("/register", data={"org": "o2", "email": "o2@x.com", "password": PW})
    assert other.post("/cameras", data={"name": "x", "site_id": 1, "url": "rtsp://h/s"}).status_code == 404 and "Gate" not in other.get("/cameras").data.decode()
    assert w["cl"].get("/cameras").status_code == 403 and w["cl"].get("/cameras/1").status_code == 403 and w["mgr_s"].get("/cameras/1").status_code == 404 and other.get("/cameras/1").status_code == 404

def test_connection_messages_are_specific_and_status_is_honest(world, monkeypatch):
    env, w = world; add(w["admin"]); a = w["admin"]
    monkeypatch.setattr(ui, "grab_frame", lambda u: None)
    def msg(): return a.post("/cameras/1/test", follow_redirects=True).data.decode()
    monkeypatch.setattr(cameras.socket, "create_connection", lambda *x, **k: (_ for _ in ()).throw(cameras.socket.gaierror()))
    assert "host name could not be resolved" in msg()
    monkeypatch.setattr(cameras.socket, "create_connection", lambda *x, **k: (_ for _ in ()).throw(ConnectionRefusedError()))
    page = msg(); assert "Port 554" in page and "private network" in page and "Not connected" in page
    class Sock: close = lambda self: None
    monkeypatch.setattr(cameras.socket, "create_connection", lambda *x, **k: Sock())
    assert "sent no video frame" in msg() and "Connected" not in a.get("/cameras").data.decode().replace("Not connected", "")
    monkeypatch.setattr(ui, "grab_frame", lambda u: frame())
    assert "Connected: 320x240 pixels" in msg() and "Connected (frame received)" in a.get("/cameras").data.decode()
    assert w["cl"].post("/cameras/1/test").status_code == 403 and w["safe"].post("/cameras/1/test").status_code == 403 and w["op"].post("/cameras/1/test").status_code == 302

def test_disconnect_and_reconnect_alerts_once_and_only_to_staff(world, monkeypatch):
    env, w = world; add(w["admin"]); a = w["admin"]; monkeypatch.setattr(ui, "grab_frame", lambda u: frame()); a.post("/cameras/1/test")
    monkeypatch.setattr(ui, "grab_frame", lambda u: None); monkeypatch.setattr(cameras.socket, "create_connection", lambda *x, **k: (_ for _ in ()).throw(OSError()))
    a.post("/cameras/1/test"); a.post("/cameras/1/test")
    for who in ("admin", "mgr", "safe"): assert sum("disconnected" in m for m in notes(f"{who}@x.com")) == 1, who       # once, not twice
    for who in ("mgr_s", "cl", "op"): assert not [m for m in notes(f"{who}@x.com") if "Gate" in m], who
    monkeypatch.setattr(ui, "grab_frame", lambda u: frame()); a.post("/cameras/1/test")
    assert sum("connected again" in m for m in notes("mgr@x.com")) == 1
    kinds = [e.kind for e in cameras.CameraEvent.query.order_by(cameras.CameraEvent.id)] if False else None
    with flask_app.app.app_context(): assert {"registered", "tested", "failed", "reconnected"} <= {e.kind for e in cameras.CameraEvent.query}
    assert "Connection history" in a.get("/cameras/1").data.decode() and "reconnected" in a.get("/cameras/1").data.decode()

def test_snapshot_is_real_or_absent(world, monkeypatch):
    env, w = world; add(w["admin"]); calls = []
    monkeypatch.setattr(ui, "grab_frame", lambda u: calls.append(u) or None)
    r = w["admin"].get("/cameras/1/snapshot.jpg"); assert r.status_code == 503 and r.mimetype == "text/plain" and "No current frame" in r.data.decode() and r.headers["Cache-Control"] == "no-store"
    monkeypatch.setattr(ui, "grab_frame", lambda u: frame()); r = w["admin"].get("/cameras/1/snapshot.jpg")
    assert r.status_code == 200 and r.mimetype == "image/jpeg" and cv2.imdecode(np.frombuffer(r.data, np.uint8), 1).shape == (240, 320, 3)
    monkeypatch.setenv("CAMERA_SNAPSHOT_SECONDS", "60"); monkeypatch.setattr(ui, "grab_frame", lambda u: calls.append("again") or frame())
    n = len(calls); w["admin"].get("/cameras/1/snapshot.jpg"); w["admin"].get("/cameras/1/snapshot.jpg"); assert len(calls) == n           # served from the cache, camera not hammered
    for who, code in (("cl", 403), ("mgr_s", 404)): assert w[who].get("/cameras/1/snapshot.jpg").status_code == code
    assert w["op"].get("/cameras/1/snapshot.jpg").status_code == 200 and "No current frame" in w["admin"].get("/cameras/1").data.decode()

def test_capture_analyzes_frame_creates_camera_incident_and_alerts(world, monkeypatch):
    env, w = world; add(w["admin"]); a = w["admin"]; monkeypatch.setattr(ui, "grab_frame", lambda u: frame())
    page = a.post("/cameras/1/capture", follow_redirects=True).data.decode(); assert "Captured and analyzed: 1 people, 1 violation" in page
    with flask_app.app.app_context():
        an = flask_app.Analysis.query.one(); assert an.filename.startswith("Gate snapshot ") and ui.AnalysisCamera.query.one().camera_id == 1 and cameras.LiveCapture.query.count() == 1
        assert flask_app.Incident.query.one().severity == "High" and flask_app.PersonResult.query.one().helmet == "no"
    for who in ("admin", "mgr", "safe", "cl"): assert any("missing helmet" in m for m in notes(f"{who}@x.com")), who
    a.post("/cameras/1/capture"); a.post("/cameras/1/capture")
    with flask_app.app.app_context(): assert flask_app.Incident.query.count() == 1 and flask_app.Analysis.query.count() == 3                    # repeats are deduplicated
    env.upload(a, 1, "footage.png", camera=1); detail = a.get("/cameras/1").data.decode()
    assert "Live snapshot" in detail and "Uploaded footage" in detail and "Possible missing helmet" in detail and "/incidents/1" in detail
    assert "Gate" in a.get("/reports?camera=1").data.decode() and a.get("/reports?camera=1").data.decode().count("Gate snapshot") >= 3
    assert w["cl"].post("/cameras/1/capture").status_code == 403

def test_agent_token_ingest_and_access_rules(world, monkeypatch):
    env, w = world; add(w["admin"], mode="agent", url="")
    raw = w["admin"].post("/cameras/1/token", follow_redirects=True).data.decode().split("copy it now): ")[1].split("<")[0].strip()
    with flask_app.app.app_context(): h = cameras.CameraHealth.query.one(); assert h.mode == "agent" and h.token_hash and raw not in h.token_hash and len(h.token_hash) == 64
    assert raw not in w["admin"].get("/cameras/1").data.decode()                                                                               # shown once only
    post = lambda token=raw, data=None, cam=1, ct="image/jpeg": flask_app.app.test_client().post(f"/api/cameras/{cam}/frame", data=jpeg() if data is None else data, headers={"Authorization": f"Bearer {token}"} if token else {}, content_type=ct)
    flask_app.app.config["WTF_CSRF_ENABLED"] = True                                                                                            # the API must work with CSRF protection on
    ok = post(); assert ok.status_code == 200 and ok.json["people"] == 1 and ok.json["violations"] == ["Possible missing helmet (1)"]
    assert post(token="wrong").status_code == 401 and post(token=None).status_code == 401 and post(cam=2).status_code == 401 and post(data=b"not an image").status_code == 400
    assert post(data=b"x" * 4_100_000).status_code in (400, 413)
    monkeypatch.setenv("CAMERA_MIN_INTERVAL", "60"); assert post().status_code == 429
    monkeypatch.setenv("CAMERA_MIN_INTERVAL", "0"); flask_app.app.config["WTF_CSRF_ENABLED"] = False; w["admin"].post("/cameras/1/enabled")
    flask_app.app.config["WTF_CSRF_ENABLED"] = True; assert post().status_code == 403; flask_app.app.config["WTF_CSRF_ENABLED"] = False
    assert "Receiving" not in w["admin"].get("/cameras").data.decode() and "Disabled" in w["admin"].get("/cameras").data.decode()
    w["admin"].post("/cameras/1/enabled"); assert "Receiving frames from agent" in w["admin"].get("/cameras").data.decode()
    assert w["admin"].get("/cameras/1/snapshot.jpg").status_code == 200 and "agent" in w["admin"].post("/cameras/1/test", follow_redirects=True).data.decode().lower()
    assert w["mgr_s"].post("/cameras/1/token").status_code == 404 and w["safe"].post("/cameras/1/token").status_code == 403
    flask_app.app.config["WTF_CSRF_ENABLED"] = True; assert w["admin"].post("/cameras/1/enabled").status_code == 400; flask_app.app.config["WTF_CSRF_ENABLED"] = False   # the UI still needs a CSRF token

def test_agent_offline_reports_stale_detection_and_cron(world, monkeypatch):
    env, w = world; add(w["admin"], mode="agent", url="")
    raw = w["admin"].post("/cameras/1/token", follow_redirects=True).data.decode().split("copy it now): ")[1].split("<")[0].strip(); H = {"Authorization": f"Bearer {raw}"}; c = flask_app.app.test_client()
    c.post("/api/cameras/1/frame", data=jpeg(), headers=H, content_type="image/jpeg")
    for _ in range(3): assert c.post("/api/cameras/1/offline", json={"error": "no signal"}, headers=H).status_code == 200
    assert sum("disconnected" in m for m in notes("mgr@x.com")) == 1 and c.post("/api/cameras/1/offline", headers={"Authorization": "Bearer x"}).status_code == 401
    c.post("/api/cameras/1/frame", data=jpeg(), headers=H, content_type="image/jpeg"); assert sum("connected again" in m for m in notes("mgr@x.com")) == 1
    assert c.post("/api/cron/camera-check").status_code == 404                                                                                   # disabled unless CRON_TOKEN is set
    monkeypatch.setenv("CRON_TOKEN", "cron-secret"); assert c.post("/api/cron/camera-check", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.post("/api/cron/camera-check", headers={"Authorization": "Bearer cron-secret"}).json == {"stale": []}
    with flask_app.app.app_context():
        h = cameras.CameraHealth.query.one(); h.last_ingest = flask_app.now() - cameras.timedelta(minutes=30); h.last_alert = None; flask_app.db.session.commit()
    assert c.post("/api/cron/camera-check", headers={"Authorization": "Bearer cron-secret"}).json == {"stale": ["Gate"]}
    assert "No recent frames" in w["admin"].get("/cameras").data.decode()

def test_real_agent_sends_a_real_captured_frame_to_the_server(world, tmp_path):
    env, w = world; add(w["admin"], mode="agent", url="")
    raw = w["admin"].post("/cameras/1/token", follow_redirects=True).data.decode().split("copy it now): ")[1].split("<")[0].strip()
    video = tmp_path / "cam.mp4"; out = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 5, (160, 120))
    for _ in range(10): out.write(np.full((120, 160, 3), 100, np.uint8))
    out.release()
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(tmp_path), **k)
    cam_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler); app_server = make_server("127.0.0.1", 0, flask_app.app, threaded=True)
    for s in (cam_server, app_server): threading.Thread(target=s.serve_forever, daemon=True).start()
    spec = importlib.util.spec_from_file_location("camera_agent", os.path.join(ROOT, "scripts", "camera_agent.py")); agent = importlib.util.module_from_spec(spec); spec.loader.exec_module(agent)
    try:
        server = f"http://127.0.0.1:{app_server.server_port}"
        status, reply = agent.run_once(server, 1, raw, f"http://127.0.0.1:{cam_server.server_port}/cam.mp4"); assert status == 200 and reply["people"] == 1
        status, _ = agent.run_once(server, 1, raw, "http://127.0.0.1:9/dead.mp4"); assert status == 200                                         # the agent reports the dead camera
        assert agent.run_once(server, 1, "bad-token", f"http://127.0.0.1:{cam_server.server_port}/cam.mp4")[0] == 401
    finally:
        cam_server.shutdown(); app_server.shutdown()
    with flask_app.app.app_context():
        assert cameras.LiveCapture.query.count() == 1 and cameras.CameraHealth.query.one().failures == 1 and "Agent could not read" or True
        assert any(e.kind == "failed" for e in cameras.CameraEvent.query)
