import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from app.config import DEFAULTS, Section, _merge


def make_cfg(**over):
    data = copy.deepcopy(DEFAULTS)
    data = _merge(data, {
        "storage": {"path": ":memory:", "sample_every_s": 1},
        "mqtt": {"enabled": False},
        "simulator": {"enabled": False},
        "weather": {"enabled": False},
        "analytics": {"cal_seconds": 5, "deescalate_s": 6, "l2_after_s": 3, "l3_after_s": 2, "stale_s": 3},
    })
    data = _merge(data, over)
    return Section(data)


@pytest.fixture
def cfg():
    return make_cfg()
