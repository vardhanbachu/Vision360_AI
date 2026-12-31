"""Worker-level records. Detections below are stand-ins for the models, so these tests check storage and display, not accuracy."""
import io, os, subprocess, sys, textwrap
os.environ["DATABASE_URL"] = "sqlite://"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import cv2, numpy as np, pytest
import app as flask_app, detector, person_detector as pd

BOXES = [((100, 50, 200, 400), 0.91), ((450, 60, 180, 380), 0.77)]
HEAD1, TORSO1, TORSO2 = [170, 60, 60, 50], [170, 200, 60, 80], [500, 190, 60, 80]

@pytest.fixture
def client(monkeypatch):
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_")): monkeypatch.delenv(key)
    monkeypatch.setattr(pd, "detect_people", lambda img: BOXES)
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context():
        flask_app.db.drop_all(); flask_app.db.create_all()
    c = flask_app.app.test_client()
    c.post("/register", data={"org": "w", "email": "w@x.com", "password": "password123"}); c.post("/sites", data={"name": "Site"})
    return c

def png(): return cv2.imencode(".png", np.full((600, 800, 3), 90, np.uint8))[1].tobytes()
def upload(c, data=None, name="t.png"): return c.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(data or png()), name)}, follow_redirects=True)
def ppe(monkeypatch, found, classes):
    monkeypatch.setattr(detector, "model_path", lambda: "stand-in")
    monkeypatch.setattr(detector, "yolo", lambda img, path, conf=None: (found, classes))

def test_workers_saved_with_yes_no_unknown_and_unsupported_items(client, monkeypatch):
    ppe(monkeypatch, [("nohardhat", HEAD1, .9), ("safetyvest", TORSO1, .9), ("safetyvest", TORSO2, .9)], ["person", "nohardhat", "hardhat", "safetyvest"])
    page = upload(client).data.decode()
    with flask_app.app.app_context():
        rows = flask_app.PersonResult.query.order_by(flask_app.PersonResult.number).all()
        assert [(r.number, r.helmet, r.vest, r.gloves, r.boots, r.status) for r in rows] == [
            (1, "no", "yes", None, None, "non_compliant"), (2, "unknown", "yes", None, None, "uncertain")]
        assert rows[0].confidence == pytest.approx(0.91) and rows[0].frame_time == "" and rows[0].evidence[:2] == b"\xff\xd8"
    assert "Worker-wise results" in page and "Missing helmet: 1." in page and "Not supported" in page and "0.77" in page
    assert "/evidence/person/1" in page and client.get("/evidence/person/1").mimetype == "image/jpeg"

def test_gloves_and_boots_appear_only_when_the_model_supports_them(client, monkeypatch):
    ppe(monkeypatch, [("nogloves", [180, 200, 30, 30], .9)], ["person", "gloves", "nogloves", "boots", "hardhat", "safetyvest"])
    upload(client)
    with flask_app.app.app_context():
        r = flask_app.PersonResult.query.filter_by(number=1).one()
        assert (r.gloves, r.boots) == ("no", "unknown") and r.helmet == "unknown"

def test_no_ppe_model_gives_unsupported_everywhere(client):
    page = upload(client).data.decode()
    with flask_app.app.app_context():
        assert {(r.helmet, r.vest, r.gloves, r.boots, r.status) for r in flask_app.PersonResult.query} == {(None, None, None, None, "uncertain")}
    assert "Not supported" in page and "Missing helmet" not in page

def test_video_rows_carry_the_timestamp_of_the_busiest_frame(client, monkeypatch, tmp_path):
    calls = iter(range(100))
    monkeypatch.setattr(pd, "detect_people", lambda img: BOXES if next(calls) == 2 else BOXES[:1])
    path = tmp_path / "v.mp4"; out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 2, (320, 240))
    for _ in range(14): out.write(np.zeros((240, 320, 3), np.uint8))
    out.release()
    page = upload(client, path.read_bytes(), "v.mp4").data.decode()
    with flask_app.app.app_context():
        busiest = flask_app.FrameResult.query.order_by(flask_app.FrameResult.id).all()[2].frame_time    # the label is the sampled position in the clip, as OpenCV reports it
        assert {r.frame_time for r in flask_app.PersonResult.query} == {busiest} and flask_app.PersonResult.query.count() == 2
    assert "<th>Time</th>" in page and busiest in page

def test_pdf_lists_workers(client, monkeypatch):
    upload(client)
    pdf = client.get("/reports/1.pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")

def test_other_organizations_cannot_see_worker_evidence(client):
    upload(client)
    other = flask_app.app.test_client()
    other.post("/register", data={"org": "x", "email": "x@x.com", "password": "password123"})
    assert other.get("/evidence/person/1").status_code == 404 and other.get("/reports/1").status_code == 404
    assert client.get("/evidence/person/999").status_code == 404 and client.get("/evidence/other/1").status_code == 404

def test_existing_database_is_upgraded_without_losing_data(tmp_path):
    db = tmp_path / "old.db"
    script = textwrap.dedent(f"""
        import sqlite3, sys
        c = sqlite3.connect({str(db)!r})
        c.executescript('''
        create table user (id integer primary key, org varchar(100) not null, email varchar(200) unique not null, password varchar(300), role varchar(20), site_id integer);
        create table site (id integer primary key, org varchar(100), name varchar(150));
        create table analysis (id integer primary key, site_id integer, filename varchar(200), created datetime, total integer, compliant integer, non_compliant integer, uncertain integer, engine varchar(100), evidence blob);
        create table incident (id integer primary key, analysis_id integer, title varchar(150), severity varchar(20), status varchar(20), video_time varchar(20), history text, evidence blob);
        create table notification (id integer primary key, user_id integer, message varchar(300), email_status varchar(60), created datetime);
        ''')
        import cv2, numpy as np
        c.execute("insert into analysis values (1, 1, 'old.jpg', '2026-01-01 10:00:00', 3, 0, 0, 3, 'YOLOX-S', ?)", (cv2.imencode('.jpg', np.zeros((20, 20, 3), np.uint8))[1].tobytes(),))
        c.execute("insert into site values (1, 'o', 'Old site')")
        c.commit()
        sys.path.insert(0, {ROOT!r})
        import os; os.environ['DATABASE_URL'] = 'sqlite:///{db}'
        import app
        from werkzeug.security import generate_password_hash
        with app.app.app_context():
            app.db.session.add(app.User(org='o', email='o@x.com', role='admin', password=generate_password_hash('password123'))); app.db.session.commit()
        app.app.config['WTF_CSRF_ENABLED'] = False
        cl = app.app.test_client(); cl.post('/login', data={{'email': 'o@x.com', 'password': 'password123'}})
        page = cl.get('/reports/1').data.decode()
        assert 'old.jpg' in page and 'analyzed before worker records were saved' in page, page
        assert cl.get('/reports/1.pdf').status_code == 200 and cl.get('/').status_code == 200
        print('UPGRADE_OK')
    """)
    run = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert "UPGRADE_OK" in run.stdout, run.stderr[-800:]
