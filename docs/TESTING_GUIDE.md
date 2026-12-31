# Testing guide

```bash
source .venv/bin/activate
python -m pytest -q                        # everything
python -m pytest -q tests/test_zones.py    # one area
```
Result of the final run: 216 passed, 2 skipped, 0 failed (the 2 skips are optional real-model and real-RTSP tests) With the model files downloaded (`scripts/download_models.py yolox_s yolox_tiny ppe_yolo26s --sample`) the same suite gives 217 passed, 1 skipped.

## What the tests cover
Authentication and registration, roles and permissions, organization and site isolation, field lengths and PostgreSQL-safe values, YOLOX decoding, letterbox, NMS, model selection and fallbacks, PPE label parsing and body-region matching, worker records and CSV export, incident creation, severity, duplicate suppression, assignment, corrective actions and history, targeted alerts, Brevo requests and failure handling, the reports dashboard and PDFs, camera registration, encrypted credentials, connection failures, snapshots, the agent API, restricted zones, hazard status, video sampling over the whole clip, the whole-application link and form crawl for every role, login throttling and headers, configuration files and documentation consistency.

## What is mocked (and therefore proves wiring, not accuracy)
- **Stand-in detections** (`tests/helpers.py`) replace the PPE model and sometimes the person model so violations can be created deterministically. They test logic, alerts and permissions, never detection quality.
- **Brevo HTTP calls** are mocked: no email is ever sent by the tests.
- **Fake ONNX sessions** test decoding and error handling.

## What is real
Real OpenCV video decoding and seeking, real YOLOX inference (when the model is downloaded), a real HTTP server serving a real video for frame capture, a real agent talking to a real server, PDF generation and SQLite. The main flows were also run by hand on PostgreSQL 16 and against a real RTSP stream during development; those runs are not part of the automatic suite.

## Skipped tests (by design)
- `test_real_model_on_real_footage` runs only when `models/yolox_s.onnx` and `models/vtest.avi` exist (`python scripts/download_models.py yolox_s yolox_tiny --sample`).
- `test_rtsp_real.py` runs only when `RTSP_TEST_URL` points to a real stream, for example `RTSP_TEST_URL="rtsp://user:p%40ss@host:8554/live" python -m pytest tests/test_rtsp_real.py`.

## Not covered by any automatic test
Detection accuracy on real construction sites, your real cameras, Render hosting, real email delivery, touch-screen zone drawing, load and long-running behaviour, and visual PDF layout (checked only structurally). Test these yourself before relying on the system.
