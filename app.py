import io, math, os, tempfile, time
from datetime import datetime, timezone
from functools import wraps
import cv2, numpy as np
from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for
from flask_login import LoginManager, UserMixin, current_user, login_required, login_user, logout_user
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import CSRFProtect
from fpdf import FPDF
from werkzeug.security import check_password_hash, generate_password_hash
import detector
from mailer import send_alert

app = Flask(__name__)
def db_url(raw):
    """Name the installed PostgreSQL driver explicitly (newer SQLAlchemy defaults to a different one)."""
    for prefix in ("postgres://", "postgresql://"):
        if raw.startswith(prefix): return "postgresql+psycopg2://" + raw[len(prefix):]
    return raw
url = db_url(os.getenv("DATABASE_URL", "sqlite:///vision360.db"))
prod = bool(os.getenv("RENDER"))
app.config.update(SQLALCHEMY_DATABASE_URI=url, SECRET_KEY=os.environ["SECRET_KEY"] if prod else "dev-only",
                  MAX_CONTENT_LENGTH=50 * 1024 * 1024, SESSION_COOKIE_SECURE=prod, SESSION_COOKIE_SAMESITE="Lax")
db = SQLAlchemy(app); csrf = CSRFProtect(app); login = LoginManager(app); login.login_view = "signin"
ROLES = ["admin", "manager", "safety", "operator", "client"]
STATUSES = ["Open", "Under Review", "Assigned", "Resolved", "Closed"]
now = lambda: datetime.now(timezone.utc).replace(tzinfo=None)
Col, Int, Str, Fk = db.Column, db.Integer, db.String, db.ForeignKey

class User(UserMixin, db.Model):
    id = Col(Int, primary_key=True); org = Col(Str(100), nullable=False); email = Col(Str(200), unique=True, nullable=False)
    password = Col(Str(300)); role = Col(Str(20)); site_id = Col(Int)  # clients see only this site
class Site(db.Model):
    id = Col(Int, primary_key=True); org = Col(Str(100)); name = Col(Str(150))
class Analysis(db.Model):
    id = Col(Int, primary_key=True); site_id = Col(Fk("site.id")); filename = Col(Str(200)); created = Col(db.DateTime, default=now)
    total = Col(Int); compliant = Col(Int); non_compliant = Col(Int); uncertain = Col(Int); engine = Col(Str(100))
    evidence = db.deferred(Col(db.LargeBinary)); site = db.relationship(Site)
class PersonResult(db.Model):  # one row per detected worker (new table; existing data is untouched)
    id = Col(Int, primary_key=True); analysis_id = Col(Fk("analysis.id"), index=True); number = Col(Int)
    confidence = Col(db.Float); status = Col(Str(20)); frame_time = Col(Str(20))
    helmet = Col(Str(10)); vest = Col(Str(10)); gloves = Col(Str(10)); boots = Col(Str(10))  # yes/no/unknown, NULL = not supported
    x = Col(Int); y = Col(Int); w = Col(Int); h = Col(Int); evidence = db.deferred(Col(db.LargeBinary))
    analysis = db.relationship(Analysis, backref=db.backref("persons", order_by="PersonResult.number"))
class FrameResult(db.Model):  # one row per analyzed video frame (new table)
    id = Col(Int, primary_key=True); analysis_id = Col(Fk("analysis.id"), index=True); frame_time = Col(Str(20))
    people = Col(Int); compliant = Col(Int); non_compliant = Col(Int); uncertain = Col(Int)
    analysis = db.relationship(Analysis, backref=db.backref("frames", order_by="FrameResult.id"))
class Incident(db.Model):
    id = Col(Int, primary_key=True); analysis_id = Col(Fk("analysis.id")); title = Col(Str(150)); severity = Col(Str(20))
    status = Col(Str(20), default="Open"); video_time = Col(Str(20)); history = Col(db.Text, default="")
    evidence = db.deferred(Col(db.LargeBinary)); analysis = db.relationship(Analysis, backref="incidents")
class Notification(db.Model):
    id = Col(Int, primary_key=True); user_id = Col(Fk("user.id")); message = Col(Str(300)); email_status = Col(Str(60)); created = Col(db.DateTime, default=now)

@login.user_loader
def load(i): return db.session.get(User, int(i))

def roles(*allowed):
    def deco(f):
        @wraps(f)
        @login_required
        def inner(*a, **k):
            if current_user.role not in allowed: abort(403)
            return f(*a, **k)
        return inner
    return deco

class SiteStaff(db.Model):  # managers and safety officers with rows here see only those sites; none means all sites
    id = Col(Int, primary_key=True); user_id = Col(Int, Fk("user.id"), index=True); site_id = Col(Int, Fk("site.id"))
def my_sites():
    q = Site.query.filter_by(org=current_user.org)
    if current_user.role in ("manager", "safety"):
        assigned = [s.site_id for s in SiteStaff.query.filter_by(user_id=current_user.id)]
        return q.filter(Site.id.in_(assigned)) if assigned else q
    return q.filter_by(id=current_user.site_id) if current_user.role == "client" else q
def site_ids(): return [s.id for s in my_sites()]
def owned(model, i):
    obj = db.get_or_404(model, i)
    a = obj if model is Analysis else obj.analysis
    if a.site_id not in site_ids(): abort(404)
    return obj

def clip(model, field, text):
    """Fit text to its column; PostgreSQL rejects longer values."""
    return text[:getattr(model, field).type.length]

def notify(site, text, image=None, email=True):
    for u in User.query.filter(User.org == site.org, User.role.in_(["admin", "manager", "safety", "client"])):
        if u.role == "client" and u.site_id != site.id: continue
        db.session.add(Notification(user_id=u.id, message=clip(Notification, "message", text), email_status=send_alert(u.email, "VISION360 AI - Construction Safety Alert", text, image) if email else "in-app only"))

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form; org, email = f["org"].strip(), f["email"].strip().lower()
        if len(f["password"]) < 8 or not org: flash("Enter an organization and a password of 8+ characters.")
        elif len(org) > 100 or len(email) > 200: flash("Organization names are limited to 100 characters and emails to 200.")
        elif User.query.filter((User.email == email) | (User.org == org)).first(): flash("That email or organization already exists.")
        else:
            u = User(org=org, email=email, role="admin", password=generate_password_hash(f["password"]))
            db.session.add(u); db.session.commit(); login_user(u); return redirect("/")
    return render_template("auth.html", register=True)

FAILED_LOGINS, LOGIN_LIMIT, LOGIN_WINDOW = {}, 5, 900      # in memory, per worker: 5 failures per email and address in 15 minutes

@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff"); response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin"); response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if prod: response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return response

@app.route("/login", methods=["GET", "POST"])
def signin():
    if request.method == "POST":
        email, key = request.form["email"].strip().lower(), request.form["email"].strip().lower() + "|" + (request.remote_addr or "")
        recent = [t for t in FAILED_LOGINS.get(key, []) if time.time() - t < LOGIN_WINDOW]
        if len(recent) >= LOGIN_LIMIT:
            FAILED_LOGINS[key] = recent; flash("Too many failed attempts. Wait 15 minutes and try again."); return render_template("auth.html", register=False), 429
        u = User.query.filter_by(email=email).first()
        if u and check_password_hash(u.password, request.form["password"]): FAILED_LOGINS.pop(key, None); login_user(u); return redirect("/")
        FAILED_LOGINS[key] = recent + [time.time()]; flash("Email or password is incorrect.")
    return render_template("auth.html", register=False)

@app.post("/logout")
def signout(): logout_user(); return redirect("/login")

@app.route("/")
@login_required
def dashboard():
    import ui
    return ui.dashboard()

@app.post("/sites")
@roles("admin", "manager")
def add_site():
    name = clip(Site, "name", request.form["name"].strip())
    if name: db.session.add(Site(org=current_user.org, name=name)); db.session.commit()
    else: flash("Enter a site name.")
    return redirect("/")

@app.post("/users")
@roles("admin")
def add_user():
    f = request.form; email, role = f["email"].strip().lower(), f["role"]
    site = my_sites().filter_by(id=f.get("site_id", type=int)).first()
    if role not in ROLES or len(email) > 200 or len(f["password"]) < 8 or User.query.filter_by(email=email).first() or (role == "client" and not site):
        flash("Check the email, password (8+ characters) and the client's site.")
    else:
        db.session.add(User(org=current_user.org, email=email, role=role, site_id=site.id if site else None, password=generate_password_hash(f["password"])))
        db.session.commit(); flash("User added.")
    return redirect("/")

def frames(upload):
    """Yield (timestamp, frame). Videos are sampled every 2 seconds."""
    ext = upload.filename.rsplit(".", 1)[-1].lower()
    if ext in ("jpg", "jpeg", "png"):
        img = cv2.imdecode(np.frombuffer(upload.read(), np.uint8), cv2.IMREAD_COLOR)
        if img is not None: yield "", img
    elif ext == "mp4":
        with tempfile.TemporaryDirectory() as folder:       # works on every operating system
            path = os.path.join(folder, "clip.mp4"); upload.save(path); cap = cv2.VideoCapture(path)
            try:
                fps, total = cap.get(cv2.CAP_PROP_FPS) or 25, cap.get(cv2.CAP_PROP_FRAME_COUNT); limit = max(1, int(os.getenv("MAX_FRAMES", 30)))
                duration = total / fps if total and total > 0 else 0
                planned = min(limit, max(1, math.ceil(duration / 2))) if duration else limit      # frames spread over the WHOLE clip, at least every 2 s up to MAX_FRAMES
                step = duration / planned if duration else 2
                for n in range(planned):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * step * fps)); ok, img = cap.read()
                    if not ok: break
                    yield f"{int(n * step) // 60:02d}:{int(n * step) % 60:02d}", img
            finally: cap.release()

def crop(img, box, side=240):
    """JPEG of one worker (with a 10% margin) from the original frame."""
    x, y, w, h = box; mx, my = int(w * .1), int(h * .1)
    part = img[max(0, y - my):y + h + my, max(0, x - mx):x + w + mx]
    if part.size == 0: return None
    scale = min(1, side / max(part.shape[:2]))
    return cv2.imencode(".jpg", cv2.resize(part, None, fx=scale, fy=scale) if scale < 1 else part)[1].tobytes()

@app.post("/analyze")
@roles("admin", "manager", "safety", "operator")
def analyze():
    site = my_sites().filter_by(id=request.form.get("site_id", type=int)).first_or_404()
    upload = request.files["file"]; peak = None; violations = {}; peak_img = peak_stamp = None; frame_stats = []; extra = {}
    import zones; zone_cam = zones.valid_camera(site, request.form.get("camera_id", type=int))
    try:
        for stamp, img in frames(upload):
            r = detector.analyze(img)
            frame_stats.append((stamp, [p["status"] for p in r["people"]])); zones.keep_best(extra, zones.scan_frame(site, zone_cam, img, r, stamp))
            if peak is None or len(r["people"]) > len(peak["people"]): peak, peak_img, peak_stamp = r, img, stamp
            for item in detector.REQUIRED:
                count = sum(p["ppe"].get(item) == "no" for p in r["people"])
                if count > violations.get(item, (0,))[0]: violations[item] = (count, stamp, r["image"], [(p["number"], p["confidence"]) for p in r["people"] if p["ppe"].get(item) == "no"])
    except Exception:
        app.logger.exception("analysis failed"); peak = None
    if peak is None:
        flash("Analysis failed. Use a valid JPG, PNG or MP4 and check the model settings."); return redirect("/")
    count = lambda s: sum(p["status"] == s for p in peak["people"])
    a = Analysis(site=site, filename=clip(Analysis, "filename", upload.filename), total=len(peak["people"]), compliant=count("compliant"),
                 non_compliant=count("non_compliant"), uncertain=count("uncertain"), engine=clip(Analysis, "engine", peak["engine"]), evidence=peak["image"])
    db.session.add(a)
    import ui
    camera = db.session.get(ui.Camera, request.form.get("camera_id", type=int)) if request.form.get("camera_id", type=int) else None
    if camera and camera.org == current_user.org and camera.site_id == site.id:
        db.session.flush(); db.session.add(ui.AnalysisCamera(analysis_id=a.id, camera_id=camera.id))
    if len(frame_stats) > 1 or frame_stats[0][0]:  # videos only
        for stamp, states in frame_stats:
            db.session.add(FrameResult(analysis=a, frame_time=stamp, people=len(states), compliant=states.count("compliant"),
                                       non_compliant=states.count("non_compliant"), uncertain=states.count("uncertain")))
    for p in peak["people"]:
        db.session.add(PersonResult(analysis=a, number=p["number"], confidence=p["confidence"], status=p["status"], frame_time=peak_stamp,
                                    x=p["box"][0], y=p["box"][1], w=p["box"][2], h=p["box"][3], evidence=crop(peak_img, p["box"]),
                                    **{k: p["ppe"].get(k) for k in ("helmet", "vest", "gloves", "boots")}))
    import incidents
    for item, (num, stamp, image, workers) in violations.items():
        incidents.handle_violation(a, site, item, num, stamp, image, workers)
    zones.raise_all(a, site, extra)
    notify(site, f"{site.name}: analysis of {a.filename} completed.", email=False)
    db.session.commit()
    return redirect(url_for("report", i=a.id))

@app.route("/reports/<int:i>")
@login_required
def report(i): return render_template("report.html", a=owned(Analysis, i))

@app.route("/evidence/<kind>/<int:i>")
@login_required
def evidence(kind, i):
    if kind not in ("incident", "analysis", "person"): abort(404)
    obj = owned({"incident": Incident, "person": PersonResult}.get(kind, Analysis), i)
    if not obj.evidence: abort(404)
    return send_file(io.BytesIO(obj.evidence), mimetype="image/jpeg")

@app.route("/reports/<int:i>.pdf")
@login_required
def pdf(i):
    import reports
    return reports.analysis_pdf(owned(Analysis, i))

@app.post("/incidents/<int:i>")
@roles("admin", "manager", "safety")
def update_incident(i):
    x = owned(Incident, i); status = request.form["status"]
    if status not in STATUSES: abort(400)
    x.status = status
    x.history += f"{now():%Y-%m-%d %H:%M} {current_user.email}: {status}. {request.form.get('comment', '')[:300]}\n"
    if status == "Resolved": notify(x.analysis.site, f"Incident #{x.id} resolved: {x.title}")
    db.session.commit(); return redirect(url_for("report", i=x.analysis_id))

import ui  # noqa: E402  registers the pages and their tables
with app.app_context(): db.create_all()
