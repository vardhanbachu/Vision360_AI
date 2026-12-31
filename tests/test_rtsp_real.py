"""Optional: reads a REAL camera stream. Set RTSP_TEST_URL (with credentials if needed) to run it, for example against a local MediaMTX + ffmpeg stream or your own camera."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import ui

URL = os.getenv("RTSP_TEST_URL")

@pytest.mark.skipif(not URL, reason="set RTSP_TEST_URL to test a real RTSP stream")
def test_grab_frame_from_a_real_rtsp_stream():
    frame = ui.grab_frame(URL)
    assert frame is not None and frame.shape[0] > 0 and frame.shape[2] == 3
    assert ui.grab_frame(URL.rstrip("/") + "-does-not-exist") is None
