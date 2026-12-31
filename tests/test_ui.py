"""Shell, role dashboards, pages and permissions. Detections are stand-ins, so these tests check display and access, not accuracy."""
import http.server, io, os, sys, threading
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2, numpy as np, pytest
import app as flask_app, detector, person_detector as pd, ui

PW = "password123"
NAV_BY_ROLE = {"admin": 11, "manager": 10, "safety": 10, "operator": 8, "client": 6}
PAGES = ["/", "/sites", "/cameras", "/upload", "/workers", "/incidents", "/reports", "/notifications", "/users", "/settings", "/zones", "/search?q=a"]
ALLOWED = {"admin": PAGES, "manager": [p for p in PAGES if p != "/users"], "safety": [p for p in PAGES if p != "/users"],
           "operator": ["/", "/sites", "/cameras", "/upload", "/incidents", "/reports", "/notifications", "/settings", "/search?q=a"],
           "client": ["/", "/sites", "/incidents", "/reports", "/notifications", "/settings", "/search?q=a"]}
MARK = {"admin": "Administrator dashboard", "manager": "Manager dashboard", "safety": "Incident queue", "operator": "Operator dashboard", "client": "Read-only view"}

def png(): return cv2.imencode(".png", np.full((600, 800, 3), 80, np.uint8))[1].tobytes()

@pytest.fixture
def world(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_")): monkeypatch.delenv(key)
    monkeypatch.setattr(pd, "detect_people", lambda img: [((100, 50, 200, 400), 0.9)])
    monkeypatch.setattr(detector, "model_path", lambda: "stand-in")
    monkeypatch.setattr(detector, "yolo", lambda img, p, conf=None: ([("nohardhat", [170, 60, 60, 50], .9), ("safetyvest", [170, 200, 60, 80], .9)], ["person", "nohardhat", "hardhat", "safetyvest"]))
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "ui", "email": "admin@x.com", "password": PW})
    admin.post("/sites", data={"name": "Tower A"}); admin.post("/sites", data={"name": "Depot B"})
    clients = {"admin": admin}
    for role in ("manager", "safety", "operator", "client"):
        admin.post("/users", data={"email": f"{role}@x.com", "password": PW, "role": role, "site_id": 1})
        c = flask_app.app.test_client(); c.post("/login", data={"email": f"{role}@x.com", "password": PW}); clients[role] = c
    admin.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(png()), "tower.png")}); admin.post("/analyze", data={"site_id": 2, "file": (io.BytesIO(png()), "depot.png")})
    return clients

@pytest.mark.parametrize("role", list(ALLOWED))
def test_every_menu_page_works_for_allowed_roles_and_is_blocked_otherwise(world, role):
    c = world[role]
    for url in PAGES:
        assert c.get(url).status_code == (200 if url in ALLOWED[role] else 403), (role, url)
    html = c.get("/").data.decode()
    assert html.split("<nav>")[1].split("</nav>")[0].count("<a ") == NAV_BY_ROLE[role] and MARK[role] in html
    assert 'class="side"' in html and 'class="top"' in html and "cdn" not in html and "http://" not in html and "https://" not in html

def test_shell_is_absent_on_login_and_register_pages():
    c = flask_app.app.test_client()
    for url in ("/login", "/register"):
        html = c.get(url).data.decode(); assert 'class="side"' not in html and 'class="top"' not in html and "<form" in html

def test_dashboards_show_real_numbers(world):
    assert "<b>2</b>" in world["admin"].get("/").data.decode()                    # two uploads
    safety = world["safety"].get("/").data.decode()
    assert "Missing helmet" in safety and "Possible missing helmet" in safety     # incident from the stand-in model
    assert "Possible missing helmet" in world["client"].get("/incidents").data.decode()

def test_client_and_other_organizations_see_only_their_data(world):
    client_html = world["client"].get("/reports").data.decode() + world["client"].get("/").data.decode()
    assert "tower.png" in client_html and "depot.png" not in client_html and "Depot B" not in world["client"].get("/sites").data.decode()
    assert world["client"].get("/reports/2").status_code == 404
    other = flask_app.app.test_client(); other.post("/register", data={"org": "other", "email": "o@x.com", "password": PW})
    for url in ("/sites", "/reports", "/incidents", "/workers", "/search?q=tower"):
        page = other.get(url).data.decode(); assert "tower.png" not in page and "Tower A" not in page
    assert other.get("/evidence/person/1").status_code == 404 and other.post("/switch-site", data={"site_id": 1}).status_code == 302

def test_site_selector_narrows_every_list_and_rejects_foreign_sites(world):
    admin = world["admin"]; admin.post("/switch-site", data={"site_id": 2})
    assert "depot.png" in admin.get("/reports").data.decode() and "tower.png" not in admin.get("/reports").data.decode()
    assert "depot.png" in admin.get("/workers").data.decode() and "tower.png" not in admin.get("/workers").data.decode()
    admin.post("/switch-site", data={"site_id": 999}); assert "tower.png" in admin.get("/reports").data.decode()
    assert world["client"].post("/switch-site", data={"site_id": 2}).status_code == 302 and "depot.png" not in world["client"].get("/reports").data.decode()

def test_filters_and_search(world):
    admin = world["admin"]
    assert "tower.png" in admin.get("/reports?site=1").data.decode() and "depot.png" not in admin.get("/reports?site=1").data.decode()
    assert "depot.png" not in admin.get("/reports?to=2000-01-01").data.decode() and "must look like" in admin.get("/reports?from=bad").data.decode()
    assert "Possible missing helmet" in admin.get("/incidents?severity=High").data.decode() and "Possible missing helmet" not in admin.get("/incidents?status=Closed").data.decode()
    assert "uncertain" in admin.get("/workers?status=uncertain").data.decode().lower() and "Tower A" in admin.get("/search?q=tower").data.decode()

def test_notifications_unread_count_and_mark_read(world):
    mgr = world["manager"]
    assert "<em>" in mgr.get("/").data.decode()
    assert "New" in mgr.get("/notifications").data.decode()
    mgr.post("/notifications/read"); html = mgr.get("/notifications").data.decode()
    assert "<em>" not in html and "New</span>" not in html
    assert "<em>" in world["safety"].get("/").data.decode()                       # other users keep their own unread count

def test_password_change(world):
    c = world["manager"]
    assert "incorrect" in c.post("/settings/password", data={"current": "wrong", "new": "newpassword1"}, follow_redirects=True).data.decode()
    assert "8 characters" in c.post("/settings/password", data={"current": PW, "new": "short"}, follow_redirects=True).data.decode()
    assert "Password updated" in c.post("/settings/password", data={"current": PW, "new": "newpassword1"}, follow_redirects=True).data.decode()
    fresh = flask_app.app.test_client(); assert fresh.post("/login", data={"email": "manager@x.com", "password": "newpassword1"}).status_code == 302

def test_staff_actions_are_forbidden_to_clients(world):
    c = world["client"]
    assert c.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(png()), "x.png")}).status_code == 403
    assert c.post("/sites", data={"name": "X"}).status_code == 403 and c.post("/cameras", data={"name": "c", "site_id": 1, "url": "rtsp://h/s"}).status_code == 403

@pytest.mark.parametrize("url, ok", [("rtsp://user:pw@cam.example.com/s", False), ("ftp://cam.example.com/s", False), ("http://127.0.0.1/s", False),
                                     ("http://169.254.169.254/latest", False), ("rtsp://no-such-host.invalid/s", False), ("rtsp://", False), ("http://8.8.8.8/stream", True)])
def test_camera_url_validation(url, ok):
    assert (ui.camera_url_error(url) is None) == ok

def test_camera_registration_and_test_report_the_real_result(world, monkeypatch):
    adm = world["admin"]
    adm.post("/cameras", data={"name": "Gate", "site_id": 1, "url": "http://8.8.8.8/stream"})
    assert "Not tested" in adm.get("/cameras").data.decode()
    monkeypatch.setattr(ui, "grab_frame", lambda url: None)                       # stand-in: unreachable camera
    adm.post("/cameras/1/test"); assert "Not connected" in adm.get("/cameras").data.decode()
    monkeypatch.setattr(ui, "grab_frame", lambda url: np.zeros((240, 320, 3), np.uint8))  # stand-in: a frame arrives
    adm.post("/cameras/1/test"); html = adm.get("/cameras").data.decode(); assert "Connected (frame received)" in html and "320x240" in html
    assert "Gate" not in world["client"].get("/").data.decode() and world["client"].post("/cameras/1/test").status_code == 403

def test_grab_frame_reads_a_real_stream_and_fails_on_a_dead_port(tmp_path):
    video = tmp_path / "v.mp4"; out = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 5, (160, 120))
    for _ in range(10): out.write(np.full((120, 160, 3), 120, np.uint8))
    out.release()
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(tmp_path), **k)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler); threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        frame = ui.grab_frame(f"http://127.0.0.1:{server.server_port}/v.mp4")
        assert frame is not None and frame.shape[:2] == (120, 160)
    finally: server.shutdown()
    assert ui.grab_frame("http://127.0.0.1:9/none.mp4") is None

def test_static_assets_are_served_locally(world):
    c = world["admin"]
    assert c.get("/static/app.css").status_code == 200 and b"Chart.js" in c.get("/static/chart.umd.js").data[:200]
