import os, sys
os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import io, cv2, numpy as np, pytest
import app as flask_app, mailer

@pytest.mark.parametrize("settings", [{}, {"SMTP_FROM": "a@x.com"}, {"SMTP_USER": "u", "SMTP_PASSWORD": "p"},
                                      {"SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "a@x.com", "SMTP_PORT": "abc"}])
def test_bad_mail_settings_never_raise(monkeypatch, settings):
    for key in ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"): monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("SMTP_HOST", "localhost")
    for key, value in settings.items(): monkeypatch.setenv(key, value)
    assert mailer.send_mail("b@x.com", "hello") in ("failed", "not configured: settings missing")

def test_database_url_names_the_installed_driver():
    f = flask_app.db_url
    assert f("postgres://u@h/d") == f("postgresql://u@h/d") == "postgresql+psycopg2://u@h/d"
    assert f("sqlite:///x.db") == "sqlite:///x.db" and f("postgresql+psycopg2://u@h/d") == "postgresql+psycopg2://u@h/d"

def test_long_values_fit_their_columns(monkeypatch):
    monkeypatch.setenv("PERSON_MODEL", "none")
    flask_app.app.config["WTF_CSRF_ENABLED"] = False
    with flask_app.app.app_context(): flask_app.db.drop_all(); flask_app.db.create_all()
    c = flask_app.app.test_client()
    assert b"limited to 100" in c.post("/register", data={"org": "o" * 101, "email": "o@x.com", "password": "password123"}).data
    c.post("/register", data={"org": "p0", "email": "p0@x.com", "password": "password123"})
    c.post("/sites", data={"name": "S" * 400})
    png = cv2.imencode(".png", np.zeros((200, 200, 3), np.uint8))[1].tobytes()
    c.post("/analyze", data={"site_id": 1, "file": (io.BytesIO(png), "f" * 400 + ".png")})
    with flask_app.app.app_context():
        assert len(flask_app.Site.query.one().name) == 150 and len(flask_app.Analysis.query.one().filename) <= 200
        assert all(len(n.message) <= 300 for n in flask_app.Notification.query)
