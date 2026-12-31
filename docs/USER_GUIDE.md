# User guide

## Roles
| Role | Can do |
|---|---|
| **Administrator** | Everything in the organization: sites, users and site assignments, cameras, zones, incidents (assign, review, close), reports, worker records |
| **Manager** | Sites, cameras, zones, assign and manage incidents, reports, worker records, upload and analyze |
| **Safety officer** | Upload and analyze, worker records, update incidents (status, comments, corrective actions; cannot assign or close), view zones, reports |
| **Operator** | Upload and analyze, test cameras and capture snapshots, view lists and reports. Cannot open incident details |
| **Client** | Read-only view of their one assigned site: dashboard, incidents, reports and PDFs, alerts |
Managers and safety officers with no site assignment see every site. Assign them to sites in **User Management** to limit what they see and which alerts they get. The first person to register an organization is its administrator and adds everyone else.

## Typical workflow
1. **Register** your organization and **add sites** (Sites page).
2. **Add team members** (User Management). For a client, choose their site.
3. **Draw restricted zones** if you need them (Restricted Zones): pick the site, draw the outline on a real image, set the severity.
4. **Analyze**: Upload & Analyze takes a JPG, PNG or MP4 (up to 50 MB). Pick the site and, optionally, the camera it came from. You get a report with people counts, per-worker PPE results, evidence and a PDF.
5. **Incidents** are created automatically for clear violations (missing PPE when a PPE model is configured; restricted-zone entry). Open one to see the evidence, assign it to a manager or safety officer, add corrective actions with due dates, comment, and change its status (Open, Under Review, Assigned, Resolved, Closed). Everything is kept in the history.
6. **Alerts** appear under Notifications (and the bell) for the responsible managers, safety officers, admins and the site's clients. If email is configured they also get an email with the evidence attached.
7. **Reports** filters by site, camera, dates, violation, severity and status, with charts, site-wise and camera-wise tables, daily, weekly and monthly trends, and a PDF download. **Worker Monitoring** lists every worker detection with a CSV export.
8. **Cameras**: register, test and snapshot cameras, or connect continuous monitoring with the camera agent (`CAMERA_INTEGRATION.md`).

## How to read the results
- **People detected** counts detections in one upload (for video, the busiest sampled frame). It is **not** a count of unique workers, and a worker number is not an identity. The app does not identify people.
- **Compliant / Non-compliant / Uncertain:** Non-compliant means a required item was clearly detected as missing. **Uncertain** means the model could not tell (hidden, far away, no model). **Not supported** means no model covers the item (gloves, boots).
- **Rule-based** incidents (restricted zones) come from the AI's person detection plus a geometric rule; they cannot tell what a person is doing or whether they are allowed there.
- Every AI observation needs human review. Do not use it alone for disciplinary decisions.
- **Videos** are sampled evenly across the whole clip (up to 30 frames, at least every 2 seconds for short clips); anything between samples is not analyzed. The report shows the sampled range.
