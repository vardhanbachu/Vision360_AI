"""Incidents: automatic creation, severity, duplicate suppression, assignment, corrective actions, history and targeted alerts."""
import os
from datetime import datetime, timedelta
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from app import app, db, roles, owned, now, clip, Analysis, Incident, Notification, Site, SiteStaff, User, STATUSES
from mailer import send_alert
from ui import pill, when

Col, Int, Str, Fk = db.Column, db.Integer, db.String, db.ForeignKey
LEVELS, BASE, DONE = ["Low", "Medium", "High", "Critical"], {"helmet": "High", "vest": "Medium", "gloves": "Low", "boots": "Low"}, ("Resolved", "Closed")
STAFF = ("admin", "manager", "safety")

class IncidentInfo(db.Model):  # extra fields for an incident (new table; old incidents simply have no row)
    incident_id = Col(Int, Fk("incident.id"), primary_key=True); violation_type = Col(Str(40)); source = Col(Str(200)); workers = Col(db.Text); worker_count = Col(Int)
    assignee_id = Col(Int, Fk("user.id")); created = Col(db.DateTime, default=now); last_seen = Col(db.DateTime, default=now); repeats = Col(Int, default=0)
class IncidentEvent(db.Model):
    id = Col(Int, primary_key=True); incident_id = Col(Int, Fk("incident.id"), index=True); user_id = Col(Int); kind = Col(Str(20)); text = Col(Str(500)); created = Col(db.DateTime, default=now)
class CorrectiveAction(db.Model):
    id = Col(Int, primary_key=True); incident_id = Col(Int, Fk("incident.id"), index=True); text = Col(Str(300)); due = Col(db.Date); assignee_id = Col(Int)
    done = Col(db.Boolean, default=False); created = Col(db.DateTime, default=now); done_at = Col(db.DateTime)
class NotificationMeta(db.Model):  # links a notification to its incident
    notification_id = Col(Int, Fk("notification.id"), primary_key=True); incident_id = Col(Int, Fk("incident.id"))

def number(name, default):
    try: return int(os.getenv(name, default))
    except ValueError: return default

def severity(item, workers):
    """Base level per PPE item, one level higher when INCIDENT_ESCALATE_AT (default 3) or more workers are affected."""
    level = LEVELS.index(BASE.get(item, "Medium")) + (workers >= number("INCIDENT_ESCALATE_AT", 3))
    return LEVELS[min(level, 3)]

def event(incident_id, kind, text, user=None):
    db.session.add(IncidentEvent(incident_id=incident_id, user_id=user.id if user else None, kind=kind, text=clip(IncidentEvent, "text", text)))

def link(incident_id):
    return os.getenv("SITE_URL", "").rstrip("/") + f"/incidents/{incident_id}"

def recipients(site):
    """Admins, managers and safety officers responsible for the site, and clients of that site. Operators are not alerted."""
    out = []
    for u in User.query.filter_by(org=site.org):
        if u.role == "admin" or (u.role == "client" and u.site_id == site.id): out.append(u)
        elif u.role in ("manager", "safety"):
            assigned = {s.site_id for s in SiteStaff.query.filter_by(user_id=u.id)}
            if not assigned or site.id in assigned: out.append(u)
    return out

def alert(users, incident, short, details, image=None):
    for u in users:
        n = Notification(user_id=u.id, message=clip(Notification, "message", short), email_status=send_alert(u.email, "VISION360 AI - Construction Safety Alert", details, image))
        db.session.add(n); db.session.flush(); db.session.add(NotificationMeta(notification_id=n.id, incident_id=incident.id))

def basis(vtype):
    """How an incident was detected, so rule-based findings are never presented as an AI judgement."""
    return ("rule-based zone check on AI person detections" if vtype.startswith("restricted_zone") else "AI hazard model" if vtype.startswith("hazard_") else "AI PPE detection")

def describe(a, site, incident, info, extra=""):
    nums = info.workers or "none recorded"
    return (f"Site: {site.name}\nViolation: {incident.title} ({basis(info.violation_type)}, needs human review)\nSeverity: {incident.severity}\nAffected workers: {info.worker_count} (detections {nums})\n"
            f"Source: {a.filename}{' at ' + incident.video_time if incident.video_time else ''}\nDetected: {when(a.created)} UTC\nStatus: {incident.status}\nReview: {link(incident.id)}\n{extra}"
            "Recommended action: review the evidence and make sure the workers follow the PPE rules. The evidence image is attached to this email.")

def open_incident(a, site, vtype, title, level, count, stamp, image, workers, extra=""):
    """Create an incident and alert the right people, or record a repeat if the same problem is already open."""
    cutoff = now() - timedelta(minutes=number("INCIDENT_DEDUPE_MINUTES", 60))
    same = (Incident.query.join(Analysis, Incident.analysis_id == Analysis.id).join(IncidentInfo, IncidentInfo.incident_id == Incident.id)
            .filter(Analysis.site_id == site.id, IncidentInfo.violation_type == vtype, Incident.status.notin_(DONE), IncidentInfo.last_seen >= cutoff).first())
    if same:
        info = db.session.get(IncidentInfo, same.id); info.repeats += 1; info.last_seen = now()
        event(same.id, "repeat", f"Detected again in {a.filename}{' at ' + stamp if stamp else ''}: {count} worker(s). No new alert sent.")
        return same
    inc = Incident(analysis=a, title=clip(Incident, "title", title), severity=level, video_time=stamp, evidence=image)
    db.session.add(inc); db.session.flush()
    info = IncidentInfo(incident_id=inc.id, violation_type=vtype, source=a.filename, worker_count=count, workers=", ".join(f"#{n}" + ("" if c is None else f" ({c:.2f})") for n, c in workers))
    db.session.add(info); event(inc.id, "created", f"Created automatically ({basis(vtype)}) from {a.filename}. Severity {inc.severity}.")
    alert(recipients(site), inc, f"[{inc.severity}] {site.name}: {inc.title}. {a.filename}", describe(a, site, inc, info, extra), image)
    return inc

def handle_violation(a, site, item, count, stamp, image, workers):
    return open_incident(a, site, f"missing_{item}", f"Possible missing {item} ({count})", severity(item, count), count, stamp, image, workers)

bp = Blueprint("incidents", __name__)

def staff_for(site):
    return [u for u in recipients(site) if u.role in ("manager", "safety")]

@bp.route("/incidents/<int:i>")
@roles("admin", "manager", "safety", "client")
def detail(i):
    inc = owned(Incident, i); info = db.session.get(IncidentInfo, i); site = inc.analysis.site
    users = {u.id: u.email for u in User.query.filter_by(org=current_user.org)}
    actions = CorrectiveAction.query.filter_by(incident_id=i).order_by(CorrectiveAction.id).all()
    return render_template("incident_detail.html", title=f"Incident #{i}", inc=inc, info=info, a=inc.analysis, site=site, users=users, pill=pill, when=when, actions=actions,
                           events=IncidentEvent.query.filter_by(incident_id=i).order_by(IncidentEvent.id).all(), staff=staff_for(site), statuses=STATUSES, can_edit=current_user.role in STAFF,
                           can_assign=current_user.role in ("admin", "manager"), assignee=users.get(info.assignee_id) if info else None)

def ensure_info(inc):
    info = db.session.get(IncidentInfo, inc.id)
    if not info:
        info = IncidentInfo(incident_id=inc.id, violation_type="unknown (recorded before Phase 3)", source=inc.analysis.filename, worker_count=0, workers=""); db.session.add(info)
    return info

def back(i): return redirect(url_for("incidents.detail", i=i))

@bp.post("/incidents/<int:i>/assign")
@roles("admin", "manager")
def assign(i):
    inc, info = owned(Incident, i), None
    user = next((u for u in staff_for(inc.analysis.site) if u.id == request.form.get("user_id", type=int)), None)
    if not user: flash("Choose a manager or safety officer who is responsible for this site."); return back(i)
    info = ensure_info(inc); info.assignee_id = user.id
    if inc.status in ("Open", "Under Review"): inc.status = "Assigned"
    event(i, "assign", f"Assigned to {user.email}.", current_user); db.session.flush()
    alert([user], inc, f"Assigned to you: incident #{i} {inc.title} at {inc.analysis.site.name}", describe(inc.analysis, inc.analysis.site, inc, info, f"Assigned to you by {current_user.email}.\n"), inc.evidence)
    db.session.commit(); flash(f"Assigned to {user.email}."); return back(i)

@bp.post("/incidents/<int:i>/status")
@roles(*STAFF)
def set_status(i):
    inc, status = owned(Incident, i), request.form.get("status")
    info = ensure_info(inc)
    if status not in STATUSES: abort(400)
    if status == "Assigned" and not info.assignee_id: flash("Assign the incident to someone first."); return back(i)
    if status == "Closed" and current_user.role == "safety": flash("Only a manager or administrator can close an incident."); return back(i)
    inc.status = status; event(i, "status", f"Status changed to {status}. {request.form.get('comment', '')[:300]}", current_user)
    if status in DONE:
        db.session.flush(); alert(recipients(inc.analysis.site), inc, f"Incident #{i} {status.lower()}: {inc.title} at {inc.analysis.site.name}", describe(inc.analysis, inc.analysis.site, inc, info, f"{status} by {current_user.email}.\n"))
    db.session.commit(); return back(i)

@bp.post("/incidents/<int:i>/comment")
@roles(*STAFF)
def comment(i):
    inc, text = owned(Incident, i), request.form.get("text", "").strip()
    if text: event(i, "comment", text, current_user); db.session.commit()
    return back(i)

@bp.post("/incidents/<int:i>/actions")
@roles(*STAFF)
def add_action(i):
    inc, text = owned(Incident, i), request.form.get("text", "").strip()
    who = next((u for u in staff_for(inc.analysis.site) if u.id == request.form.get("user_id", type=int)), None)
    try: due = datetime.strptime(request.form["due"], "%Y-%m-%d").date() if request.form.get("due") else None
    except ValueError: flash("Dates must look like 2026-12-31."); return back(i)
    if text:
        db.session.add(CorrectiveAction(incident_id=i, text=clip(CorrectiveAction, "text", text), due=due, assignee_id=who.id if who else None))
        event(i, "action", f"Corrective action added: {text[:200]}", current_user); db.session.commit()
    return back(i)

@bp.post("/actions/<int:i>/done")
@roles(*STAFF)
def finish_action(i):
    act = db.get_or_404(CorrectiveAction, i); owned(Incident, act.incident_id)
    if not act.done: act.done, act.done_at = True, now(); event(act.incident_id, "action", f"Corrective action completed: {act.text[:200]}", current_user); db.session.commit()
    return back(act.incident_id)

@bp.post("/users/assign")
@roles("admin")
def assign_staff():
    user, site = db.session.get(User, request.form.get("user_id", type=int)), db.session.get(Site, request.form.get("site_id", type=int))
    if user and site and user.org == current_user.org == site.org and user.role in ("manager", "safety"):
        if not SiteStaff.query.filter_by(user_id=user.id, site_id=site.id).first(): db.session.add(SiteStaff(user_id=user.id, site_id=site.id)); db.session.commit()
        flash(f"{user.email} is now assigned to {site.name}.")
    else: flash("Choose a manager or safety officer and a site of your organization.")
    return redirect(url_for("ui.users"))

@bp.post("/users/unassign")
@roles("admin")
def unassign_staff():
    user = db.session.get(User, request.form.get("user_id", type=int))
    if user and user.org == current_user.org:
        SiteStaff.query.filter_by(user_id=user.id).delete(); db.session.commit(); flash(f"{user.email} can see all sites again.")
    return redirect(url_for("ui.users"))

app.register_blueprint(bp)
