#!/usr/bin/env python3
"""Score detect.py against independently prepared, grid-aligned reference masks.

    python tools/evaluate_detection.py --grid SITE_grid.json --reference labels.json

Prints JSON to stdout; does not write measurements, labels, or detector artifacts.
See docs/DETECTION_EVALUATION.md for the input contract and scientific limits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

import detect as D


def validate(grid: dict, grid_bytes: bytes, reference: dict) -> None:
    """Reject ambiguous identity, unsupported labels and implicit alignment."""
    def require(ok, message):
        if not ok:
            raise ValueError(message)

    def number(value):
        return type(value) in (int, float) and math.isfinite(value)

    require(isinstance(reference, dict) and isinstance(grid, dict), "Inputs must be JSON objects")
    require(type(reference.get("schemaVersion")) is int and reference["schemaVersion"] == 1, "Unsupported schemaVersion")
    require(reference.get("evaluationKind") == "independent_reference" and reference.get("independent") is True,
            "Reference must explicitly declare independent_reference and independent=true")
    for key in ("source", "alignment"):
        require(isinstance(reference.get(key), str) and bool(reference[key].strip()), f"A non-empty {key} is required")
    require(reference.get("gridSha256") == hashlib.sha256(grid_bytes).hexdigest(), "gridSha256 does not match the exact grid file")
    require(isinstance(grid.get("id"), str) and reference.get("siteId") == grid["id"], "siteId does not match the grid")
    require("eventTime" in reference, "eventTime must be explicit: UTC milliseconds or null")
    require(reference["eventTime"] is None or number(reference["eventTime"]), "eventTime must be finite UTC milliseconds or null")
    n, times, files = grid.get("n"), grid.get("times"), grid.get("files")
    require(type(n) is int and n > 0, "Grid n must be a positive integer")
    require(isinstance(times, list) and bool(times) and all(number(t) for t in times), "Grid times must be finite and nonempty")
    require(all(a < b for a, b in zip(times, times[1:])), "Grid times must be strictly increasing")
    require(isinstance(files, list) and len(files) == len(times) and all(isinstance(f, str) and f for f in files), "Grid files must identify every acquisition")
    require(len(set(files)) == len(files), "Duplicate grid acquisition files")
    for channel in ("hh", "hv"):
        values = grid.get(channel)
        if channel == "hv" and values is None:
            continue
        require(isinstance(values, list) and len(values) == len(times), f"Invalid {channel} history")
        for row in values:
            if channel == "hv" and row is None:
                continue
            require(isinstance(row, list) and len(row) == n * n, f"Invalid {channel} grid shape")
            require(all(v is None or number(v) for v in row), f"Invalid {channel} value: use null for missing data")
    observations = reference.get("passes")
    require(isinstance(observations, list) and bool(observations), "Reference passes must be nonempty")
    seen = set()
    for observation in observations:
        require(isinstance(observation, dict), "Each reference pass must be an object")
        time = observation.get("time")
        require(number(time) and time in times, "Reference acquisition time is absent from the grid")
        require(time not in seen, "Duplicate reference acquisition")
        seen.add(time)
        require(observation.get("file") == files[times.index(time)], "Reference acquisition file/time mismatch")
        labels = observation.get("labels")
        require(isinstance(labels, list) and len(labels) == n * n, "Labels must have exactly n*n cells in grid order")
        require(all(v is None or type(v) is int and v in (0, 1) for v in labels), "Labels must be 0, 1 or null (unknown)")


def evaluate(grid_bytes: bytes, reference: dict) -> dict:
    """Re-run the existing detector in memory; score only labelled valid cells."""
    grid = json.loads(grid_bytes)
    validate(grid, grid_bytes, reference)
    result = D.detect(grid, reference["eventTime"], include_masks=True)
    judged = {row["time"]: row for row in (result or {}).get("byDate", [])}
    rows = []
    for observation in reference["passes"]:
        labels = observation["labels"]
        known = np.array([x is not None for x in labels], dtype=bool)
        truth = np.array([x == 1 for x in labels], dtype=bool)
        row = judged.get(observation["time"])
        valid = row["_valid"] if row else np.zeros(len(labels), dtype=bool)
        predicted = row["_mask"] if row else np.zeros(len(labels), dtype=bool)
        domain = known & valid
        metrics = D.evaluate_mask(predicted, truth, domain)
        rows.append({
            "time": observation["time"], "file": observation["file"],
            "status": "not_judged" if row is None else "evaluated" if domain.any() else "no_evaluable_cells",
            "labelled": int(known.sum()), "unknown": int((~known).sum()),
            "excludedLabelled": int((known & ~valid).sum()),
            "referencePositive": int(truth.sum()),
            "excludedReferencePositive": int((truth & ~valid).sum()),
            "grade": row["grade"] if row else None,
            "baseline": row["baseline"] if row else None,
            "history": row["history"] if row else None,
            "metrics": metrics,
        })
    overall = D.metrics_from_counts(*(sum(r["metrics"][k] for r in rows) for k in ("tp", "fp", "fn", "tn")))
    return {
        "schemaVersion": 1, "evaluationKind": "independent_reference",
        "siteId": grid["id"], "gridSha256": hashlib.sha256(grid_bytes).hexdigest(),
        "detectorCodeSha256": hashlib.sha256(Path(D.__file__).read_bytes()).hexdigest(),
        "source": reference["source"], "alignment": reference["alignment"],
        "independence": "Declared by the reference author; not independently verified by this tool.",
        "eventTime": reference["eventTime"], "passes": rows, "overall": overall,
        "aggregation": "Micro: sum TP/FP/FN/TN over labelled, detector-valid cells in the supplied acquisitions. Repeated cells and neighbouring cells are not independent samples.",
        "limits": "Unknown labels and detector exclusions are not true negatives. Inspect excludedLabelled and excludedReferencePositive before interpreting scores. IoU measures agreement with supplied masks, not causal attribution or boundary accuracy below the grid resolution. This is retrospective evaluation using the detector's existing preprocessing, not an online deployment simulation.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grid", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = evaluate(args.grid.read_bytes(), json.loads(args.reference.read_bytes()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Evaluation refused: {error}\n")
    print(json.dumps(report, indent=2, allow_nan=False))
