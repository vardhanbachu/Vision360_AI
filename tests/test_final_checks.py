"""Final-release checks: video coverage, throttling, headers, configuration files and documentation consistency."""
import io, os, re, sys
os.environ["DATABASE_URL"] = "sqlite://"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests")); sys.path.insert(0, ROOT)
import cv2, numpy as np, pytest
import app as flask_app, person_detector as pd
from helpers import ONE

def test_long_videos_are_sampled_across_the_whole_clip(monkeypatch, tmp_path):   # stand-in person detection; real video decoding and seeking
    monkeypatch.setattr(pd, "detect_people", lambda img: ONE)
    for key in list(os.environ):
        if key.startswith(("PERSON_", "PPE_", "BREVO_", "SMTP_")): monkeypatch.delenv(key)
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    c = flask_app.app.test_client(); c.post("/register", data={"org": "vid", "email": "v@x.com", "password": "password123"}); c.post("/sites", data={"name": "S"})
    path = tmp_path / "long.mp4"; out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 1, (64, 48))
    for _ in range(150): out.write(np.zeros((48, 64, 3), np.uint8))           # a 150-second clip
    out.release()
    page = c.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(path.read_bytes()), "long.mp4")}, follow_redirects=True).data.decode()
    with flask_app.app.app_context(): times = [f.frame_time for f in flask_app.FrameResult.query.order_by(flask_app.FrameResult.id)]
    assert len(times) == 30 and times[0] == "00:00" and times[-1] >= "02:15" and times == sorted(times)      # the old code stopped at 00:58
    assert "30 frames sampled evenly from 00:00 to" in page and "not analyzed" in page

def test_render_configuration_is_complete_and_has_no_secrets():
    text = open(os.path.join(ROOT, "render.yaml")).read()
    for key in ("SECRET_KEY", "DATABASE_URL", "CAMERA_ENCRYPTION_KEY", "SITE_URL", "BREVO_API_KEY", "MAIL_FROM_EMAIL", "PERSON_MODEL"): assert key in text, key
    assert "gunicorn app:app" in text and "download_models.py" in text and "plan: free" in text
    assert not re.search(r"(xkeysib|xsmtpsib|-----BEGIN|postgres(ql)?://\w+:\w+@)", text)

def test_env_example_lists_every_setting_with_placeholders_only():
    example = open(os.path.join(ROOT, ".env.example")).read(); used = set()
    for name in os.listdir(ROOT):
        if name.endswith(".py"): used |= set(re.findall(r'(?:getenv|number)\("([A-Z_]+)"', open(os.path.join(ROOT, name)).read()))
    missing = sorted(k for k in used if k not in example and k not in ("RENDER", "RTSP_TEST_URL"))
    assert missing == [], missing
    assert not re.search(r"(xkeysib|xsmtpsib|-----BEGIN|://\w+:[^<\s]+@)", example) and "<" in example

def test_documentation_exists_and_matches_the_code():
    docs = os.path.join(ROOT, "docs")
    for name in ("INSTALLATION_GUIDE", "RENDER_DEPLOYMENT", "DATABASE_SETUP", "CAMERA_INTEGRATION", "AI_MODEL_DOCUMENTATION", "USER_GUIDE", "SECURITY_DOCUMENTATION", "TESTING_GUIDE", "TROUBLESHOOTING", "FINAL_PROJECT_REPORT"):
        assert os.path.getsize(os.path.join(docs, name + ".md")) > 1500, name
    ai = open(os.path.join(docs, "AI_MODEL_DOCUMENTATION.md")).read()
    for part in ("AGPL", "CC BY 4.0", "be9cf5411f135710", "Gloves", "Smoking", "Not available"): assert part in ai, part
    sha = re.search(r'"ppe_yolo26s": \(.*?"([0-9a-f]{64})"', open(os.path.join(ROOT, "scripts", "download_models.py")).read(), re.S).group(1)
    assert sha.startswith("be9cf5411f135710") and sha in ai
    assert "@@" not in "".join(open(os.path.join(docs, f)).read() for f in os.listdir(docs)) and "{{" not in open(os.path.join(ROOT, "README.md")).read()

def test_the_repository_ignores_secrets_databases_and_models():
    ignored = open(os.path.join(ROOT, ".gitignore")).read()
    for pattern in (".env", ".venv/", "__pycache__/", ".DS_Store", "*.db", "instance/", "*.onnx"): assert pattern in ignored, pattern

def test_login_is_throttled_after_repeated_failures_and_other_accounts_are_unaffected():
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    flask_app.FAILED_LOGINS.clear()
    c = flask_app.app.test_client(); c.post("/register", data={"org": "thr", "email": "t@x.com", "password": "password123"})
    other = flask_app.app.test_client(); other.post("/register", data={"org": "thr2", "email": "u@x.com", "password": "password123"})
    guest = flask_app.app.test_client()
    for _ in range(5): assert guest.post("/login", data={"email": "t@x.com", "password": "wrong"}).status_code == 200
    blocked = guest.post("/login", data={"email": "t@x.com", "password": "password123"}); assert blocked.status_code == 429 and b"Too many failed attempts" in blocked.data     # even the right password waits
    assert flask_app.app.test_client().post("/login", data={"email": "u@x.com", "password": "password123"}).status_code == 302
    flask_app.FAILED_LOGINS.clear(); assert flask_app.app.test_client().post("/login", data={"email": "t@x.com", "password": "password123"}).status_code == 302

def test_security_headers_are_set():
    r = flask_app.app.test_client().get("/login")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY" and r.headers["Referrer-Policy"] == "same-origin" and "camera=()" in r.headers["Permissions-Policy"]
