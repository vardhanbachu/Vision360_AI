"""Shared stand-ins: PPE evidence (not a real model). Tests using this check our logic, not AI accuracy."""
import io
import cv2, numpy as np
import detector, person_detector as pd

ONE = [((100, 50, 200, 400), 0.91)]
THREE = ONE + [((330, 50, 200, 400), 0.8), ((560, 50, 200, 400), 0.7)]
def png(): return cv2.imencode(".png", np.full((600, 800, 3), 80, np.uint8))[1].tobytes()

class Env:
    def __init__(self, monkeypatch, with_gloves=False):
        self.people, self.missing, self.gloves = ONE, ("helmet",), with_gloves
        monkeypatch.setattr(pd, "detect_people", lambda img: self.people)
        monkeypatch.setattr(detector, "model_path", lambda: "stand-in")
        monkeypatch.setattr(detector, "yolo", self.yolo)
    def yolo(self, img, path, conf=None):
        found = []
        for box, _ in self.people:
            for item, no, yes, y, h in (("helmet", "nohardhat", "hardhat", 60, 50), ("vest", "nosafetyvest", "safetyvest", 200, 80)):
                found.append((no if item in self.missing else yes, [box[0] + 70, y, 60, h], 0.9))
        return found, ["person", "hardhat", "nohardhat", "safetyvest", "nosafetyvest"]
    def upload(self, client, site=1, name="cam.png", camera=None):
        data = {"site_id": site, "file": (io.BytesIO(png()), name)}
        if camera: data["camera_id"] = camera
        return client.post("/analyze", data=data)
