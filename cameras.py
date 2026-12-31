"""Camera monitoring: encrypted credentials, honest connection tests, snapshots, analysis of captured frames,
an agent API for cameras on private networks, and disconnect/reconnect alerts. There is no continuous video streaming."""
import base64, hashlib, hmac, os, socket, secrets, urllib.parse
from datetime import timedelta
import cv2, numpy as np
from cryptography.fernet import Fernet, InvalidToken
from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from app import app, csrf, db, roles, now, clip, crop, site_ids, my_sites, Analysis, Notification, PersonResult, Site, User, Incident
import detector, ui
from incidents import recipients, handle_violation, NotificationMeta
from ui import Camera, AnalysisCamera, scope, when

Col, Int, Str, Fk = db.Column, db.Integer, db.String, db.ForeignKey
FIELD, MANAGE = ("admin", "manager", "safety", "operator"), ("admin", "manager")

class CameraSecret(db.Model):  # Fernet-encrypted username and password
    camera_id = Col(Int, Fk("camera.id"), primary_key=True); username = Col(db.Text); password = Col(db.Text)
class CameraHealth(db.Model):
    camera_id = Col(Int, Fk("camera.id"), primary_key=True); mode = Col(Str(10), default="direct"); enabled = Col(db.Boolean, default=True); token_hash = Col(Str(64))
    last_ok = Col(db.DateTime); last_ingest = Col(db.DateTime); failures = Col(Int, default=0); last_error = Col(Str(200)); last_alert = Col(db.DateTime)
    frame = db.deferred(Col(db.LargeBinary)); frame_at = Col(db.DateTime)
class CameraEvent(db.Model):
    id = Col(Int, primary_key=True); camera_id = Col(Int, Fk("camera.id"), index=True); kind = Col(Str(20)); text = Col(Str(300)); created = Col(db.DateTime, default=now)
class LiveCapture(db.Model):  # marks analyses made from a camera snapshot (as opposed to uploaded footage)
    analysis_id = Col(Int, Fk("analysis.id"), primary_key=True)

def number(name, default):
    try: return int(os.getenv(name, default))
    except ValueError: return default

def fernet():
    seed = os.getenv("CAMERA_ENCRYPTION_KEY") or app.config["SECRET_KEY"]
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(seed.encode()).digest()))

def stream_url(cam):
    """The address with the decrypted credentials inserted. Never log, store or display the result."""
    secret = db.session.get(CameraSecret, cam.id)
    if not secret or not secret.username: return cam.url
    f = fernet(); p = urllib.parse.urlparse(cam.url); q = lambda v: urllib.parse.quote(f.decrypt(v.encode()).decode(), safe="")
    return p._replace(netloc=f"{q(secret.username)}:{q(secret.password or '')}@{p.netloc}").geturl()

def health(cam):
    h = db.session.get(CameraHealth, cam.id)
    if not h: h = CameraHealth(camera_id=cam.id, mode="direct", enabled=True, failures=0); db.session.add(h)
    return h

def event(cam, kind, text): db.session.add(CameraEvent(camera_id=cam.id, kind=kind, text=clip(CameraEvent, "text", text)))

def mine(i):
    cam = db.get_or_404(Camera, i)
    if cam.site_id not in site_ids(): abort(404)
    return cam

def state(cam, h):
    """(label, css, note) describing what is really known, never more."""
    stale = timedelta(minutes=number("CAMERA_STALE_MINUTES", 5))
    if h and not h.enabled: return "Disabled", "warn", "Monitoring is switched off."
    if h and h.mode == "agent":
        if not h.last_ingest: return "Waiting for first frame from agent", "warn", ""
        if now() - h.last_ingest <= stale: return "Receiving frames from agent", "ok", f"Last frame {when(h.last_ingest)} UTC"
        return "No recent frames (agent offline?)", "bad", f"Last frame {when(h.last_ingest)} UTC. {h.last_error or ''}"
    return cam.status or "Not tested", "ok" if (cam.status or "").startswith("Connected") else "warn", cam.note or ""

def alert(cam, text, force=False):
    """In-app (and email, if configured) notice to the people responsible for the site. At most one per 30 minutes per camera."""
    h = health(cam)
    if not force and h.last_alert and now() - h.last_alert < timedelta(minutes=30): return
    h.last_alert = now()
    from mailer import send_alert
    for u in recipients(cam.site):
        if u.role == "client": continue
        db.session.add(Notification(user_id=u.id, message=clip(Notification, "message", text), email_status=send_alert(u.email, "VISION360 AI - Camera status", f"Site: {cam.site.name}\nCamera: {cam.name}\n{text}\nThis is an automatic status message.")))

def failed(cam, reason, kind="disconnected"):
    h = health(cam); was_ok = h.failures == 0 and (h.last_ok is not None or h.last_ingest is not None)
    h.failures = (h.failures or 0) + 1; h.last_error = clip(CameraHealth, "last_error", reason)
    event(cam, "failed", reason)
    if was_ok or h.failures == number("CAMERA_ALERT_AFTER", 3): alert(cam, f"Camera {cam.name} at {cam.site.name} is disconnected: {reason}")

def succeeded(cam):
    h = health(cam); back = (h.failures or 0) >= 1 and (h.last_ok or h.last_ingest)
    h.last_ok, h.failures, h.last_error = now(), 0, None
    if back: event(cam, "reconnected", "Camera is sending frames again."); alert(cam, f"Camera {cam.name} at {cam.site.name} is connected again.", force=True)

def decode(data):
    if not data or len(data) > 4_000_000: return None
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if img is None or img.shape[0] * img.shape[1] > 25_000_000: return None
    scale = 1920 / max(img.shape[:2]); return cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else img

def record(cam, img):
    """Run person and PPE detection on a captured frame and store it like any other analysis, tagged as a live capture."""
    site, r = cam.site, detector.analyze(img); people = r["people"]
    count = lambda s: sum(p["status"] == s for p in people)
    a = Analysis(site=site, filename=clip(Analysis, "filename", f"{cam.name} snapshot {now():%Y-%m-%d %H:%M} UTC"), total=len(people), compliant=count("compliant"),
                 non_compliant=count("non_compliant"), uncertain=count("uncertain"), engine=clip(Analysis, "engine", r["engine"]), evidence=r["image"])
    db.session.add(a); db.session.flush(); db.session.add(AnalysisCamera(analysis_id=a.id, camera_id=cam.id)); db.session.add(LiveCapture(analysis_id=a.id))
    for p in people:
        db.session.add(PersonResult(analysis=a, number=p["number"], confidence=p["confidence"], status=p["status"], frame_time="", x=p["box"][0], y=p["box"][1], w=p["box"][2], h=p["box"][3],
                                    evidence=crop(img, p["box"]), **{k: p["ppe"].get(k) for k in ("helmet", "vest", "gloves", "boots")}))
    found = []
    for item in detector.REQUIRED:
        bad = [(p["number"], p["confidence"]) for p in people if p["ppe"].get(item) == "no"]
        if bad: found.append(handle_violation(a, site, item, len(bad), "", r["image"], bad))
    import zones; best = {}; zones.keep_best(best, zones.scan_frame(site, cam.id, img, r)); zones.raise_all(a, site, best); found += list(best.values())
    event(cam, "captured", f"Analyzed a snapshot: {len(people)} people, {len(found)} violation type(s).")
    return a, found

@app.errorhandler(413)
def too_big(e): return "The upload is too large.", 413

bp = Blueprint("cameras", __name__)

@bp.route("/cameras")
@roles(*FIELD)
def index():
    rows = []
    for c in Camera.query.filter(Camera.org == current_user.org, Camera.site_id.in_(scope())):
        h = db.session.get(CameraHealth, c.id); label, css, note = state(c, h)
        rows.append(dict(id=c.id, name=c.name, site=c.site.name, url=c.url or "(reports through the agent)", status=label, css=css, note=note, mode=(h.mode if h else "direct"),
                         last=when((h.last_ingest if h and h.mode == "agent" else c.checked) or None) or "never", secure=bool(db.session.get(CameraSecret, c.id)),
                         checked=when(c.checked) or "never"))
    return render_template("cameras.html", cams=rows, sites=my_sites().all(), can_edit=current_user.role in MANAGE, can_test=current_user.role in ("admin", "manager", "operator"))

@bp.post("/cameras")
@roles(*MANAGE)
def add():
    f = request.form; site = my_sites().filter_by(id=f.get("site_id", type=int)).first_or_404(); url, agent = f.get("url", "").strip(), f.get("mode") == "agent"
    error = None if agent and not url else ui.camera_url_error(url)
    if not f.get("name", "").strip(): error = "Enter a camera name."
    elif agent and (f.get("username") or f.get("password")): error = "Credentials for agent cameras stay on the agent computer. Leave them empty."
    if error: flash(error); return redirect(url_for("cameras.index"))
    cam = Camera(org=current_user.org, site_id=site.id, name=clip(Camera, "name", f["name"].strip()), url=url[:500]); db.session.add(cam); db.session.flush()
    health(cam).mode = "agent" if agent else "direct"
    if f.get("username"):
        enc = fernet(); db.session.add(CameraSecret(camera_id=cam.id, username=enc.encrypt(f["username"].encode()).decode(), password=enc.encrypt(f.get("password", "").encode()).decode()))
    event(cam, "registered", f"Registered by {current_user.email}" + (" (agent mode)" if agent else ""))
    db.session.commit(); flash("Camera registered. " + ("Create an agent token and start the agent." if agent else "Run a connection test.")); return redirect(url_for("cameras.detail", i=cam.id))

def grab(cam):
    """One real frame from the camera, or (None, reason). Updates the stored status honestly."""
    try: url = stream_url(cam)
    except (InvalidToken, ValueError): return None, "The stored credentials cannot be decrypted (the encryption key changed). Register the camera again."
    error = ui.camera_url_error(cam.url)
    frame = None if error else ui.grab_frame(url)
    if frame is not None: return frame, f"{frame.shape[1]}x{frame.shape[0]} pixels"
    if error: return None, error
    p = urllib.parse.urlparse(cam.url); port = p.port or {"rtsp": 554, "rtsps": 322, "http": 80, "https": 443}[p.scheme]
    try: socket.create_connection((p.hostname, port), timeout=4).close()
    except socket.gaierror: return None, "The host name could not be resolved."
    except OSError: return None, f"Port {port} on {p.hostname} did not answer. A camera on a private network cannot be reached from this server: use the camera agent or a VPN."
    return None, "The camera answered but sent no video frame. Check the stream path, username and password, and that the camera uses a supported codec (H.264)."

@bp.post("/cameras/<int:i>/test")
@roles("admin", "manager", "operator")
def test(i):
    cam = mine(i); h = health(cam)
    if h.mode == "agent": flash("This camera reports through the agent. Start the agent to test it."); return redirect(url_for("cameras.detail", i=i))
    frame, note = grab(cam); cam.checked = now(); cam.note = note[:200]
    if frame is not None: cam.status = "Connected (frame received)"; event(cam, "tested", f"Connection test passed: {note}"); succeeded(cam)
    else: cam.status = "Not connected"; failed(cam, note); event(cam, "tested", "Connection test failed.")
    db.session.commit(); flash(("Connected: " if frame is not None else "Not connected: ") + note); return redirect(url_for("cameras.detail", i=i))

@bp.route("/cameras/<int:i>")
@roles(*FIELD)
def detail(i):
    cam = mine(i); h = db.session.get(CameraHealth, i); label, css, note = state(cam, h)
    rows = (db.session.query(Analysis, LiveCapture.analysis_id).join(AnalysisCamera, AnalysisCamera.analysis_id == Analysis.id).outerjoin(LiveCapture, LiveCapture.analysis_id == Analysis.id)
            .filter(AnalysisCamera.camera_id == i).order_by(Analysis.id.desc()).limit(30).all())
    incidents = Incident.query.join(AnalysisCamera, AnalysisCamera.analysis_id == Incident.analysis_id).filter(AnalysisCamera.camera_id == i).order_by(Incident.id.desc()).limit(30).all()
    return render_template("camera_detail.html", title=cam.name, cam=cam, h=h, label=label, css=css, note=note, rows=rows, incidents=incidents, when=when,
                           events=CameraEvent.query.filter_by(camera_id=i).order_by(CameraEvent.id.desc()).limit(30).all(), can_edit=current_user.role in MANAGE,
                           can_act=current_user.role in ("admin", "manager", "operator", "safety"), agent=bool(h and h.mode == "agent"), secure=bool(db.session.get(CameraSecret, i)))

@bp.route("/cameras/<int:i>/snapshot.jpg")
@roles(*FIELD)
def snapshot(i):
    """A real frame, never a placeholder. Direct cameras are read on demand (at most every few seconds); agent cameras show the latest frame the agent sent."""
    cam = mine(i); h = health(cam); wait = timedelta(seconds=number("CAMERA_SNAPSHOT_SECONDS", 3))
    if h.mode == "direct" and h.enabled and (not h.frame_at or now() - h.frame_at >= wait):
        frame, note = grab(cam); h.frame_at = now()
        if frame is not None: h.frame = cv2.imencode(".jpg", frame)[1].tobytes(); cam.status, cam.note, cam.checked = "Connected (frame received)", note, now(); succeeded(cam)
        else: h.frame = None; cam.status, cam.note, cam.checked = "Not connected", note[:200], now(); failed(cam, note)
        db.session.commit()
    if not h.frame or (h.mode == "agent" and h.frame_at and now() - h.frame_at > timedelta(minutes=number("CAMERA_STALE_MINUTES", 5))):
        return Response("No current frame from this camera.", status=503, mimetype="text/plain", headers={"Cache-Control": "no-store"})
    return Response(h.frame, mimetype="image/jpeg", headers={"Cache-Control": "no-store", "X-Frame-Time": h.frame_at.isoformat()})

@bp.post("/cameras/<int:i>/capture")
@roles("admin", "manager", "operator", "safety")
def capture(i):
    cam = mine(i); h = health(cam)
    if h.mode == "agent" or not h.enabled: flash("Capturing on demand works for enabled direct cameras. Agent cameras are analyzed when the agent sends frames."); return redirect(url_for("cameras.detail", i=i))
    frame, note = grab(cam)
    if frame is None: cam.status, cam.note, cam.checked = "Not connected", note[:200], now(); failed(cam, note); db.session.commit(); flash("No frame captured: " + note); return redirect(url_for("cameras.detail", i=i))
    cam.status, cam.note, cam.checked = "Connected (frame received)", note, now(); succeeded(cam); a, found = record(cam, frame); db.session.commit()
    flash(f"Captured and analyzed: {a.total} people, {len(found)} violation type(s)."); return redirect(url_for("report", i=a.id))

@bp.post("/cameras/<int:i>/enabled")
@roles(*MANAGE)
def toggle(i):
    cam = mine(i); h = health(cam); h.enabled = not h.enabled; event(cam, "enabled" if h.enabled else "disabled", f"{'Enabled' if h.enabled else 'Disabled'} by {current_user.email}"); db.session.commit(); return redirect(url_for("cameras.detail", i=i))

@bp.post("/cameras/<int:i>/token")
@roles(*MANAGE)
def token(i):
    cam = mine(i); h = health(cam); raw = secrets.token_urlsafe(32); h.mode, h.token_hash = "agent", hashlib.sha256(raw.encode()).hexdigest()
    event(cam, "token", f"Agent token created by {current_user.email}"); db.session.commit()
    flash(f"Agent token (shown once, copy it now): {raw}"); return redirect(url_for("cameras.detail", i=i))

def authorized(i):
    cam, h = db.session.get(Camera, i), db.session.get(CameraHealth, i)
    sent = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not cam or not h or not h.token_hash or not hmac.compare_digest(h.token_hash, hashlib.sha256(sent.encode()).hexdigest()): return None
    return cam

@csrf.exempt
@bp.post("/api/cameras/<int:i>/frame")
def ingest(i):
    cam = authorized(i)
    if not cam: return jsonify(error="invalid camera or token"), 401
    h = health(cam)
    if not h.enabled: return jsonify(error="camera is disabled"), 403
    if h.last_ingest and (now() - h.last_ingest).total_seconds() < number("CAMERA_MIN_INTERVAL", 2): return jsonify(error="too many frames; slow down"), 429
    if request.content_length and request.content_length > 4_000_000: return jsonify(error="frame too large"), 413
    img = decode(request.get_data())
    if img is None: return jsonify(error="not a valid JPEG or PNG frame"), 400
    h.last_ingest = now(); h.frame, h.frame_at = cv2.imencode(".jpg", img)[1].tobytes(), now(); succeeded(cam)
    a, found = record(cam, img); db.session.commit()
    return jsonify(analysis_id=a.id, people=a.total, violations=[i.title for i in found])

@csrf.exempt
@bp.post("/api/cameras/<int:i>/offline")
def offline(i):
    cam = authorized(i)
    if not cam: return jsonify(error="invalid camera or token"), 401
    h = health(cam); h.last_ingest = h.last_ingest  # an offline report never counts as a frame
    failed(cam, (request.get_json(silent=True) or {}).get("error", "The agent cannot read the camera.")[:150]); db.session.commit(); return jsonify(failures=h.failures)

@csrf.exempt
@bp.post("/api/cron/camera-check")
def check_stale():
    """Call from an external scheduler. Marks agent cameras that stopped sending frames and alerts once."""
    token = os.getenv("CRON_TOKEN")
    if not token: abort(404)
    if not hmac.compare_digest(token, request.headers.get("Authorization", "").removeprefix("Bearer ").strip()): return jsonify(error="unauthorized"), 401
    marked = []
    for h in CameraHealth.query.filter_by(mode="agent", enabled=True).filter(CameraHealth.token_hash.isnot(None)):
        cam = db.session.get(Camera, h.camera_id); ref = h.last_ingest or h.last_ok
        if cam and ref and now() - ref > timedelta(minutes=number("CAMERA_STALE_MINUTES", 5)):
            if h.failures == 0 or not h.last_alert: failed(cam, f"No frames since {when(ref)} UTC.")
            marked.append(cam.name)
    db.session.commit(); return jsonify(stale=marked)

app.register_blueprint(bp)
