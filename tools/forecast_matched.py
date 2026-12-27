"""Scores every prediction method of tools/forecast.py on the same cells.

tools/forecast.py scores each method on the cells where that method gave a
prediction, so two methods can be scored on slightly different cells. This
script keeps, for each predicted acquisition, only the cells where every
method and persistence have a value, and scores all methods on those. It is
the comparison reported in the paper's prediction table.

Cells with any value outside the plausible range (-40 to +20 dB) anywhere in
their record are left out, as in the other analyses.

Usage: python tools/forecast_matched.py
Writes data/measured/forecast_matched.json and prints one line per site.
"""

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forecast as F  # noqa: E402

METHODS = ("last", "mean", "line", "trend", "learnt")
LOW_DB, HIGH_DB = -40.0, 20.0


def out_of_range(values: np.ndarray) -> np.ndarray:
    """True for cells with any value outside the plausible range."""
    with np.errstate(invalid="ignore"):
        return ((values < LOW_DB) | (values > HIGH_DB)).any(axis=0)


def score_grid(grid: dict) -> dict | None:
    """Matched scores of every method on one measured grid, or None if the
    record is too short to predict."""
    times = grid["times"]
    if len(times) < F.MIN_PASSES:
        return None
    hh = np.array(grid["hh"], float)
    hv = np.array(grid["hv"], float) if grid.get("hv") else None
    bad = out_of_range(hh)
    if hv is not None:
        bad |= out_of_range(hv)
    hh[:, bad] = np.nan
    if hv is not None:
        hv[:, bad] = np.nan

    preds = {k: [] for k in METHODS}
    truth, previous, per_acq = [], [], []
    for t in range(F.FIRST, len(times)):
        p = F.predict(hh, hv, times, t)
        ok = np.isfinite(hh[t]) & np.isfinite(hh[t - 1])
        for k in METHODS:
            ok &= np.isfinite(p[k])
        for k in METHODS:
            preds[k].append(p[k][ok])
        truth.append(hh[t][ok])
        previous.append(hh[t - 1][ok])
        per_acq.append(int(ok.sum()))

    y = np.concatenate(truth)
    sse_persist = float(((np.concatenate(previous) - y) ** 2).sum())
    sst = float(((y - y.mean()) ** 2).sum())
    result = {"name": grid["name"], "acquisitions": len(times), "predicted": len(per_acq),
              "n": int(len(y)), "cellsPerAcquisition": per_acq}
    for k in METHODS:
        guess = np.concatenate(preds[k])
        e = guess - y
        sse = float((e ** 2).sum())
        result[k] = {"rmse": float(np.sqrt((e ** 2).mean())), "mae": float(np.abs(e).mean()),
                     "skill": 1 - sse / sse_persist, "r2": 1 - sse / sst,
                     "spearman": F.spearman(guess, y)}
    return result


def best(r: dict, measure: str) -> str:
    """Method with the lowest value at two decimals; ties go to the earlier method."""
    return min(METHODS, key=lambda k: (round(r[k][measure], 2), METHODS.index(k)))


def main() -> None:
    out = {}
    for path in sorted(F.OUT_DIR.glob("*_grid.json")):
        grid = json.loads(path.read_text())
        r = score_grid(grid)
        if r is not None:
            out[grid["id"]] = r
    (F.OUT_DIR / "forecast_matched.json").write_text(json.dumps(out, indent=1) + "\n")
    for r in out.values():
        cols = " ".join(f"{k} {r[k]['rmse']:.2f}" for k in METHODS)
        print(f"{r['name'][:30]:30} pred {r['predicted']:2} n {r['n']:6} | RMSE {cols} | "
              f"ridge skill {r['learnt']['skill']:+.2f}")
    print("lowest RMSE:", dict(Counter(best(r, "rmse") for r in out.values())))
    print("lowest MAE: ", dict(Counter(best(r, "mae") for r in out.values())))


if __name__ == "__main__":
    main()
