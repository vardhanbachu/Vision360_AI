# Installation guide (macOS)

Tested on Python 3.12 with Apple Silicon and Intel Macs. Python 3.13 is **not** supported yet (some pinned packages have no wheels).

## 1. Prerequisites
```bash
brew install python@3.12 git      # skip what you already have
python3.12 --version              # must print 3.12.x
```

## 2. Get the code and create a virtual environment
```bash
unzip VISION360_AI_FINAL.zip && cd VISION360_AI
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## 3. Download the person-detection model (about 36 MB, checksum verified)
```bash
python scripts/download_models.py yolox_s            # better accuracy; use yolox_tiny on slow machines
python scripts/download_models.py yolox_s --sample   # optional: also a public test video for the real-model test
```
Without a model file the app still starts and falls back to OpenCV HOG, which misses many people. The engine used is shown in every report. If the download fails with an SSL error on macOS, run "Install Certificates.command" from your Python folder in Applications.

## 4. Configure
```bash
cp .env.example .env     # edit the placeholders; everything is optional for local use
set -a; source .env; set +a
```
Locally leave `DATABASE_URL` unset: the app then creates `instance/vision360.db` (SQLite). Set `SECRET_KEY` and `CAMERA_ENCRYPTION_KEY` to long random strings (`python -c "import secrets;print(secrets.token_urlsafe(48))"`) if you store camera passwords.

## 5. Run
```bash
flask --app app run          # http://127.0.0.1:5000
```
Open the address, choose **Register**, create your organization (you become its administrator), add a **Site**, then use **Upload & Analyze**.

## 6. Run the tests
```bash
python -m pytest -q
```
See `TESTING_GUIDE.md` for what is covered and what is skipped.

## 7. Optional PPE (helmet and vest) detection
PPE results stay "Unknown" until you configure a PPE model. Read `AI_MODEL_DOCUMENTATION.md` first (licence and validation requirements), then:
```bash
python scripts/download_models.py ppe_yolo26s
export PPE_MODEL_PATH=models/ppe_yolo26s.onnx
```

## Uploading to GitHub
Create a repository, copy the extracted folder into it and commit. `.gitignore` already excludes `.env`, databases, virtual environments and model files, so no secrets or large files are committed. Check `git status` before the first commit. The `patches/` folder in the ZIP is only for reference and may be deleted.
