# AI models: what works, what does not

## Summary
| Capability | State | How |
|---|---|---|
| Person detection and counting | **Works** (real model) | YOLOX (COCO), Apache-2.0 |
| Helmet and safety vest | **Works only with a PPE model you configure**; class mapping verified, accuracy **not** validated on your sites | `ppe_yolo26s` candidate below |
| Gloves | **Not available** | no model with this class |
| Safety boots/shoes | **Not available** | no model with this class |
| Smoking | **Not available** | needs a validated action-recognition model; none installed |
| Unsafe proximity to machinery | **Not available** | needs a construction-vehicle detector plus calibrated distance rules |
| Restricted-zone entry | **Works, rule-based** | the AI finds people, the system checks their feet against a drawn polygon |
| Tracking / unique workers | **Not implemented** | counts are detections per frame, not unique people |
Anything unavailable is shown as unavailable or "Not supported" in the app, and nobody is ever marked compliant for a category without model support.

## Person detection: YOLOX
`yolox_tiny`, `yolox_s` (default) and `yolox_m` from the Megvii YOLOX releases (Apache-2.0), downloaded and checksum-verified by `scripts/download_models.py`. Select with `PERSON_MODEL` (or `PERSON_MODEL_PATH`). Input is BGR 0-255 letterboxed to the model size; output is decoded with grid and stride, scored by objectness times person-class, then non-maximum suppression (`PERSON_CONF` 0.35, `PERSON_NMS` 0.55). On sample street footage YOLOX-S found all people in four hand-counted frames, with a few false boxes (for example a camera tripod); OpenCV HOG found about 60%. It misses hidden or tiny people and can mistake objects for people. It was not validated on construction-site footage. If the model file is missing or broken the app falls back to HOG and says so.

## PPE: the evaluated candidate (`ppe_yolo26s`)
- **Source:** PPE Guard by VoxDroid, release v2.0.0, file `ppe-yolo26s.onnx` (38 MB). `python scripts/download_models.py ppe_yolo26s` saves it as `models/ppe_yolo26s.onnx` and verifies SHA-256 `be9cf5411f135710f20ba2eb54deb0266003a7af074b6707ba7b0863eac3fd64`.
- **Classes (read from the file):** Hardhat, NO-Hardhat, Safety Vest, NO-Safety Vest, Mask, NO-Mask, Person, Safety Cone, machinery, vehicle. They are mapped by exact name to helmet yes/no and vest yes/no. Masks, cones, machinery and vehicles are **ignored**. Unknown or ambiguous labels never raise alerts.
- **Format and preprocessing (checked):** YOLOv8-style output `(1, 14, 8400)` (4 box values plus 10 classes, no built-in NMS, `end2end: False`), 640x640 input, RGB, scaled 0-1, image stretched to 640. The parser validates this shape and refuses other layouts.
- **Licence (important):** the model weights and Ultralytics export are **AGPL-3.0**; the PPE Guard code is MIT; the training dataset (Roboflow "Construction Site Safety") is CC BY 4.0 and needs attribution. AGPL has obligations if you distribute the software or offer it as a network service. Check them with your supervisor or a legal adviser before commercial use.
- **Author-reported accuracy** (on 82 held-out images of that public dataset, not on your sites): precision 0.940, recall 0.765, mAP50 0.822. The author notes bare heads (NO-Hardhat) are hardest, and small, distant, dark or occluded workers reduce accuracy.
- **Our own check:** one real photograph of seven people (three in white hard hats and hi-vis vests, four without): the full pipeline produced 3 compliant and 4 non-compliant workers, all correct. One image proves wiring, class mapping and preprocessing. It says **nothing about accuracy**.
- **Not used:** `ppe-yolov8s.pt` from the same release is PyTorch only and would need exporting with Ultralytics.

## How to configure
```bash
python scripts/download_models.py ppe_yolo26s
export PPE_MODEL_PATH=models/ppe_yolo26s.onnx
export REQUIRED_PPE=helmet,vest          # categories that make a worker non-compliant
```
Thresholds: `PPE_CONF` 0.5 for any detection, `PPE_VIOLATION_CONF` 0.6 for a "missing" result (higher on purpose, to reduce false alerts), `PPE_MIN_PERSON_HEIGHT` 60 pixels (smaller people stay "unknown"). A PPE box is given to one person only if it lies in the expected body region (helmet near the head, vest on the torso); conflicting or ambiguous evidence stays "Unknown".

## How to validate it before trusting it (required)
1. Collect 50 to 100 photos or frames from your own sites that the model has not seen: close and far workers, shadows, night, rain, caps and ordinary hats, high-visibility jackets that are not vests.
2. Write down for each person whether a helmet and vest are really worn.
3. Upload them and compare with the Worker Monitoring page (the CSV export helps).
4. Count the "missing" alerts that were correct (precision), the real violations found (recall) and the workers left Unknown. Decide your own acceptance level, for example at least 80% of "missing" alerts correct, before relying on alerts.
5. If results are weak, fine-tune on your own images or use a different model. Do not use results for disciplinary decisions without human review.

## Testing a model with the application
```bash
python -m pytest tests/test_person_detector.py tests/test_ppe_matching.py     # decoding, letterbox, NMS, labels, fallbacks, real-model test if downloaded
python scripts/download_models.py yolox_s --sample && python -m pytest -q     # real person model on real footage
```

## Adding smoking or machinery detection later
`hazards.py` is the integration point: write a detector object with `available()` and `detect(image, people)` that returns real detections and add it to the registry. Until one exists and is validated these features stay "Unavailable". A test with a clearly labelled stand-in detector proves the plumbing only, not any real detection.
