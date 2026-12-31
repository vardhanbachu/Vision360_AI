# Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| `pip install` fails on numpy or onnxruntime | You are on Python 3.13 or an old pip. Use Python 3.12 in a fresh `.venv`. |
| Report says "FALLBACK OpenCV HOG" or few people found | The YOLOX file is missing. Run `python scripts/download_models.py yolox_s`. Settings shows whether it was found. On Render check the build log. |
| Download script says "checksum mismatch" | Partial or blocked download. The bad file is deleted; retry or check your network. SSL errors on macOS: run "Install Certificates.command" in your Python folder. |
| Everyone is "Uncertain" and no PPE incidents appear | No PPE model is configured (`PPE_MODEL_PATH`). That is expected; the app never guesses. |
| "The PPE model must be a YOLOv8 detection export" | The file has a different layout (for example built-in NMS). Use the supported file. |
| Camera test says "Port 554 did not answer" | The server cannot reach the camera, usually a private network or firewall. Use the camera agent. |
| "port answered but no video frame" | Wrong stream path, wrong username or password, or an unsupported codec (try H.264). |
| "stored camera credentials cannot be read" | `CAMERA_ENCRYPTION_KEY` (or `SECRET_KEY`) changed. Enter the camera username and password again. |
| Camera page shows no image | No recent real frame exists. Run **Test connection** or start the agent. This is deliberate: nothing is simulated. |
| Alerts show "not configured" | No email provider is set. In-app alerts still work. See `RENDER_DEPLOYMENT.md` for Brevo. |
| Email says "accepted by Brevo" but nothing arrives | Accepted is not delivered. Check the sender is verified in Brevo, spam folders and Brevo's logs. |
| Render deploy fails at build | Read the build log. Common causes: missing `DATABASE_URL`, wrong Python version, or a blocked model download. |
| Render app is slow on first visit | The free plan sleeps after inactivity. |
| Large video upload fails or times out | The free plan CPU is small. Use a shorter clip, `PERSON_MODEL=yolox_tiny` and a lower `MAX_FRAMES`. The limit is 50 MB. |
| "Too many failed attempts" | Login throttling. Wait 15 minutes or restart the app. |
| Zones do not trigger | The zone must be on the same site and, if camera-specific, the same camera; the upload must be tagged with that camera; the polygon applies to the camera view it was drawn on; a person counts as inside when the point at their feet is inside. |
| An alert link shows an error | You may lack access to that site, or you are an operator (operators cannot open incident details). |
| Database errors after an update | Back up, then see `DATABASE_SETUP.md`. New tables are created automatically; changed columns are not. |
| `psycopg2` errors | Use `postgresql://...?sslmode=require` and a reachable database; the app adds the `+psycopg2` driver itself. |
