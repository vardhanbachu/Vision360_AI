"""Hazard detector registry. Only detectors with a real, validated model belong here. None are installed in this version.

To add one, write an object with key, label, requirement, available() and detect(img, people), then call register().
detect() returns [{"key": ..., "label": ..., "severity": "High", "count": n, "workers": [(number, confidence)]}] for real detections only.
"""
import os

REGISTRY = []
def register(detector): REGISTRY.append(detector)

class NotAvailable:
    """Placeholder that never detects anything. It exists so the feature is shown honestly as unavailable."""
    def __init__(self, key, label, requirement, env): self.key, self.label, self.requirement, self.env = key, label, requirement, env
    def available(self): return False
    def reason(self):
        extra = f" {self.env} is set, but this version has no validated integration for it." if os.getenv(self.env) else ""
        return f"Not available. Needs {self.requirement}.{extra}"
    def detect(self, img, people): return []

PLACEHOLDERS = [NotAvailable("smoking", "Smoking", "a validated smoking or action-recognition model tested on site footage", "SMOKING_MODEL_PATH"),
                NotAvailable("machinery", "Unsafe proximity to machinery", "a construction-vehicle detector model plus calibrated distance rules", "MACHINERY_MODEL_PATH")]

def status():
    """Rows for the status panel: (label, state, detail)."""
    rows = [("Restricted-zone entry", "Active", "Rule-based: the AI person detector finds people and the system checks their position against drawn zones. It cannot tell what a person is doing or whether they are authorised."),
            ("Helmet and vest", "Needs a model", "Active only when a PPE model is configured and validated. See the PPE model settings.")]
    rows += [(d.label, "Available" if d.available() else "Unavailable", "Real detector registered." if d.available() else d.reason()) for d in PLACEHOLDERS + REGISTRY]
    return rows

def run_all(img, people):
    found = []
    for d in REGISTRY:
        if d.available(): found += d.detect(img, people)
    return found
