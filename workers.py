"""Worker Monitoring: filtered list, summary, detail page and CSV export. Detections only, never identities."""
import csv, io
from datetime import datetime, timedelta
from flask import Blueprint, Response, abort, flash, render_template, request, url_for
from sqlalchemy import func
from app import app, db, roles, owned, Analysis, PersonResult
from ui import scope, site_filter, when

bp = Blueprint("workers", __name__)
STAFF = ("admin", "manager", "safety")
STATUS = [("compliant", "Compliant"), ("non_compliant", "Non-compliant"), ("uncertain", "Uncertain")]
PPE = [("yes", "Yes"), ("no", "No"), ("unknown", "Unknown"), ("unsupported", "Not supported")]
PER_PAGE = 50

def day(text):
    try: return datetime.strptime(text, "%Y-%m-%d") if text else None
    except ValueError: flash("Dates must look like 2026-12-31."); return None

def filtered():
    a = request.args
    q = PersonResult.query.join(Analysis).filter(Analysis.site_id.in_(scope()))
    if a.get("site", type=int): q = q.filter(Analysis.site_id == a.get("site", type=int))
    if a.get("status") in dict(STATUS): q = q.filter(PersonResult.status == a["status"])
    for k in ("helmet", "vest"):
        col = getattr(PersonResult, k)
        if a.get(k) == "unsupported": q = q.filter(col.is_(None))
        elif a.get(k) in ("yes", "no", "unknown"): q = q.filter(col == a[k])
    if a.get("kind") == "video": q = q.filter(Analysis.filename.ilike("%.mp4"))
    elif a.get("kind") == "image": q = q.filter(~Analysis.filename.ilike("%.mp4"))
    start, end = day(a.get("from")), day(a.get("to"))
    if start: q = q.filter(Analysis.created >= start)
    if end: q = q.filter(Analysis.created < end + timedelta(days=1))
    return q

def conf(p): return "n/a" if p.confidence is None else f"{p.confidence:.2f}"

@bp.route("/workers")
@roles(*STAFF)
def index():
    q, page = filtered(), max(1, request.args.get("page", 1, type=int))
    total = q.count()
    by_status = dict(q.with_entities(PersonResult.status, func.count()).group_by(PersonResult.status).all())
    items = q.order_by(PersonResult.id.desc()).offset((page - 1) * PER_PAGE).limit(PER_PAGE).all()
    args = {k: v for k, v in request.args.items() if k != "page"}
    kpis = [("Worker records", total), ("Compliant", by_status.get("compliant", 0)), ("Non-compliant", by_status.get("non_compliant", 0)),
            ("Uncertain", by_status.get("uncertain", 0)), ("Missing helmet", q.filter(PersonResult.helmet == "no").count()), ("Missing vest", q.filter(PersonResult.vest == "no").count())]
    filters = [site_filter(), {"name": "status", "label": "Any status", "options": STATUS}, {"name": "helmet", "label": "Any helmet", "options": PPE},
               {"name": "vest", "label": "Any vest", "options": PPE}, {"name": "kind", "label": "Images and videos", "options": [("image", "Images"), ("video", "Videos")]},
               {"name": "from", "label": "From"}, {"name": "to", "label": "To"}]
    return render_template("workers.html", title="Worker Monitoring", kpis=kpis, filters=filters, items=items, page=page, pages=max(1, -(-total // PER_PAGE)), total=total,
                           status_counts=[by_status.get(k, 0) for k, _ in STATUS], conf=conf, args=args,
                           prev=url_for("workers.index", **args, page=page - 1), nxt=url_for("workers.index", **args, page=page + 1))

@bp.route("/workers/<int:i>")
@roles(*STAFF)
def detail(i):
    p = owned(PersonResult, i)
    siblings = PersonResult.query.filter_by(analysis_id=p.analysis_id).order_by(PersonResult.number).all()
    return render_template("worker_detail.html", title=f"Worker detection #{p.number}", p=p, a=p.analysis, siblings=siblings, conf=conf(p), when=when)

@bp.route("/workers.csv")
@roles(*STAFF)
def export():
    out = io.StringIO(); w = csv.writer(out)
    w.writerow(["report_id", "source", "site", "analysis_time_utc", "worker_detection_no", "helmet", "vest", "gloves", "boots", "status", "confidence", "video_time", "box_x", "box_y", "box_w", "box_h"])
    safe = lambda v: "'" + v if isinstance(v, str) and v[:1] in "=+-@\t\r" else v   # stops spreadsheet formula injection
    for p in filtered().order_by(PersonResult.id.desc()).limit(5000):
        w.writerow([safe(v) for v in [p.analysis_id, p.analysis.filename, p.analysis.site.name, when(p.analysis.created), p.number, p.helmet or "not supported", p.vest or "not supported",
                                       p.gloves or "not supported", p.boots or "not supported", p.status, conf(p), p.frame_time or "", p.x, p.y, p.w, p.h]])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=worker_records.csv"})

app.register_blueprint(bp)
