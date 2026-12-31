"""Download YOLOX weights (Apache-2.0) and, with --sample, OpenCV's pedestrian test video."""
import hashlib, os, sys, urllib.request

YOLOX = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/"
FILES = {
    "yolox_tiny": (YOLOX + "yolox_tiny.onnx", "427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7"),
    "yolox_s": (YOLOX + "yolox_s.onnx", "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"),
    "yolox_m": (YOLOX + "yolox_m.onnx", "21ff6cfdeb53b013bac2249599e55f00bff3cfdfdab37ed7a4620818c1d15b3f"),
    "ppe_yolo26s": ("https://github.com/VoxDroid/ppe-guard/releases/download/v2.0.0/ppe-yolo26s.onnx", "be9cf5411f135710f20ba2eb54deb0266003a7af074b6707ba7b0863eac3fd64"),
    "vtest": ("https://raw.githubusercontent.com/opencv/opencv/4.10.0/samples/data/vtest.avi",
              "45cddc9490be69345cbdab64ca583be65987e864ca408038e648db99e10516cf"),
}
folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
names = [a for a in sys.argv[1:] if a != "--sample"] or ["yolox_s"]
if "--sample" in sys.argv:
    names.append("vtest")
for name in names:
    url, digest = FILES[name]
    target = os.path.join(folder, name + (".avi" if name == "vtest" else ".onnx"))
    if not os.path.exists(target):
        print("Downloading", name)
        urllib.request.urlretrieve(url, target + ".part")
        os.replace(target + ".part", target)
    with open(target, "rb") as f:
        if hashlib.sha256(f.read()).hexdigest() != digest:
            os.remove(target)
            sys.exit(f"{name}: checksum mismatch, file removed")
    print("OK", target)
