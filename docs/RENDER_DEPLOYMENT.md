# Deploying on Render (free plan) with Neon or Supabase

> This configuration was checked for syntax and tested locally, including on PostgreSQL, but **it has not been deployed on Render by the author**. Expect to adjust details on your first deploy.

## What the free plan means for this app
- The service **sleeps after about 15 minutes without traffic** and takes tens of seconds to wake. Nothing runs in the background.
- About 512 MB RAM and a small share of a CPU: use `PERSON_MODEL=yolox_tiny`. Analysis happens during the upload request, so keep videos short.
- The disk is temporary. This app keeps everything (users, evidence images, reports) in the database, never on disk.
- Render blocks outbound SMTP on free services. Use Brevo's HTTPS email API.
- Render's own free PostgreSQL expires after about 30 days. Use **Neon** or **Supabase** instead.
- It cannot reach cameras on a private network, and it cannot watch cameras continuously. Use the camera agent (`CAMERA_INTEGRATION.md`).

## Step by step
1. **Database.** Create a free project on Neon or Supabase and copy the PostgreSQL connection string (ending in `?sslmode=require`). Either `postgres://` or `postgresql://` works; the app converts it.
2. **GitHub.** Push this project to a GitHub repository.
3. **Render.** New > Blueprint > pick the repository. Render reads `render.yaml`, generates `SECRET_KEY` and `CAMERA_ENCRYPTION_KEY`, and asks for `DATABASE_URL`. Paste the connection string.
4. **First start.** Tables are created automatically. Open the service URL and register your organization.
5. **Links in alerts.** Environment tab: add `SITE_URL=https://<your-service>.onrender.com`.
6. **Email (optional).** Create a Brevo account, verify a sender address, and add `BREVO_API_KEY` and `MAIL_FROM_EMAIL`. Without them alerts are in-app only and the notification list says "not configured". Brevo answering "accepted" means the request was accepted, not that the email was delivered.
7. **Camera health check (optional).** Add `CRON_TOKEN` and call `POST https://<service>/api/cron/camera-check` with header `Authorization: Bearer <CRON_TOKEN>` every few minutes from a free scheduler such as cron-job.org. This also keeps the service awake.
8. **PPE model (optional, read the licence first).** Change the build command to `... && python scripts/download_models.py yolox_tiny ppe_yolo26s` and set `PPE_MODEL_PATH=models/ppe_yolo26s.onnx`. Two models per frame is slow on the free CPU.

## Keep your secrets safe
Never put keys in `render.yaml` or commit `.env`. Set them in the Render dashboard. Back up the database regularly (`DATABASE_SETUP.md`). If you change `CAMERA_ENCRYPTION_KEY`, stored camera passwords can no longer be read and must be entered again. `.python-version` selects Python 3.12.3; if Render rejects it, set the `PYTHON_VERSION` environment variable to another 3.12 release.

## After deploying, check
`/login` loads, you can register, an image upload produces a report, `/zones` loads, and the Settings page shows the person model as found. If the build fails, see `TROUBLESHOOTING.md`.
