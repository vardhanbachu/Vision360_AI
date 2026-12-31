# Security documentation

## What is implemented
- **Passwords:** hashed with Werkzeug (salted, slow hash), minimum 8 characters, changeable in Settings. Plain passwords are never stored or shown.
- **Login throttling:** 5 failed attempts per email and address in 15 minutes, then a 15-minute wait (kept in the memory of each web process, so it resets on restart).
- **Sessions and CSRF:** Flask-Login sessions; the cookie is `Secure` on Render and `SameSite=Lax`; every form post requires a CSRF token (tests confirm requests without one are refused). Only the token-authenticated agent API and cron endpoint are exempt.
- **Headers:** `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, and HSTS on Render. There is **no Content-Security-Policy** (some pages use inline scripts).
- **Authorization:** every route checks the user's role on the server; hidden menus are only a convenience. Every record is checked against the user's organization and permitted sites (other organizations and unauthorized sites get 404). Tests crawl every link as every role and probe cross-organization and cross-site access for reports, evidence, workers, incidents, zones, cameras, snapshots, PDFs, CSV and the dashboards.
- **Camera credentials:** Fernet-encrypted in the database, never displayed, never logged; addresses containing credentials are refused; the server will not connect to loopback, link-local or multicast addresses. **Agent tokens** are random, shown once, stored only as a SHA-256 hash and compared in constant time; each works for one camera only and can be replaced. The cron token is compared in constant time and the endpoint does not exist unless `CRON_TOKEN` is set.
- **Evidence privacy:** evidence images are in the database and served only to logged-in users with access to that site. They are attached to alert emails sent to authorized recipients.
- **Uploads:** extension allow-list (JPG, PNG, MP4), 50 MB limit, decoded by OpenCV (invalid files are rejected), agent frames limited to 4 MB and 25 megapixels, images downscaled to 1920 pixels for analysis. Uploaded files are not stored on disk.
- **Output safety:** templates auto-escape (tests check script tags in names), CSV exports neutralize spreadsheet formulas, error pages show no tracebacks.
- **Secrets:** all configuration comes from environment variables. `.env`, databases and model files are git-ignored. `.env.example` has placeholders only. The shipped ZIP contains no keys, passwords or camera addresses (test files use clearly fake fixture passwords such as `password123`).
- **Privacy and ethics:** no face recognition; workers are never identified; results are labelled as unverified AI observations needing human review.

## Known gaps (please read)
- No password reset by email and no administrator password reset; no way to disable or delete a user; no two-factor authentication.
- Login throttling is per process and in memory; a restart or a distributed attack bypasses it.
- No Content-Security-Policy; no audit log of administrative actions beyond the incident and camera histories.
- Evidence and camera snapshots are kept in the database indefinitely (no retention policy).
- Alert emails are sent while the request runs and are not retried.
- Dependency versions are pinned but have not been scanned for vulnerabilities; run `pip-audit` before production.
- The system has not been penetration tested.

## Before going live
Set strong random `SECRET_KEY` and `CAMERA_ENCRYPTION_KEY`; use HTTPS (Render provides it); only share the registration URL with your team; review `git log` and `git status` for accidental secrets (`git log -p | grep -i -E "api[-_]key|password|rtsp://"`); back up the database; rotate any key that was ever committed.
