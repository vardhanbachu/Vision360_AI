"""Reports dashboard (filters, statistics, trends, charts) and professional PDF reports. Counts are detections, never unique workers."""
import io
from collections import defaultdict
from datetime import timedelta
from flask import Blueprint, Response, render_template, request, url_for
from flask_login import current_user, login_required
from fpdf import FPDF
from sqlalchemy.orm import undefer
from app import app, db, now, owned, my_sites, STATUSES, Analysis, Incident, PersonResult, Site, User
from incidents import IncidentInfo, LEVELS, DONE
from ui import Camera, AnalysisCamera, scope, report_rows, incident_rows, REPORT_COLS, INC_COLS, when
from workers import day

bp = Blueprint("analytics", __name__)
ITEMS = ("helmet", "vest", "gloves", "boots")
NOTE = ("AI observations are unverified and need human review. Counts are detections per upload (for video, the busiest sampled frame), not unique workers. "
        "Gloves and boots are reported only when the loaded model supports them; smoking and machinery are not analyzed.")

def filters():
    a = request.args
    chosen = a.get("site", type=int)
    return {"site": chosen if chosen in scope() else None, "start": day(a.get("from")), "end": day(a.get("to")), "camera": a.get("camera", type=int),
            "violation": a.get("violation") if a.get("violation") in (*ITEMS, "restricted_zone") else None, "severity": a.get("severity") if a.get("severity") in LEVELS else None,
            "status": a.get("status") if a.get("status") in STATUSES else None, "group": a.get("group") if a.get("group") in ("day", "week", "month") else "day"}

def pct(c, n): return round(100 * c / (c + n)) if c + n else None

def bucket(d, group):
    d = d.date()
    return d - timedelta(days=d.weekday()) if group == "week" else d.replace(day=1) if group == "month" else d
def label(d, group): return {"day": d.strftime("%d %b"), "week": "Week of " + d.strftime("%d %b"), "month": d.strftime("%b %Y")}[group]

def gather(f):
    q = Analysis.query.filter(Analysis.site_id.in_([f["site"]] if f["site"] else scope()))
    if f["start"]: q = q.filter(Analysis.created >= f["start"])
    if f["end"]: q = q.filter(Analysis.created < f["end"] + timedelta(days=1))
    if f["camera"]: q = q.filter(Analysis.id.in_(db.session.query(AnalysisCamera.analysis_id).filter_by(camera_id=f["camera"])))
    iq = Incident.query.join(IncidentInfo, IncidentInfo.incident_id == Incident.id, isouter=True)
    if f["violation"] == "restricted_zone": iq = iq.filter(IncidentInfo.violation_type.like("restricted_zone%"))
    elif f["violation"]: iq = iq.filter(IncidentInfo.violation_type == "missing_" + f["violation"])
    if f["severity"]: iq = iq.filter(Incident.severity == f["severity"])
    if f["status"]: iq = iq.filter(Incident.status == f["status"])
    if f["violation"] or f["severity"] or f["status"]: q = q.filter(Analysis.id.in_([r[0] for r in iq.with_entities(Incident.analysis_id)]))
    analyses = q.order_by(Analysis.id.desc()).limit(5000).all(); aids = [a.id for a in analyses]
    incidents = iq.filter(Incident.analysis_id.in_(aids)).order_by(Incident.id.desc()).all() if aids else []
    people = PersonResult.query.filter(PersonResult.analysis_id.in_(aids)).with_entities(PersonResult.status, PersonResult.helmet, PersonResult.vest, PersonResult.gloves, PersonResult.boots).all() if aids else []
    cam_of = dict(db.session.query(AnalysisCamera.analysis_id, AnalysisCamera.camera_id).filter(AnalysisCamera.analysis_id.in_(aids))) if aids else {}
    d = {"analyses": analyses, "incidents": incidents, "cam_of": cam_of}
    c, n, u = (sum(getattr(a, k) for a in analyses) for k in ("compliant", "non_compliant", "uncertain"))
    open_inc = [i for i in incidents if i.status not in DONE]
    d["tot"] = dict(uploads=len(analyses), people=sum(a.total for a in analyses), compliant=c, non=n, uncertain=u, compliance=pct(c, n), incidents=len(incidents), unresolved=len(open_inc),
                  zones=db.session.query(IncidentInfo.incident_id).filter(IncidentInfo.incident_id.in_([i.id for i in incidents] or [0]), IncidentInfo.violation_type.like("restricted_zone%")).count())
    d["ppe"] = {k: {"yes": 0, "no": 0, "unknown": 0, "unsupported": 0} for k in ITEMS}
    for row in people:
        for k, v in zip(ITEMS, row[1:]): d["ppe"][k]["unsupported" if v is None else v] += 1
    names = {s.id: s.name for s in Site.query.filter_by(org=current_user.org)}
    by_site = defaultdict(lambda: dict(uploads=0, people=0, compliant=0, non=0, uncertain=0, incidents=0, unresolved=0, urgent=0))
    for a in analyses:
        s = by_site[a.site_id]; s["uploads"] += 1; s["people"] += a.total; s["compliant"] += a.compliant; s["non"] += a.non_compliant; s["uncertain"] += a.uncertain
    amap = {a.id: a for a in analyses}
    for i in incidents:
        s = by_site[amap[i.analysis_id].site_id]; s["incidents"] += 1; s["unresolved"] += i.status not in DONE; s["urgent"] += i.severity in ("High", "Critical") and i.status not in DONE
    d["sites"] = [dict(name=names.get(k, "?"), compliance=pct(v["compliant"], v["non"]), **v) for k, v in sorted(by_site.items(), key=lambda kv: names.get(kv[0], ""))]
    cams = {c.id: c for c in Camera.query.filter_by(org=current_user.org)}
    by_cam = defaultdict(lambda: dict(uploads=0, people=0, non=0, compliant=0, incidents=0, last=None))
    for a in analyses:
        s = by_cam[cam_of.get(a.id)]; s["uploads"] += 1; s["people"] += a.total; s["non"] += a.non_compliant; s["compliant"] += a.compliant; s["last"] = max(s["last"] or a.created, a.created)
    for i in incidents: by_cam[cam_of.get(i.analysis_id)]["incidents"] += 1
    d["cameras"] = [dict(name=cams[k].name if k in cams else "Uploaded files (no camera)", site=cams[k].site.name if k in cams else "", compliance=pct(v["compliant"], v["non"]), **v) for k, v in sorted(by_cam.items(), key=lambda kv: (kv[0] is None, kv[0] or 0))]
    trend = defaultdict(lambda: dict(people=0, compliant=0, non=0, incidents=0))
    for a in analyses:
        t = trend[bucket(a.created, f["group"])]; t["people"] += a.total; t["compliant"] += a.compliant; t["non"] += a.non_compliant
    for i in incidents: trend[bucket(amap[i.analysis_id].created, f["group"])]["incidents"] += 1
    d["trend"] = [dict(label=label(k, f["group"]), compliance=pct(v["compliant"], v["non"]), **v) for k, v in sorted(trend.items())]
    d["severity"] = [sum(i.severity == s for i in incidents) for s in LEVELS]; d["status"] = [sum(i.status == s for i in incidents) for s in STATUSES]
    return d

@bp.route("/reports")
@login_required
def dashboard():
    f = filters(); d = gather(f); t = d["tot"]
    charts = dict(status=[{"data": [t["compliant"], t["non"], t["uncertain"]], "backgroundColor": ["#1f9d55", "#d64545", "#e8a317"]}],
                  violations=[{"label": "Missing", "data": [d["ppe"][k]["no"] for k in ITEMS], "backgroundColor": "#d64545"}, {"label": "Worn", "data": [d["ppe"][k]["yes"] for k in ITEMS], "backgroundColor": "#1f9d55"}],
                  severity=[{"data": d["severity"], "backgroundColor": ["#8fb8de", "#e8a317", "#f26b21", "#d64545"]}],
                  resolution=[{"data": [t["incidents"] - t["unresolved"], t["unresolved"]], "backgroundColor": ["#1f9d55", "#f26b21"]}],
                  trend=[{"label": "People detected", "data": [x["people"] for x in d["trend"]], "borderColor": "#0b2545", "tension": .25}, {"label": "Non-compliant", "data": [x["non"] for x in d["trend"]], "borderColor": "#d64545", "tension": .25}, {"label": "Incidents", "data": [x["incidents"] for x in d["trend"]], "borderColor": "#f26b21", "tension": .25}],
                  compliance=[{"label": "Compliance %", "data": [x["compliance"] for x in d["trend"]], "borderColor": "#1f9d55", "tension": .25, "spanGaps": True}],
                  sites=[{"label": "Compliance %", "data": [x["compliance"] for x in d["sites"]], "backgroundColor": "#1f9d55"}])
    shown = {k: v for k, v in request.args.items() if v}
    return render_template("reports_dashboard.html", title="Reports", f=f, d=d, t=t, charts=charts, items=ITEMS, levels=LEVELS, statuses=STATUSES, sites=my_sites().all(),
                           cams=Camera.query.filter(Camera.org == current_user.org, Camera.site_id.in_(scope())).all(), args=request.args, pdf_url=url_for("analytics.summary_pdf", **shown), trend_labels=[x["label"] for x in d["trend"]],
                           report_cols=REPORT_COLS, reports=report_rows(d["analyses"][:50]), inc_cols=INC_COLS, incidents=incident_rows(d["incidents"][:30]), has_trend=any(x["people"] or x["incidents"] for x in d["trend"]))

# ---------- PDF ----------
safe = lambda t: str(t).encode("latin-1", "replace").decode("latin-1")

class Report(FPDF):
    heading = ""
    def header(self):
        self.set_fill_color(11, 37, 69); self.rect(0, 0, 210, 15, "F"); self.set_text_color(255); self.set_font("Helvetica", "B", 13); self.set_xy(10, 4); self.cell(60, 7, "VISION360 AI")
        self.set_font("Helvetica", "", 9); self.set_xy(70, 4); self.cell(130, 7, safe(self.heading), align="R"); self.set_text_color(22, 35, 58); self.set_y(21)
    def footer(self):
        self.set_y(-17); self.set_text_color(100); self.set_font("Helvetica", "I", 6.5); self.multi_cell(0, 3, safe(NOTE), new_x="LMARGIN", new_y="NEXT"); self.set_font("Helvetica", "", 7); self.cell(0, 4, f"Page {self.page_no()}/{{nb}}", align="R"); self.set_text_color(22, 35, 58)

def new_pdf(heading):
    pdf = Report(); pdf.heading = heading; pdf.set_compression(False); pdf.set_auto_page_break(True, 20); pdf.alias_nb_pages(); pdf.add_page(); return pdf

def h2(pdf, text):
    pdf.ln(3); pdf.set_font("Helvetica", "B", 11); pdf.set_text_color(11, 37, 69); pdf.cell(0, 7, safe(text), new_x="LMARGIN", new_y="NEXT"); pdf.set_text_color(22, 35, 58)

def para(pdf, text, size=9):
    pdf.set_font("Helvetica", "", size); pdf.multi_cell(0, 4.6, safe(text), new_x="LMARGIN", new_y="NEXT")

def table(pdf, head, rows, widths, empty="Nothing to show."):
    def top():
        pdf.set_font("Helvetica", "B", 8); pdf.set_fill_color(228, 234, 243)
        for w, t in zip(widths, head): pdf.cell(w, 6, safe(t), border=1, fill=True)
        pdf.ln(6); pdf.set_font("Helvetica", "", 8)
    top()
    for r in rows or [[empty] + [""] * (len(widths) - 1)]:
        if pdf.will_page_break(6): pdf.add_page(); top()
        for w, c in zip(widths, r): pdf.cell(w, 6, safe(c)[:int(w / 1.75)], border=1)
        pdf.ln(6)

def worker_table(pdf, persons):
    head, widths = ["Evidence", "Worker", "Helmet", "Vest", "Gloves", "Boots", "Status", "Conf.", "Time"], [16, 14, 21, 21, 21, 21, 28, 13, 15]
    def top():
        pdf.set_font("Helvetica", "B", 8); pdf.set_fill_color(228, 234, 243)
        for w, t in zip(widths, head): pdf.cell(w, 6, t, border=1, fill=True)
        pdf.ln(6); pdf.set_font("Helvetica", "", 8)
    top()
    if not persons: para(pdf, "No worker-level records.")
    word = lambda v: "Not supported" if v is None else v.capitalize()
    for p in persons:
        if pdf.will_page_break(13): pdf.add_page(); top()
        x, y = pdf.get_x(), pdf.get_y(); pdf.cell(widths[0], 13, "", border=1)
        if p.evidence:
            try: pdf.image(io.BytesIO(p.evidence), x + 1, y + 1, h=11)
            except Exception: pass
        for w, c in zip(widths[1:], [f"#{p.number}", word(p.helmet), word(p.vest), word(p.gloves), word(p.boots), p.status.replace("_", " "), "n/a" if p.confidence is None else f"{p.confidence:.2f}", p.frame_time or ""]): pdf.cell(w, 13, safe(c), border=1)
        pdf.ln(13)

def respond(pdf, name):
    return Response(bytes(pdf.output()), mimetype="application/pdf", headers={"Content-Disposition": f"attachment; filename={name}"})

def pct_text(v): return "no data" if v is None else f"{v}%"

def analysis_pdf(a):
    pdf = new_pdf("Construction Site Safety Analysis")
    pdf.set_font("Helvetica", "B", 15); pdf.cell(0, 9, safe(f"Safety analysis: {a.filename}"), new_x="LMARGIN", new_y="NEXT")
    para(pdf, f"Organization: {current_user.org}\nSite: {a.site.name}\nAnalyzed: {a.created:%Y-%m-%d %H:%M} UTC\nDetection engine: {a.engine}" + (f"\n{a.coverage.text}" if getattr(a, "coverage", None) else ""))
    h2(pdf, "Summary"); table(pdf, ["People detected", "Compliant", "Non-compliant", "Uncertain"], [[a.total, a.compliant, a.non_compliant, a.uncertain]], [47, 47, 48, 48])
    para(pdf, "People detected are detections in this upload (video: the busiest sampled frame), not unique workers.", 8)
    h2(pdf, "PPE categories")
    rows = []
    for k in ITEMS:
        vals = [getattr(p, k) for p in a.persons]
        rows.append([k.capitalize(), vals.count("yes"), vals.count("no"), vals.count("unknown"), "Not supported by the loaded model" if a.persons and all(v is None for v in vals) else "Supported" if a.persons else "No records"])
    table(pdf, ["Category", "Worn", "Missing", "Unknown", "Model support"], rows, [28, 22, 22, 22, 96])
    h2(pdf, "Incidents"); table(pdf, ["Incident", "Severity", "Status", "Time"], [[f"#{i.id} {i.title}", i.severity, i.status, i.video_time or "image"] for i in a.incidents], [90, 25, 35, 40], "No incidents.")
    h2(pdf, "Recommendations")
    para(pdf, "Review the evidence for every flagged worker, confirm the observation, and give feedback on PPE rules where it is correct. Do not use an AI result alone for disciplinary decisions.")
    persons = PersonResult.query.options(undefer(PersonResult.evidence)).filter_by(analysis_id=a.id).order_by(PersonResult.number).limit(40).all()
    h2(pdf, f"Worker-wise records{' (first 40)' if len(persons) == 40 else ''}"); worker_table(pdf, persons)
    h2(pdf, "Annotated evidence")
    try: pdf.image(io.BytesIO(db.session.get(Analysis, a.id, options=[undefer(Analysis.evidence)]).evidence), w=150)
    except Exception: para(pdf, "No evidence image.")
    return respond(pdf, f"analysis-report-{a.id}.pdf")

@bp.route("/reports.pdf")
@login_required
def summary_pdf():
    f = filters(); d = gather(f); t = d["tot"]; ids = [a.id for a in d["analyses"]]
    pdf = new_pdf("Safety Analytics Report")
    pdf.set_font("Helvetica", "B", 15); pdf.cell(0, 9, "Safety analytics report", new_x="LMARGIN", new_y="NEXT")
    used = [f"{k}: {v}" for k, v in (("site", next((s.name for s in my_sites() if s.id == f["site"]), None)), ("from", f["start"] and f["start"].date()), ("to", f["end"] and f["end"].date()), ("violation", f["violation"]), ("severity", f["severity"]), ("status", f["status"])) if v]
    para(pdf, f"Organization: {current_user.org}\nGenerated: {now():%Y-%m-%d %H:%M} UTC by {current_user.email}\nFilters: {', '.join(used) or 'none (all permitted sites)'}\nTrend grouping: {f['group']}")
    para(pdf, f"Restricted-zone incidents (rule-based, from AI person detections): {t['zones']}", 8); h2(pdf, "Summary"); table(pdf, ["Uploads", "People detected", "Compliant", "Non-compliant", "Uncertain", "Compliance"], [[t["uploads"], t["people"], t["compliant"], t["non"], t["uncertain"], pct_text(t["compliance"])]], [28, 34, 30, 34, 32, 32])
    h2(pdf, "PPE categories (worker records)"); table(pdf, ["Category", "Worn", "Missing", "Unknown", "Not supported"], [[k.capitalize()] + [d["ppe"][k][v] for v in ("yes", "no", "unknown", "unsupported")] for k in ITEMS], [40, 35, 35, 35, 45])
    h2(pdf, "Site-wise safety"); table(pdf, ["Site", "Uploads", "People", "Non-comp.", "Compliance", "Incidents", "Unresolved"], [[s["name"], s["uploads"], s["people"], s["non"], pct_text(s["compliance"]), s["incidents"], s["unresolved"]] for s in d["sites"]], [50, 20, 20, 22, 25, 25, 28])
    h2(pdf, "Camera-wise safety"); table(pdf, ["Camera", "Site", "Uploads", "People", "Non-comp.", "Incidents"], [[c["name"], c["site"], c["uploads"], c["people"], c["non"], c["incidents"]] for c in d["cameras"]], [55, 45, 20, 20, 25, 25])
    h2(pdf, f"Trend ({f['group']})"); table(pdf, ["Period", "People", "Non-comp.", "Compliance", "Incidents"], [[x["label"], x["people"], x["non"], pct_text(x["compliance"]), x["incidents"]] for x in d["trend"]], [50, 30, 30, 40, 40])
    h2(pdf, "Incidents by severity and status"); table(pdf, ["Critical", "High", "Medium", "Low", "Unresolved", "Resolved or closed"], [[d["severity"][3], d["severity"][2], d["severity"][1], d["severity"][0], t["unresolved"], t["incidents"] - t["unresolved"]]], [30, 30, 30, 30, 35, 35])
    h2(pdf, "Latest incidents (up to 30)"); table(pdf, ["Incident", "Severity", "Status", "Source"], [[f"#{i.id} {i.title}", i.severity, i.status, i.analysis.filename] for i in d["incidents"][:30]], [80, 22, 30, 58], "No incidents.")
    persons = PersonResult.query.options(undefer(PersonResult.evidence)).filter(PersonResult.analysis_id.in_(ids)).order_by(PersonResult.id.desc()).limit(40).all() if ids else []
    h2(pdf, "Worker-wise records (latest 40)"); worker_table(pdf, persons)
    shown = Incident.query.options(undefer(Incident.evidence)).filter(Incident.id.in_([i.id for i in d["incidents"][:3]])).order_by(Incident.id.desc()).all() if d["incidents"] else []
    for i in shown:
        h2(pdf, f"Evidence: incident #{i.id} {i.title}")
        try: pdf.image(io.BytesIO(i.evidence), w=110)
        except Exception: para(pdf, "No evidence image.")
    return respond(pdf, "safety-analytics-report.pdf")

app.register_blueprint(bp)
