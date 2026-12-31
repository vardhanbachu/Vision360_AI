# VISION360 AI

Construction site safety monitoring: count people, check helmets and vests (with a PPE model you configure), detect restricted-zone entries, track incidents, alert managers and clients, and produce analytics and PDF reports.

**Read this first:** this is a student/prototype-grade system. Every AI result is an unverified observation that needs human review. PPE accuracy has **not** been validated on real construction sites.

## What works, and what needs setup
| Works right after install | Needs configuration or a model | Not available |
|---|---|---|
| Registration, roles, sites, dashboards, reports, PDFs, incidents, in-app alerts, worker records, zones | Person detection (download YOLOX), helmet and vest detection (download and validate a PPE model), email (Brevo), cameras (network access or the camera agent), PostgreSQL | Gloves, boots, smoking and machinery detection; unique-worker tracking; video streaming; password reset; platform admin; AI assistant; Excel export |

## Quick start (Mac)
```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python scripts/download_models.py yolox_s
flask --app app run
```
Open http://127.0.0.1:5000, register your organization, add a site and upload an image. Full steps: `docs/INSTALLATION_GUIDE.md`.

## Deploy on Render Free (summary)
1. Create a free PostgreSQL database on Neon or Supabase and copy its connection string.
2. Upload this project to a GitHub repository (the `.gitignore` keeps secrets and models out).
3. On Render choose **New > Blueprint**, select the repository, and paste the connection string as `DATABASE_URL`. Render generates the secret keys, installs the requirements and downloads the small person model.
4. Open the service URL, register your organization, then add `SITE_URL` (and later the Brevo email settings) in the Environment tab.
Details, limits of the free plan and the camera agent for continuous monitoring: `docs/RENDER_DEPLOYMENT.md` and `docs/CAMERA_INTEGRATION.md`. The deployment has **not** been tried on Render by the author.

## Documentation (`docs/`)
`INSTALLATION_GUIDE` · `RENDER_DEPLOYMENT` · `DATABASE_SETUP` · `CAMERA_INTEGRATION` · `AI_MODEL_DOCUMENTATION` · `USER_GUIDE` · `SECURITY_DOCUMENTATION` · `TESTING_GUIDE` · `TROUBLESHOOTING` · `FINAL_PROJECT_REPORT`. Copy `.env.example` to `.env` for settings.

## Tests
`python -m pytest -q` (see `docs/TESTING_GUIDE.md` for what is real, mocked and skipped).

## Licences
Application code: your project. YOLOX models: Apache-2.0. The optional PPE model file is **AGPL-3.0** (see `docs/AI_MODEL_DOCUMENTATION.md`). Chart.js: MIT.
