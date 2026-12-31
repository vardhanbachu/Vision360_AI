# VISION360 AI: final project report

**Intelligent Construction Site Safety Monitoring and Risk Analytics Platform**

## 1. Summary
A Flask web application that analyzes construction-site photos, recorded videos and camera snapshots, counts people, reports per-worker PPE status when a PPE model is configured, detects entries into drawn restricted zones, creates and tracks incidents, alerts the right people, and produces analytics and PDF reports. It was built in seven phases on top of an existing base (accounts, uploads, YOLOX person detection, worker reports). Final automated test result: **216 passed, 2 skipped, 0 failed (the 2 skips are optional real-model and real-RTSP tests)**.

## 2. Architecture
Python 3.12, Flask, Flask-SQLAlchemy, Flask-Login, Flask-WTF, gunicorn; SQLite locally and PostgreSQL in production; OpenCV and ONNX Runtime for inference; fpdf2 for PDFs; self-hosted Chart.js; plain HTML, CSS and JavaScript templates with no external requests. Modules: `app.py` (accounts, analysis), `detector.py` and `person_detector.py` (models), `ui.py` (shell and dashboards), `workers.py`, `incidents.py`, `reports.py`, `cameras.py`, `zones.py`, `hazards.py`, `mailer.py`. Everything persistent, including evidence images, is stored in the database; nothing relies on the host's disk.

## 3. Phases delivered
| Phase | Delivered |
|---|---|
| 0 Foundation | Email no longer crashes uploads; PostgreSQL driver and pins; field-length safety; model download script |
| 1 UI | Fixed sidebar and header, role dashboards, login and registration pages, a working page for every menu item, self-hosted charts |
| 2 Workers | Worker monitoring, detail pages, filters, CSV export, video timeline |
| 3 Incidents | Automatic incidents, severity, assignment, corrective actions, history, targeted alerts, Brevo email, duplicate suppression |
| 4 Reports | Filtered analytics, per-PPE statistics, site and camera tables, trends, PDFs |
| 5 Cameras | Registration, encrypted credentials, honest connection tests, snapshots, capture and analysis, camera agent, health alerts |
| 6 Zones and hazards | Drawn restricted zones with rule-based entry detection, hazard status page and plug-in point |
| 7 Final | Whole-application link and form crawl with fixes, login throttling, security headers, whole-clip video sampling, PPE model evaluation, documentation, packaging |

## 4. Requirements against the original specification
| Requirement | Status |
|---|---|
| Image upload (JPG/PNG) | **Done**, one file per upload (no multi-file upload) |
| MP4 upload and analysis | **Done**: evenly sampled frames (up to 30) across the whole clip; synchronous, **no progress bar** |
| Live CCTV | **Partly**: real snapshots and an agent for continuous monitoring; **no video streaming**; not tested on your cameras |
| Person detection and counting | **Done** (YOLOX); per-frame counts, **no tracking, no unique-worker count** |
| Helmet and vest | **Works with a configured PPE model**; class mapping verified on a real model and one photograph; **accuracy not validated** |
| Gloves, boots | **Not available** (no model) |
| Smoking, machinery proximity | **Not available** (no validated model); plug-in point provided |
| Restricted zones | **Done**, rule-based |
| Reports and PDF | **Done**; **no Excel export** (CSV for worker records) |
| Alerts: in-app, email, severity, evidence | **Done**; email through Brevo (tested with mocked HTTP only) or SMTP; delivery is never claimed |
| Manager and client dashboards, incident management | **Done** |
| Analytics: daily, weekly, monthly, site and camera | **Done** |
| Roles: org admin, manager, safety officer, CCTV operator, client | **Done** |
| Platform administrator role | **Not implemented** |
| Password reset | **Not implemented** (password change is) |
| AI safety assistant | **Not implemented** |
| Database migrations (Alembic) | **Not implemented**; tables are created automatically, additive only |
| Supabase Storage for evidence | **Not used**; evidence is stored in the database |
| Render Free deployment | **Configured, not deployed or tested on Render** |

## 5. Verification performed
Automated: 216 passed, 2 skipped, 0 failed (the 2 skips are optional real-model and real-RTSP tests) (see `TESTING_GUIDE.md`). Also done by hand during development: the main flows on PostgreSQL 16, a real authenticated RTSP stream, a real agent, real YOLOX inference on sample footage, and the real PPE model on one photograph. The patches for Phases 0 to 6 were applied in order to a clean copy of the original project and tested; the final ZIP was extracted, installed into a fresh virtual environment and tested again.

## 6. Needs real-world testing by you
PPE accuracy on your site images (required before trusting alerts); your camera models and networks; Render deployment and its limits; Brevo delivery; PDF appearance on your printer; touch-screen zone drawing; behaviour with many users and large databases.

## 7. Main limitations
See sections 4 and 6, `SECURITY_DOCUMENTATION.md` (no password reset, no user deactivation, no CSP) and `AI_MODEL_DOCUMENTATION.md` (AGPL licence of the PPE model). Detection counts are detections, not unique workers, and every AI result needs human review.

## 8. How to set up
`INSTALLATION_GUIDE.md` (Mac), `RENDER_DEPLOYMENT.md`, `DATABASE_SETUP.md`, `CAMERA_INTEGRATION.md`. The `patches/` folder holds the seven phase patches and the final-phase patch for reference; the project itself is already complete.
