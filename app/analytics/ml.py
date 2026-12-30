"""Optional hook for a trained classifier (proposal T2/T3).

Not used by default. When you have labelled data (export it from the dashboard:
/api/export/samples.csv and /api/export/labels.csv), train a model offline, save it
with joblib to ``models/state_clf.joblib`` and enable it in config.toml. The
engine keeps the voting / hysteresis / level logic and only swaps the raw state.

Contract:  predict(features: dict) -> tuple[str, float]   (state code S2..S6, confidence)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

FEATURE_ORDER = ["rms_ratio", "impact_rate", "persist", "crest", "kurt", "centroid", "ch_ratio", "current_a"]


def load_classifier(path: str | Path) -> Callable[[dict[str, Any]], tuple[str, float]] | None:
    p = Path(path)
    if not p.exists():
        return None
    try:
        import joblib  # optional dependency (pip install scikit-learn joblib)
    except ImportError:
        return None
    model = joblib.load(p)

    def predict(feat: dict[str, Any]) -> tuple[str, float]:
        x = [[float(feat.get(k) or 0.0) for k in FEATURE_ORDER]]
        proba = model.predict_proba(x)[0]
        idx = int(proba.argmax())
        return str(model.classes_[idx]), float(proba[idx])

    return predict
