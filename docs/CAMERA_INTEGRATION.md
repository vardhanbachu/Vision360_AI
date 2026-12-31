# Camera integration (CCTV and IP cameras)

## What "live" means here
Browsers cannot play RTSP, and a free web host cannot watch cameras all day. VISION360 AI therefore works with **real snapshots**, never simulated video:
- **Direct mode:** the server opens the RTSP/RTSPS/HTTP(S) stream, reads one frame and shows it. The camera page refreshes the snapshot about every 5 seconds while it is open. If no recent real frame exists, no image is shown.
- **Agent mode (recommended for continuous monitoring):** a small program on a computer that can reach the camera reads frames and sends them to the server over HTTPS. The camera password never leaves that computer.

Uploaded video and image analysis is separate (Upload & Analyze). Camera-tagged uploads are labelled "Uploaded footage", camera snapshots "Live snapshot".

## Registering a camera (administrators and managers)
**Live Camera Monitoring > Register camera.** Give a name, site, mode and the address, for example `rtsp://192.168.1.20:554/stream1`, **without** the username and password in the address (those are refused). Enter them in their own fields: they are stored **encrypted** (Fernet, key from `CAMERA_ENCRYPTION_KEY`, otherwise derived from `SECRET_KEY`) and never displayed. Addresses on loopback, link-local or multicast ranges are refused so the server cannot be used to probe itself.

## Connection tests
**Test connection** needs a real video frame to say "Connected". Failures say why: host name not found, port not answering (often a private network), or port answering but no frame (wrong path, wrong credentials, or an unsupported codec; H.264 is the safe choice and H.265/HEVC may not decode). "Connected" means a frame arrived at the time shown, not that the camera is connected now.

**Capture and analyze now** reads a frame and runs person detection, PPE detection (if a PPE model is configured) and zone checks. Violations create incidents with evidence under the usual alert and duplicate rules.

## Continuous monitoring with the camera agent
1. Register the camera in **Agent** mode (or press **Create agent token** on its page). The token is shown **once**; only its hash is stored.
2. On a computer that can reach the camera (any always-on PC, mini PC or Raspberry Pi with Python 3 and `opencv-python-headless`):
```bash
python scripts/camera_agent.py --server https://<your-service>.onrender.com --camera-id 1 --token <TOKEN> --rtsp "rtsp://user:password@192.168.1.20/stream1" --interval 10
```
3. Every interval it reads a frame and posts it. If the camera cannot be read it reports the failure and retries with a growing delay. After `CAMERA_ALERT_AFTER` (default 3) failures in a row, managers and safety officers get an alert, and another when frames resume. Clients are not sent camera-maintenance alerts.
4. The server accepts at most one frame per `CAMERA_MIN_INTERVAL` seconds (default 2), up to 4 MB, and analysis happens while the agent waits.

**Silent failures:** if the agent computer itself stops, nothing is sent. The camera page then shows "No frames for N min" (after `CAMERA_STALE_MINUTES`, default 5). To get an *alert* for that, set `CRON_TOKEN` and have an external scheduler call `POST /api/cron/camera-check` (header `Authorization: Bearer <CRON_TOKEN>`) every few minutes.

## Requirements for continuous monitoring
An always-on computer next to the camera running the agent, an internet connection to the deployed app, and an app that is awake (free Render sleeps after inactivity; a scheduler pinging the check endpoint keeps it awake, or use a paid plan). Analysis on the free CPU is slow, so send a frame every 10 seconds or more, not video.

## Tested and not tested
Tested during development: a real authenticated RTSP stream (a MediaMTX server with an ffmpeg-published H.264 video). Only correct credentials produced frames, special characters in passwords worked, a wrong password, wrong path and closed port failed with clear messages, and a real agent run delivered a frame that was analyzed. **Not tested:** your camera models, H.265 streams, cameras behind VPNs, long-running agent operation. Test with your own cameras before relying on them. The optional automated test `tests/test_rtsp_real.py` reads a stream you provide.
