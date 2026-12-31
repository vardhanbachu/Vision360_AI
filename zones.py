"""Restricted zones: polygons drawn on a camera or site view. A person is "in" a zone when the point at their feet lies inside it.
This is a rule applied to real AI person detections, not an AI judgement, and the app says so wherever it reports one."""
import json, math
import cv2, numpy as np
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_
from app import app, db, roles, now, clip, my_sites, site_ids, Analysis, Site
from incidents import LEVELS, open_incident
import hazards
from ui import Camera

Col, Int, Str, Fk = db.Column, db.Integer, db.String, db.ForeignKey
MANAGE, VIEW = ("admin", "manager"), ("admin", "manager", "safety")

class Zone(db.Model):
    id = Col(Int, primary_key=True); org = Col(Str(100)); site_id = Col(Int, Fk("site.id"), index=True); camera_id = Col(Int, Fk("camera.id"))
    name = Col(Str(150)); severity = Col(Str(10)); polygon = Col(db.Text); enabled = Col(db.Boolean, default=True)
    created = Col(db.DateTime, default=now); updated = Col(db.DateTime, default=now); updated_by = Col(Str(200))
    site = db.relationship(Site); camera = db.relationship(Camera)

def parse_polygon(text):
    """JSON list of [x, y] points, each between 0 and 1 (fractions of the frame). Raises ValueError when unusable."""
    try: pts = [[float(x), float(y)] for x, y in json.loads(text)]
    except (TypeError, ValueError, json.JSONDecodeError): raise ValueError("The zone outline could not be read. Draw it again.")
    if not 3 <= len(pts) <= 50: raise ValueError("A zone needs between 3 and 50 points.")
    if any(not (math.isfinite(x) and math.isfinite(y) and 0 <= x <= 1 and 0 <= y <= 1) for x, y in pts): raise ValueError("Zone points must lie inside the frame.")
    area = abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2
    if area < 0.001: raise ValueError("The zone is too small or has no area.")
    return pts

def inside(pts, x, y):
    """Even-odd rule, so concave outlines work."""
    hit = False
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1: hit = not hit
    return hit

def valid_camera(site, camera_id):
    cam = db.session.get(Camera, camera_id) if camera_id else None
    return cam.id if cam and cam.org == site.org and cam.site_id == site.id else None

def draw(jpeg, pts, shape, hit, name):
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR); h, w = shape[:2]
    poly = np.array([[int(x * w), int(y * h)] for x, y in pts], np.int32); layer = img.copy()
    cv2.fillPoly(layer, [poly], (40, 40, 220)); img = cv2.addWeighted(layer, 0.25, img, 0.75, 0); cv2.polylines(img, [poly], True, (40, 40, 220), 3)
    for p in hit:
        x, y = int(p["box"][0] + p["box"][2] / 2), int(p["box"][1] + p["box"][3]); cv2.circle(img, (x, y), 9, (0, 0, 255), -1); cv2.circle(img, (x, y), 11, (255, 255, 255), 2)
    cv2.putText(img, f"Restricted zone: {name}", (8, h - 12), 0, 0.6, (255, 255, 255), 3, cv2.LINE_AA); cv2.putText(img, f"Restricted zone: {name}", (8, h - 12), 0, 0.6, (40, 40, 220), 1, cv2.LINE_AA)
    return cv2.imencode(".jpg", img)[1].tobytes()

def scan_frame(site, camera_id, img, result, stamp=""):
    """Candidate findings for one frame: restricted-zone entries and results from any real hazard detectors. Nothing is invented."""
    found, h, w = [], img.shape[0], img.shape[1]
    q = Zone.query.filter(Zone.site_id == site.id, Zone.org == site.org, Zone.enabled.isnot(False)).filter(or_(Zone.camera_id.is_(None), Zone.camera_id == camera_id))
    for z in q:
        pts = json.loads(z.polygon); hit = [p for p in result["people"] if inside(pts, (p["box"][0] + p["box"][2] / 2) / w, (p["box"][1] + p["box"][3]) / h)]
        if hit: found.append(dict(vtype=f"restricted_zone_{z.id}", title=f"Restricted zone entry: {z.name} ({len(hit)})", level=z.severity, count=len(hit), stamp=stamp, image=draw(result["image"], pts, img.shape, hit, z.name),
                                  workers=[(p["number"], p["confidence"]) for p in hit], extra=f"Restricted zone: {z.name} (severity {z.severity}). Rule-based check applied to AI person detections.\n"))
    for r in hazards.run_all(img, result["people"]):
        found.append(dict(vtype=f"hazard_{r['key']}", title=f"{r['label']} ({r['count']})", level=r["severity"], count=r["count"], stamp=stamp, image=result["image"], workers=r.get("workers", []), extra=f"Detected by the {r['label']} model.\n"))
    return found

def raise_all(a, site, best):
    for c in best.values(): open_incident(a, site, c["vtype"], c["title"], c["level"], c["count"], c["stamp"], c["image"], c["workers"], c["extra"])

def keep_best(best, found):
    for c in found:
        if c["count"] > best.get(c["vtype"], {"count": 0})["count"]: best[c["vtype"]] = c

# ---------- pages ----------
bp = Blueprint("zones", __name__)

def mine(i):
    z = db.get_or_404(Zone, i)
    if z.org != current_user.org or z.site_id not in site_ids(): abort(404)
    return z

@bp.route("/zones")
@roles(*VIEW)
def index():
    zones = Zone.query.filter(Zone.org == current_user.org, Zone.site_id.in_(site_ids())).order_by(Zone.id).all()
    return render_template("zones.html", title="Restricted Zones", zones=zones, can_edit=current_user.role in MANAGE, status=hazards.status(), json=json)

@bp.route("/zones/new")
@roles(*MANAGE)
def new(): return editor(None)

@bp.route("/zones/<int:i>")
@roles(*VIEW)
def view(i): return editor(mine(i))

def editor(z):
    sites = my_sites().all(); cams = Camera.query.filter(Camera.org == current_user.org, Camera.site_id.in_(site_ids())).all()
    return render_template("zone_edit.html", title=z.name if z else "New restricted zone", z=z, sites=sites, cams=cams, levels=LEVELS, can_edit=current_user.role in MANAGE, polygon=json.loads(z.polygon) if z else [])

@bp.post("/zones/save")
@roles(*MANAGE)
def save():
    f, z = request.form, None
    if f.get("id", type=int): z = mine(f.get("id", type=int))
    site = my_sites().filter_by(id=f.get("site_id", type=int)).first()
    try:
        if not site: raise ValueError("Choose one of your sites.")
        if not f.get("name", "").strip(): raise ValueError("Enter a zone name.")
        if f.get("severity") not in LEVELS: raise ValueError("Choose a severity.")
        pts = parse_polygon(f.get("polygon"))
    except ValueError as error:
        flash(str(error)); return redirect(url_for("zones.view", i=z.id) if z else url_for("zones.new"))
    z = z or Zone(org=current_user.org); db.session.add(z)
    z.site_id, z.camera_id, z.name, z.severity = site.id, valid_camera(site, f.get("camera_id", type=int)), clip(Zone, "name", f["name"].strip()), f["severity"]
    z.polygon, z.updated, z.updated_by = json.dumps([[round(x, 5), round(y, 5)] for x, y in pts]), now(), current_user.email; z.enabled = True if z.enabled is None else z.enabled
    db.session.commit(); flash("Zone saved. It applies to the next analysis."); return redirect(url_for("zones.view", i=z.id))

@bp.post("/zones/<int:i>/toggle")
@roles(*MANAGE)
def toggle(i):
    z = mine(i); z.enabled = not (z.enabled is not False); z.updated, z.updated_by = now(), current_user.email; db.session.commit(); return redirect(url_for("zones.index"))

@bp.route("/zones/reference")
@roles(*VIEW)
def reference():
    """A real image to draw on: the latest camera frame, else the latest analysis image for the site."""
    site = my_sites().filter_by(id=request.args.get("site", type=int)).first_or_404()
    cam = valid_camera(site, request.args.get("camera", type=int))
    if cam:
        import cameras
        h = db.session.get(cameras.CameraHealth, cam)
        if h and h.frame_at:
            from sqlalchemy.orm import undefer
            h = db.session.get(cameras.CameraHealth, cam, options=[undefer(cameras.CameraHealth.frame)])
            if h.frame: return Response(h.frame, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})
    from sqlalchemy.orm import undefer
    a = Analysis.query.options(undefer(Analysis.evidence)).filter_by(site_id=site.id).order_by(Analysis.id.desc()).first()
    if not a or not a.evidence: abort(404)
    return Response(a.evidence, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})

app.register_blueprint(bp)
