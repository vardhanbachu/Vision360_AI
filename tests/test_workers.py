"""Worker Monitoring. Detections are stand-ins for the models, so these tests check storage, filtering and access, not accuracy."""
import csv, io, os, sys
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cv2, numpy as np, pytest
import app as flask_app, detector, person_detector as pd

PW = "password123"
PEOPLE = [((100, 50, 200, 400), 0.91), ((450, 60, 180, 380), 0.77)]
def png(): return cv2.imencode(".png", np.full((600, 800, 3), 80, np.uint8))[1].tobytes()

@pytest.fixture
def world(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_")): monkeypatch.delenv(key)
    monkeypatch.setattr(pd, "detect_people", lambda img: PEOPLE)
    monkeypatch.setattr(detector, "model_path", lambda: "stand-in")
    monkeypatch.setattr(detector, "yolo", lambda img, p, conf=None: ([("nohardhat", [170, 60, 60, 50], .9), ("safetyvest", [170, 200, 60, 80], .9)], ["person", "nohardhat", "hardhat", "safetyvest"]))
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    admin = flask_app.app.test_client(); admin.post("/register", data={"org": "wk", "email": "a@x.com", "password": PW})
    admin.post("/sites", data={"name": "North"}); admin.post("/sites", data={"name": "South"})
    admin.post("/users", data={"email": "c@x.com", "password": PW, "role": "client", "site_id": 1})
    client = flask_app.app.test_client(); client.post("/login", data={"email": "c@x.com", "password": PW})
    admin.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(png()), "north.png")}); admin.post("/analyze", data={"site_id": 2, "file": (io.BytesIO(png()), "south.png")})
    return admin, client

def test_summary_counts_and_filters(world):
    admin, _ = world
    html = admin.get("/workers").data.decode()
    assert "Worker records" in html and "<b>4</b>" in html and "Missing helmet" in html and "Download CSV" in html
    assert "north.png" in admin.get("/workers?site=1").data.decode() and "south.png" not in admin.get("/workers?site=1").data.decode()
    assert "<b>2</b>" in admin.get("/workers?helmet=no").data.decode()                       # worker 1 in each upload
    assert "No worker records match" in admin.get("/workers?helmet=unsupported").data.decode()
    assert "No worker records match" in admin.get("/workers?kind=video").data.decode() and "north.png" in admin.get("/workers?kind=image").data.decode()
    assert "No worker records match" in admin.get("/workers?status=compliant").data.decode()
    assert "No worker records match" in admin.get("/workers?to=2000-01-01").data.decode() and "must look like" in admin.get("/workers?from=bad").data.decode()
    assert admin.get("/workers?status=<script>").status_code == 200 and "<script>" not in admin.get("/workers?status=<script>").data.decode()

def test_pagination(world):
    admin, _ = world
    with flask_app.app.app_context():
        for n in range(60): flask_app.db.session.add(flask_app.PersonResult(analysis_id=1, number=100 + n, status="uncertain"))
        flask_app.db.session.commit()
    first, second = admin.get("/workers").data.decode(), admin.get("/workers?page=2").data.decode()
    assert "Page 1 of 2" in first and "Next" in first and "Previous" not in first and "Page 2 of 2" in second and "Previous" in second
    assert admin.get("/workers?page=99").status_code == 200

def test_detail_page_and_isolation(world):
    admin, client = world
    html = admin.get("/workers/1").data.decode()
    assert "Worker detection #1" in html and "0.91" in html and "does not identify the person" in html and "/evidence/person/1" in html
    other = flask_app.app.test_client(); other.post("/register", data={"org": "x", "email": "x@x.com", "password": PW})
    assert other.get("/workers/1").status_code == 404 and other.get("/workers.csv").data.count(b"\n") == 1 and other.get("/workers/999").status_code == 404
    assert client.get("/workers/1").status_code == 403 and client.get("/workers.csv").status_code == 403

def test_csv_export_respects_filters_and_blocks_formula_injection(world):
    admin, _ = world
    rows = list(csv.reader(io.StringIO(admin.get("/workers.csv?site=1").data.decode())))
    assert rows[0][0] == "report_id" and len(rows) == 3 and {r[1] for r in rows[1:]} == {"north.png"} and {r[5] for r in rows[1:]} == {"no", "unknown"} and rows[1][7] == "not supported"
    with flask_app.app.app_context():
        flask_app.db.session.get(flask_app.Analysis, 1).filename = "=HYPERLINK(1)"; flask_app.db.session.commit()
    assert "'=HYPERLINK(1)" in admin.get("/workers.csv").data.decode() and admin.get("/workers.csv").mimetype == "text/csv"

def test_video_frames_are_stored_and_charted(world, monkeypatch, tmp_path):
    admin, _ = world
    calls = iter(range(100))
    monkeypatch.setattr(pd, "detect_people", lambda img: PEOPLE if next(calls) % 2 else PEOPLE[:1])
    path = tmp_path / "v.mp4"; out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 2, (320, 240))
    for _ in range(12): out.write(np.zeros((240, 320, 3), np.uint8))
    out.release()
    admin.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(path.read_bytes()), "clip.mp4")})
    with flask_app.app.app_context():
        frames = flask_app.FrameResult.query.filter_by(analysis_id=3).order_by(flask_app.FrameResult.id).all()
        assert [f.people for f in frames] == [1, 2, 1] and frames[1].frame_time == "00:02"
        assert flask_app.FrameResult.query.filter(flask_app.FrameResult.analysis_id.in_([1, 2])).count() == 0   # images have no frame rows
    page = admin.get("/reports/3").data.decode()
    assert "People per analyzed frame" in page and "not unique workers" in page and "People per analyzed frame" not in admin.get("/reports/1").data.decode()
    video = admin.get("/workers?kind=video").data.decode()
    assert "clip.mp4" in video and "00:02" in video and "north.png" not in video      # records come from the busiest frame
