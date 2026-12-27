"""Checks tools/forecast_matched.py: every method is scored on the same cells,
and cells with an implausible value anywhere in their record are left out."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import forecast  # noqa: E402
import forecast_matched as fm  # noqa: E402

DAY = 86_400_000


def make_grid(cells=100, passes=12, seed=3):
    rng = np.random.default_rng(seed)
    hh = rng.normal(-10, 1, (passes, cells))
    hv = hh - 7 + rng.normal(0, 0.3, (passes, cells))
    return {"id": "test", "name": "test", "times": [i * 12 * DAY for i in range(passes)],
            "hh": hh.tolist(), "hv": hv.tolist()}


def test_short_record_is_skipped():
    g = make_grid(passes=forecast.MIN_PASSES - 1)
    assert fm.score_grid(g) is None


def test_all_methods_share_one_set_of_cells():
    g = make_grid()
    hh = np.array(g["hh"])
    hh[5, :10] = np.nan  # a gap that some methods bridge and persistence does not
    g["hh"] = hh.tolist()
    r = fm.score_grid(g)
    assert r["predicted"] == len(g["times"]) - forecast.FIRST
    assert sum(r["cellsPerAcquisition"]) == r["n"]
    assert r["cellsPerAcquisition"][5 - forecast.FIRST] <= 90
    assert abs(r["last"]["skill"]) < 1e-12  # persistence against itself


def test_implausible_cells_are_left_out_everywhere():
    g = make_grid()
    hv = np.array(g["hv"])
    hv[2, 0] = 25.0  # one bright value early in the record of cell 0
    g["hv"] = hv.tolist()
    r = fm.score_grid(g)
    assert all(n == 99 for n in r["cellsPerAcquisition"])
