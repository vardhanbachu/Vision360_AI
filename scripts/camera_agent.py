"""Camera agent: runs on a computer inside the camera's network and sends snapshots to VISION360 AI over HTTPS.

Usage: python scripts/camera_agent.py --server https://your-app.onrender.com --camera-id 1 --token TOKEN --rtsp rtsp://user:pass@192.168.1.20/stream --interval 15
The camera address and password never leave this computer. Only needs Python and opencv-python-headless.
"""
import argparse, json, time, urllib.error, urllib.request

def read_frame(source):
    import cv2
    cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 8000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, 8000])
    try:
        ok, frame = cap.read()
        return cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes() if ok else None
    finally: cap.release()

def post(server, camera_id, token, path, body, content_type):
    request = urllib.request.Request(f"{server.rstrip('/')}/api/cameras/{camera_id}/{path}", body, {"Authorization": f"Bearer {token}", "Content-Type": content_type})
    try:
        with urllib.request.urlopen(request, timeout=60) as response: return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error: return error.code, {}

def run_once(server, camera_id, token, source):
    """One cycle. Returns (status, reply); reports an offline camera to the server instead of staying silent."""
    jpeg = read_frame(source)
    if jpeg is None: return post(server, camera_id, token, "offline", json.dumps({"error": "The agent could not read a frame from the camera."}).encode(), "application/json")
    return post(server, camera_id, token, "frame", jpeg, "image/jpeg")

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); [ap.add_argument(f"--{k}", required=True) for k in ("server", "camera-id", "token", "rtsp")]; ap.add_argument("--interval", type=int, default=15)
    args, delay = ap.parse_args(), 0
    while True:
        try: status, reply = run_once(args.server, args.camera_id, args.token, args.rtsp); delay = 0 if status == 200 else min(300, max(5, delay * 2 or 5))
        except Exception as error: print("error:", type(error).__name__); delay = min(300, max(5, delay * 2 or 5))
        print(time.strftime("%H:%M:%S"), "ok" if delay == 0 else f"retrying in {delay}s")
        time.sleep(max(args.interval, delay))
