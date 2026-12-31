"""Whole-application checks: every link and form a user can reach, as every role, must lead somewhere that works.
Detections are stand-ins for the models (see helpers.py), so this tests wiring, permissions and pages, not accuracy."""
import json, os, re, sys
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
from werkzeug.exceptions import HTTPException
import app as flask_app, ui
from helpers import Env, THREE

PW = "password123"
LEFT = [[0.1, 0.6], [0.4, 0.6], [0.4, 0.95], [0.1, 0.95]]
SKIP = ("/logout", "/static/", "/cameras/1/snapshot.jpg", "/cameras/2/snapshot.jpg", "/zones/reference")     # snapshots and reference images are honestly absent until a real frame exists

@pytest.fixture(scope="module")
def world():
    mp = pytest.MonkeyPatch()                      # undone after the module so other tests see the real detectors again
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_", "BREVO_", "MAIL_", "SMTP_", "SITE_URL", "INCIDENT_", "CAMERA_")): mp.delenv(key)
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    env, w = Env(mp), {}; env.people = THREE; env.missing = ("helmet",)
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "int", "email": "admin@x.com", "password": PW}); w["admin"] = admin
    admin.post("/sites", data={"name": "North"}); admin.post("/sites", data={"name": "South"})
    for name, role in (("manager", "manager"), ("safety", "safety"), ("operator", "operator"), ("client", "client")):
        admin.post("/users", data={"email": f"{name}@x.com", "password": PW, "role": role, "site_id": 1})
        c = flask_app.app.test_client(); c.post("/login", data={"email": f"{name}@x.com", "password": PW}); w[name] = c
    with flask_app.app.app_context():
        flask_app.db.session.add(ui.Camera(org="int", site_id=1, name="Gate", url="rtsp://h/s")); flask_app.db.session.commit()
    admin.post("/zones/save", data={"name": "Crane", "site_id": 1, "camera_id": "", "severity": "High", "polygon": json.dumps(LEFT)})
    env.upload(admin, 1, "photo.png", camera=1); env.upload(admin, 2, "south.png")
    admin.post("/incidents/1/assign", data={"user_id": 2}); admin.post("/incidents/1/actions", data={"text": "Toolbox talk"}); admin.post("/incidents/1/comment", data={"text": "checked"})
    yield w
    mp.undo()

def crawl(client, start="/"):
    seen, queue, bad = set(), [start], []
    while queue and len(seen) < 300:
        url = queue.pop(0)
        if url in seen: continue
        seen.add(url); r = client.get(url)
        if r.status_code != 200: bad.append((url, r.status_code)); continue
        if "html" not in r.mimetype: continue
        for ref in re.findall(r'(?:href|src)="(/[^"#]*)"', r.data.decode()):
            ref = ref.replace("&amp;", "&")
            if not ref.startswith(SKIP) and ref not in seen: queue.append(ref)
    return seen, bad

def form_posts(client, urls):
    """Every <form method=post> action on the pages must match a route that accepts POST."""
    adapter, missing = flask_app.app.url_map.bind("localhost"), []
    for url in urls:
        r = client.get(url)
        if "html" not in r.mimetype: continue
        html = r.data.decode()
        for action in set(re.findall(r'<form[^>]*method="post"[^>]*action="([^"]+)"', html)) | set(re.findall(r'<form[^>]*action="([^"]+)"[^>]*method="post"', html)):
            try: adapter.match(action.split("?")[0], method="POST")
            except HTTPException as error: missing.append((url, action, error.code))
    return missing

@pytest.mark.parametrize("role", ["admin", "manager", "safety", "operator", "client"])
def test_every_visible_link_works_and_every_form_has_a_route(world, role):
    seen, bad = crawl(world[role]); assert bad == [], f"{role}: broken or forbidden links {bad}"
    assert len(seen) > (12 if role in ("admin", "manager", "safety") else 6), f"{role} reached only {len(seen)} pages"
    assert form_posts(world[role], sorted(seen)) == []

def test_the_crawl_really_covers_the_main_features(world):
    seen, _ = crawl(world["admin"]); text = " ".join(sorted(seen))
    for part in ("/sites", "/cameras/1", "/workers", "/workers/1", "/workers.csv", "/zones/1", "/incidents/1", "/reports/1", "/reports/1.pdf", "/reports.pdf", "/evidence/incident/1", "/evidence/person/1", "/notifications", "/users", "/settings"): assert part in text, part

def test_role_menus_never_link_to_pages_the_role_cannot_open(world):
    for role in ("manager", "safety", "operator", "client"):
        nav = world[role].get("/").data.decode().split("<nav>")[1].split("</nav>")[0]
        for href in re.findall(r'href="(/[^"]*)"', nav): assert world[role].get(href).status_code == 200, (role, href)

def test_unauthenticated_users_are_sent_to_login_and_api_needs_tokens(world):
    anon = flask_app.app.test_client()
    for url in ("/", "/sites", "/reports", "/reports.pdf", "/workers.csv", "/incidents/1", "/zones", "/cameras", "/evidence/incident/1", "/evidence/person/1", "/notifications"):
        r = anon.get(url); assert r.status_code == 302 and "/login" in r.location, url
    assert anon.post("/api/cameras/1/frame", data=b"x").status_code == 401 and anon.post("/api/cameras/1/offline").status_code == 401
    assert anon.post("/api/cron/camera-check").status_code == 404                                                       # no CRON_TOKEN configured: the endpoint does not exist

def test_cross_organization_access_is_refused_everywhere(world):
    other = flask_app.app.test_client(); other.post("/register", data={"org": "intruder", "email": "i@x.com", "password": PW})
    for url in ("/reports/1", "/reports/1.pdf", "/incidents/1", "/evidence/incident/1", "/evidence/analysis/1", "/evidence/person/1", "/workers/1", "/zones/1", "/cameras/1", "/cameras/1/snapshot.jpg"): assert other.get(url).status_code == 404, url
    for page in ("/", "/sites", "/workers", "/incidents", "/reports", "/zones", "/cameras", "/notifications", "/workers.csv", "/search?q=north"): assert b"North" not in other.get(page).data and b"photo.png" not in other.get(page).data, page
    assert b"North" not in other.get("/reports.pdf").data

def test_error_pages_do_not_leak(world):
    r = world["admin"].get("/does-not-exist"); assert r.status_code == 404 and b"Traceback" not in r.data and b"flask" not in r.data.lower()
    assert world["admin"].get("/incidents/99999").status_code == 404 and world["admin"].get("/zones/99999").status_code == 404
