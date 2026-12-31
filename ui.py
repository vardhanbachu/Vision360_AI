"""Application shell: role dashboards, list pages, notifications, cameras, settings. Loaded at the end of app.py."""
import ipaddress, socket, urllib.parse
from datetime import timedelta
import cv2
from flask import Blueprint, abort, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required
from werkzeug.security import check_password_hash, generate_password_hash
from app import app, db, roles, site_ids, my_sites, now, clip, Analysis, Incident, Notification, PersonResult, Site, User, ROLES
import detector, person_detector

bp = Blueprint("ui", __name__)
Col, Int, Str, Fk = db.Column, db.Integer, db.String, db.ForeignKey

class NotificationRead(db.Model):  # read state without changing the existing notification table
    notification_id = Col(Int, Fk("notification.id"), primary_key=True)
class Camera(db.Model):
    id = Col(Int, primary_key=True); org = Col(Str(100)); site_id = Col(Int, Fk("site.id")); name = Col(Str(150)); url = Col(Str(500))
    status = Col(Str(60), default="Not tested"); note = Col(Str(200), default=""); checked = Col(db.DateTime)
    site = db.relationship(Site)

class AnalysisCamera(db.Model):  # which registered camera an upload came from (optional)
    analysis_id = Col(Int, Fk("analysis.id"), primary_key=True); camera_id = Col(Int, Fk("camera.id"), index=True)

ALL = ("admin", "manager", "safety", "operator", "client")
FIELD = ("admin", "manager", "safety", "operator")
NAV = [("dashboard", "Dashboard", "home", ALL), ("ui.sites", "Sites", "pin", ALL), ("cameras.index", "Live Camera Monitoring", "video", FIELD),
       ("ui.upload", "Upload & Analyze", "upload", FIELD), ("workers.index", "Worker Monitoring", "users", ("admin", "manager", "safety")),
       ("zones.index", "Restricted Zones", "shield", ("admin", "manager", "safety")),
       ("ui.incidents", "Safety Incidents", "alert", ALL), ("analytics.dashboard", "Reports", "file", ALL), ("ui.notifications", "Notifications", "bell", ALL),
       ("ui.users", "User Management", "user", ("admin",)), ("ui.settings", "Settings", "sliders", ALL)]
DONE = ("Resolved", "Closed")

@app.context_processor
def shell():
    if not current_user.is_authenticated: return {}
    read = db.session.query(NotificationRead.notification_id)
    unread = Notification.query.filter_by(user_id=current_user.id).filter(~Notification.id.in_(read)).count()
    return {"nav": [n for n in NAV if current_user.role in n[3]], "unread": unread, "all_sites": my_sites().all(), "active_site": session.get("site")}

@app.errorhandler(403)
@app.errorhandler(404)
def error(e):
    return render_template("error.html", title="Not available", code=e.code, message="You do not have access to this page." if e.code == 403 else "Page not found."), e.code

def scope():
    ids, chosen = site_ids(), session.get("site")
    return [chosen] if chosen in ids else ids
def analyses():
    return Analysis.query.filter(Analysis.site_id.in_(scope()))
def incidents_q():
    return Incident.query.join(Analysis).filter(Analysis.site_id.in_(scope()))
def pct(c, n): return f"{100 * c / (c + n):.0f}%" if c + n else "No data"
def path(*a): return url_for(*a)
def when(d): return d.strftime("%d %b %Y %H:%M") if d else ""
def pill(v): return ("pill", v.replace("_", " ").capitalize(), {"non_compliant": "bad", "compliant": "ok", "High": "high", "Critical": "critical", "Medium": "medium", "Resolved": "ok", "Closed": "ok"}.get(v, ""))
def report_rows(items): return [[(a.filename, url_for("report", i=a.id)), a.site.name, when(a.created), str(a.total), str(a.compliant), str(a.non_compliant), str(a.uncertain), ("PDF", f"/reports/{a.id}.pdf")] for a in items]
REPORT_COLS = ["File", "Site", "Date (UTC)", "People", "Compliant", "Non-compliant", "Uncertain", ""]
INC_COLS = ["Incident", "Site", "Severity", "Status", "Assigned to", "Detected (UTC)", "Source", ""]
def incident_rows(items):
    from incidents import IncidentInfo
    rows = []
    for i in items:
        info = db.session.get(IncidentInfo, i.id); who = db.session.get(User, info.assignee_id) if info and info.assignee_id else None
        rows.append([f"#{i.id} {i.title}", i.analysis.site.name, pill(i.severity), pill(i.status), who.email if who else "Unassigned", when(i.analysis.created), i.analysis.filename, ("Review", url_for("incidents.detail", i=i.id)) if current_user.role != "operator" else ""])   # operators may list incidents but not open them
    return rows

def dashboard():
    items, inc, role = analyses().order_by(Analysis.id.desc()).all(), incidents_q().order_by(Incident.id.desc()).all(), current_user.role
    c, n, u = (sum(getattr(a, k) for a in items) for k in ("compliant", "non_compliant", "uncertain"))
    opened = [i for i in inc if i.status not in DONE]
    days = [now().date() - timedelta(days=k) for k in range(13, -1, -1)]
    d = dict(sites=len(scope()), uploads=len(items), people=sum(a.total for a in items), compliance=pct(c, n), open=len(opened),
             urgent=sum(i.severity in ("High", "Critical") for i in opened), recent=report_rows(items[:8]), report_cols=REPORT_COLS, incident_cols=INC_COLS,
             status_labels=["Compliant", "Non-compliant", "Uncertain"], status_data=[{"data": [c, n, u], "backgroundColor": ["#1f9d55", "#d64545", "#e8a317"]}],
             days=[x.strftime("%d %b") for x in days], daily=[{"label": "People", "data": [sum(a.total for a in items if a.created.date() == x) for x in days], "borderColor": "#0b2545", "tension": .3}],
             sev_labels=["Low", "Medium", "High", "Critical"], sev_data=[{"data": [sum(i.severity == s for i in inc) for s in ("Low", "Medium", "High", "Critical")], "backgroundColor": "#f26b21"}],
             state_labels=["Open", "Under Review", "Assigned", "Resolved", "Closed"], state_data=[{"data": [sum(i.status == s for i in inc) for s in ("Open", "Under Review", "Assigned", "Resolved", "Closed")], "backgroundColor": "#13315c"}],
             open_rows=incident_rows(opened[:15]), incident_rows=incident_rows(inc[:20]), resolved=len(inc) - len(opened))
    from incidents import IncidentInfo
    d["zone_open"] = db.session.query(IncidentInfo.incident_id).filter(IncidentInfo.incident_id.in_([i.id for i in opened] or [0]), IncidentInfo.violation_type.like("restricted_zone%")).count()
    sites = my_sites().filter(Site.id.in_(scope())).all()
    d["site_labels"] = [s.name for s in sites]
    d["site_data"] = [{"data": [int(100 * sum(a.compliant for a in items if a.site_id == s.id) / max(1, sum(a.compliant + a.non_compliant for a in items if a.site_id == s.id))) for s in sites], "backgroundColor": "#1f9d55"}]
    if role == "admin":
        d["users"] = User.query.filter_by(org=current_user.org).count()
        d["roles"] = [[r.capitalize(), str(User.query.filter_by(org=current_user.org, role=r).count())] for r in ROLES]
    if role == "safety":
        pr = PersonResult.query.join(Analysis).filter(Analysis.site_id.in_(scope()))
        d.update(n_open=sum(i.status == "Open" for i in inc), n_review=sum(i.status == "Under Review" for i in inc), non=pr.filter(PersonResult.status == "non_compliant").count(),
                 helmet=pr.filter(PersonResult.helmet == "no").count(), vest=pr.filter(PersonResult.vest == "no").count(), worker_cols=["Worker", "Site", "Helmet", "Vest", "Report"],
                 workers=[[f"#{p.number}", p.analysis.site.name, p.helmet or "Not supported", p.vest or "Not supported", ("Open", url_for("report", i=p.analysis_id))]
                          for p in pr.filter(PersonResult.status == "non_compliant").order_by(PersonResult.id.desc()).limit(10)])
    if role == "client": d["site_names"] = ", ".join(s.name for s in sites) or "none"
    if role == "operator": d["cameras"] = Camera.query.filter_by(org=current_user.org).count()
    return render_template(f"dash_{role}.html", d=d)

def page(title, columns, rows, **kw): return render_template("list_page.html", title=title, columns=columns, rows=rows, **kw)
def site_filter(): return {"name": "site", "label": "All sites", "options": [(s.id, s.name) for s in my_sites()]}

@bp.route("/sites")
@login_required
def sites():
    rows = []
    for s in my_sites():
        A = Analysis.query.filter_by(site_id=s.id).all(); inc = Incident.query.join(Analysis).filter(Analysis.site_id == s.id).all()
        rows.append([(s.name, url_for("analytics.dashboard", site=s.id)), str(len(A)), str(sum(a.total for a in A)), pct(sum(a.compliant for a in A), sum(a.non_compliant for a in A)), str(sum(i.status not in DONE for i in inc)), ("Camera list", url_for("cameras.index")) if current_user.role in FIELD else ""])
    add = {"action": "/sites", "button": "Add site", "fields": [{"name": "name", "label": "New site name"}]} if current_user.role in ("admin", "manager") else None
    return page("Sites", ["Site", "Uploads", "People detected", "PPE compliance", "Open incidents", ""], rows, add=add, empty="No sites yet.")

@bp.route("/upload")
@roles(*FIELD)
def upload():
    person, ppe = person_detector.model_path(), detector.model_path()
    return render_template("upload.html", cams=[(c.id, f"{c.name} ({c.site.name})") for c in Camera.query.filter(Camera.org == current_user.org, Camera.site_id.in_(site_ids()))], sites=my_sites().all(), person=person, ppe=ppe, person_text="YOLOX model loaded from file" if person else "OpenCV HOG fallback (misses many people). Run: python scripts/download_models.py")

@bp.route("/incidents")
@login_required
def incidents():
    q, a = incidents_q(), request.args
    if a.get("site", type=int): q = q.filter(Analysis.site_id == a.get("site", type=int))
    for k, col in (("status", Incident.status), ("severity", Incident.severity)):
        if a.get(k): q = q.filter(col == a[k])
    return page("Safety Incidents", INC_COLS, incident_rows(q.order_by(Incident.id.desc()).limit(200)), filters=[site_filter(), {"name": "status", "label": "Any status", "options": [(s, s) for s in ("Open", "Under Review", "Assigned", "Resolved", "Closed")]}, {"name": "severity", "label": "Any severity", "options": [(s, s) for s in ("Low", "Medium", "High", "Critical")]}],
                note="AI detections need human review. Open an incident to see evidence and update its status.", empty="No incidents.")

@bp.route("/notifications")
@login_required
def notifications():
    read = {r.notification_id for r in NotificationRead.query.all()}
    from incidents import NotificationMeta
    meta = {m.notification_id: m.incident_id for m in NotificationMeta.query.all()}
    rows = [[n.message, when(n.created), ("Read" if n.id in read else ("pill", "New", "warn")), n.email_status or "", ("Open incident", url_for("incidents.detail", i=meta[n.id])) if n.id in meta else ""] for n in Notification.query.filter_by(user_id=current_user.id).order_by(Notification.id.desc()).limit(100)]
    return page("Notifications", ["Message", "Time (UTC)", "State", "Email", ""], rows, mark=True, note='The Email column shows what the mail server reported, for example "accepted by mail server", not confirmed delivery.', empty="No notifications.")

@bp.post("/notifications/read")
@login_required
def mark_read():
    for n in Notification.query.filter_by(user_id=current_user.id):
        if not db.session.get(NotificationRead, n.id): db.session.add(NotificationRead(notification_id=n.id))
    db.session.commit(); return redirect(url_for("ui.notifications"))

@bp.route("/users")
@roles("admin")
def users():
    from app import SiteStaff
    def sites_of(u):
        if u.role == "client": return db.session.get(Site, u.site_id).name if u.site_id and db.session.get(Site, u.site_id) else ""
        names = [db.session.get(Site, s.site_id).name for s in SiteStaff.query.filter_by(user_id=u.id) if db.session.get(Site, s.site_id)]
        return ", ".join(names) if names else "All sites"
    rows = [[u.email, u.role.capitalize(), sites_of(u)] for u in User.query.filter_by(org=current_user.org)]
    staff = [(u.id, f"{u.email} ({u.role})") for u in User.query.filter(User.org == current_user.org, User.role.in_(("manager", "safety")))]
    add = {"action": "/users", "button": "Add user", "fields": [{"name": "email", "label": "Email", "type": "email"}, {"name": "password", "label": "Temporary password", "type": "password"}, {"name": "role", "options": [(r, r.capitalize()) for r in ROLES]}, {"name": "site_id", "options": [(s.id, "Site (clients): " + s.name) for s in my_sites()]}]}
    adds = [{"action": "/users/assign", "button": "Assign staff to site", "fields": [{"name": "user_id", "options": staff}, {"name": "site_id", "options": [(s.id, s.name) for s in my_sites()]}]},
            {"action": "/users/unassign", "button": "Give access to all sites", "fields": [{"name": "user_id", "options": staff}]}] if staff else None
    return page("User Management", ["Email", "Role", "Site"], rows, add=add, adds=adds, note="Managers and safety officers with no site assignment see every site; assigned staff see and are alerted for only their sites. Clients see only the site chosen here. Disabling users and password reset are not available yet.")

@bp.route("/settings")
@login_required
def settings():
    profile = [["Email", current_user.email], ["Role", current_user.role.capitalize()], ["Organization", current_user.org]]
    status = [["Person model", "YOLOX file found" if person_detector.model_path() else "Not found, HOG fallback"], ["PPE model", "Configured" if detector.model_path() else "Not configured"]] if current_user.role in ("admin", "manager") else None
    return render_template("settings.html", profile=profile, status=status)

@bp.post("/settings/password")
@login_required
def change_password():
    if not check_password_hash(current_user.password, request.form["current"]): flash("Current password is incorrect.")
    elif len(request.form["new"]) < 8: flash("Use at least 8 characters.")
    else: current_user.password = generate_password_hash(request.form["new"]); db.session.commit(); flash("Password updated.")
    return redirect(url_for("ui.settings"))

@bp.post("/switch-site")
@login_required
def switch_site():
    chosen = request.form.get("site_id", type=int)
    session["site"] = chosen if chosen in site_ids() else None
    target = urllib.parse.urlparse(request.referrer or "").path
    return redirect(target if target.startswith("/") and not target.startswith("//") else "/")

@bp.route("/search")
@login_required
def search():
    q = request.args.get("q", "").strip()[:60]; rows = []
    if q:
        like = f"%{q}%"
        rows += [["Site", (s.name, url_for("analytics.dashboard", site=s.id))] for s in my_sites().filter(Site.name.ilike(like)).limit(10)]
        rows += [["Report", (a.filename, url_for("report", i=a.id))] for a in analyses().filter(Analysis.filename.ilike(like)).limit(10)]
        if current_user.role != "operator": rows += [["Incident", (i.title, url_for("incidents.detail", i=i.id))] for i in incidents_q().filter(Incident.title.ilike(like)).limit(10)]
    return page("Search", ["Type", "Result"], rows, empty="No results." if q else "Type something in the search box.")

def camera_url_error(url):
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("rtsp", "rtsps", "http", "https") or not p.hostname: return "Use an rtsp://, rtsps://, http:// or https:// address."
    if p.username or p.password or "@" in p.netloc: return "Do not put a username or password in the address. Encrypted credential storage is not available yet."
    try: ips = {ipaddress.ip_address(i[4][0]) for i in socket.getaddrinfo(p.hostname, p.port or 554)}
    except (OSError, ValueError): return "The host name could not be resolved."
    if any(ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast for ip in ips): return "That address is not allowed."

def grab_frame(url):
    """Read one real frame. Returns None if the stream cannot be opened or read within a few seconds."""
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000])
    try:
        ok, frame = cap.read()
        return frame if ok else None
    finally: cap.release()

app.register_blueprint(bp)

import workers  # noqa: E402,F401  registers the worker pages
import incidents  # noqa: E402,F401  registers the incident pages
import reports  # noqa: E402,F401  registers the reports dashboard
import cameras  # noqa: E402,F401  registers camera monitoring
import zones  # noqa: E402,F401  registers restricted zones
