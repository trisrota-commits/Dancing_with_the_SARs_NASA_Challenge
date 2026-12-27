"""Detector scoring tests; all arrays here are synthetic, not field labels."""
import sys
import hashlib
import importlib
import json
import copy
import subprocess
import tempfile
import warnings
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import detect as D
from test_detect import grid, patch, put


class MaskMetricsTests(unittest.TestCase):
    def test_counts_and_metrics_on_known_masks(self):
        score = getattr(D, "evaluate_mask", None)
        self.assertTrue(callable(score), "detect.evaluate_mask is required")
        result = score(
            np.array([1, 1, 0, 0, 1], dtype=bool),
            np.array([1, 0, 1, 0, 0], dtype=bool),
            np.array([1, 1, 1, 1, 0], dtype=bool),
        )
        self.assertEqual({k: result[k] for k in ("tp", "fp", "fn", "tn")},
                         {"tp": 1, "fp": 1, "fn": 1, "tn": 1})
        self.assertEqual(result["evaluated"], 4)
        for key in ("precision", "recall", "f1", "fpr"):
            self.assertEqual(result[key], 0.5)
        self.assertAlmostEqual(result["iou"], 1 / 3)


    def test_empty_and_zero_detection_conventions(self):
        for counts, expected in [
            ((0, 0, 0, 0), (None, None, None, None, None)),
            ((0, 0, 0, 8), (None, None, None, 0.0, None)),
            ((0, 0, 2, 8), (None, 0.0, 0.0, 0.0, 0.0)),
            ((0, 2, 0, 8), (0.0, None, 0.0, 0.2, 0.0)),
            ((2, 0, 0, 0), (1.0, 1.0, 1.0, None, 1.0)),
        ]:
            with self.subTest(counts=counts):
                result = D.metrics_from_counts(*counts)
                self.assertEqual(tuple(result[k] for k in ("precision", "recall", "f1", "fpr", "iou")), expected)

    def test_invalid_masks_and_counts_are_rejected(self):
        a = np.array([True, False])
        for pred, truth, valid in [(a, a[:1], a), (a, a, [1, 0]), (a, [1, np.nan], a)]:
            with self.assertRaises(ValueError):
                D.evaluate_mask(pred, truth, valid)
        for value in (-1, 0.5, True):
            with self.assertRaises(ValueError):
                D.metrics_from_counts(value, 0, 0, 0)


class DetectorMaskTests(unittest.TestCase):
    def test_opt_in_masks_are_the_actual_detector_decisions(self):
        g = put(grid(), patch(), -4.0, 7)
        result = D.detect(g, include_masks=True)
        hh, hv = D.read(g)
        expected = D.judge(hh, hv, list(range(7)), 7, g["n"])
        np.testing.assert_array_equal(result["byDate"][-1]["_mask"], expected["kept"])
        np.testing.assert_array_equal(result["byDate"][-1]["_valid"], expected["valid"])
        self.assertTrue(all("_mask" not in row for row in D.detect(g)["byDate"]))


class ReferenceEvaluationTests(unittest.TestCase):
    def example(self):
        g = put(grid(), patch(), -4.0, 7)
        raw = json.dumps(g).encode()
        labels = patch().astype(int).tolist()
        labels[0] = None
        reference = {
            "schemaVersion": 1, "evaluationKind": "independent_reference",
            "independent": True, "source": "Synthetic fixture only; not a field reference",
            "alignment": "Fixture labels share the generated grid cell order",
            "gridSha256": hashlib.sha256(raw).hexdigest(), "siteId": g["id"],
            "eventTime": None,
            "passes": [{"time": g["times"][-1], "file": g["files"][-1], "labels": labels}],
        }
        return g, raw, reference

    def test_reference_evaluation_uses_detector_masks_and_excludes_unknowns(self):
        spec = importlib.util.find_spec("evaluate_detection")
        self.assertIsNotNone(spec, "the reference evaluator is required")
        evaluator = importlib.import_module("evaluate_detection")
        g, raw, reference = self.example()
        report = evaluator.evaluate(raw, reference)
        judged = D.detect(g, include_masks=True)["byDate"][-1]
        valid = judged["_valid"].copy()
        valid[0] = False
        expected = D.evaluate_mask(judged["_mask"], patch(), valid)
        self.assertEqual(report["passes"][0]["metrics"], expected)
        self.assertEqual(report["overall"], expected)
        self.assertEqual(report["passes"][0]["unknown"], 1)
        self.assertEqual(report["evaluationKind"], "independent_reference")
        self.assertEqual(report["source"], reference["source"])
        self.assertEqual(report["gridSha256"], reference["gridSha256"])
        self.assertEqual(json.loads(raw), g)

    def test_reference_identity_and_labels_fail_closed(self):
        evaluator = importlib.import_module("evaluate_detection")
        _, raw, original = self.example()
        mutations = [
            lambda r: r.update(gridSha256="0" * 64),
            lambda r: r.update(siteId="another-site"),
            lambda r: r.update(independent=False),
            lambda r: r.update(evaluationKind="synthetic_injection"),
            lambda r: r.update(schemaVersion=2),
            lambda r: r.update(source=""),
            lambda r: r.update(alignment=""),
            lambda r: r.pop("eventTime"),
            lambda r: r.update(eventTime=float("nan")),
            lambda r: r.update(eventTime=True),
            lambda r: r.update(passes=[]),
            lambda r: r["passes"].append(copy.deepcopy(r["passes"][0])),
            lambda r: r["passes"][0].update(file="wrong-acquisition.h5"),
            lambda r: r["passes"][0].update(time=123),
            lambda r: r["passes"][0].update(labels=[1]),
            lambda r: r["passes"][0]["labels"].__setitem__(0, 2),
            lambda r: r["passes"][0]["labels"].__setitem__(0, float("nan")),
            lambda r: r["passes"][0]["labels"].__setitem__(0, "0"),
        ]
        for i, mutate in enumerate(mutations):
            with self.subTest(case=i):
                reference = copy.deepcopy(original)
                mutate(reference)
                with self.assertRaises(ValueError):
                    evaluator.evaluate(raw, reference)

    def test_cli_is_read_only_and_outputs_actual_scoring(self):
        _, raw, reference = self.example()
        with tempfile.TemporaryDirectory(prefix="cloudpiercer-evaluation-") as tmp:
            folder = Path(tmp)
            grid_path, labels_path = folder / "grid.json", folder / "labels.json"
            grid_path.write_bytes(raw)
            labels_raw = json.dumps(reference).encode()
            labels_path.write_bytes(labels_raw)
            command = [sys.executable, "-B", str(Path(D.__file__).with_name("evaluate_detection.py")),
                       "--grid", str(grid_path), "--reference", str(labels_path)]
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["overall"]["evaluated"], 575)
            self.assertEqual(grid_path.read_bytes(), raw)
            self.assertEqual(labels_path.read_bytes(), labels_raw)
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["grid.json", "labels.json"])
            reference["gridSha256"] = "bad"
            labels_path.write_text(json.dumps(reference))
            refused = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(refused.returncode, 2)
            self.assertEqual(refused.stdout, "")
            self.assertIn("gridSha256", refused.stderr)


    def test_micro_pooling_and_unjudged_pass_are_explicit(self):
        evaluator = importlib.import_module("evaluate_detection")
        g, raw, reference = self.example()
        reference["eventTime"] = g["times"][6] - 1
        reference["passes"].insert(0, {"time": g["times"][0], "file": g["files"][0], "labels": [1] * 576})
        reference["passes"].append({"time": g["times"][6], "file": g["files"][6], "labels": [0] * 576})
        report = evaluator.evaluate(raw, reference)
        skipped = report["passes"][0]
        self.assertEqual(skipped["status"], "not_judged")
        self.assertEqual(skipped["excludedReferencePositive"], 576)
        self.assertEqual(skipped["metrics"]["evaluated"], 0)
        self.assertIsNone(skipped["metrics"]["recall"])
        pooled = D.metrics_from_counts(*(sum(p["metrics"][k] for p in report["passes"]) for k in ("tp", "fp", "fn", "tn")))
        self.assertEqual(report["overall"], pooled)
        actual = D.detect(g, reference["eventTime"], include_masks=True)
        row = next(r for r in actual["byDate"] if r["time"] == reference["passes"][-1]["time"])
        self.assertEqual(report["passes"][-1]["history"], row["history"])
        self.assertEqual(report["passes"][-1]["metrics"], D.evaluate_mask(row["_mask"], np.zeros(576, dtype=bool), row["_valid"]))

    def test_unknown_and_invalid_cells_are_not_true_negatives(self):
        evaluator = importlib.import_module("evaluate_detection")
        g, _, reference = self.example()
        g["hh"][0][1] = -145.0
        raw = json.dumps(g).encode()
        reference["gridSha256"] = hashlib.sha256(raw).hexdigest()
        reference["passes"][0]["labels"] = [None] * 576
        reference["passes"][0]["labels"][1] = 1
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="All-NaN slice encountered", category=RuntimeWarning)
            report = evaluator.evaluate(raw, reference)
        row = report["passes"][0]
        self.assertEqual(row["status"], "no_evaluable_cells")
        self.assertEqual(row["unknown"], 575)
        self.assertEqual(row["excludedLabelled"], 1)
        self.assertEqual(row["excludedReferencePositive"], 1)
        self.assertEqual(report["overall"]["tn"], 0)
        self.assertIsNone(report["overall"]["iou"])

    def test_malformed_grid_is_rejected_before_scoring(self):
        evaluator = importlib.import_module("evaluate_detection")
        g, _, reference = self.example()
        for mutate in [lambda x: x.update(n=0), lambda x: x["times"].reverse(),
                       lambda x: x["files"].__setitem__(0, x["files"][1]),
                       lambda x: x["hh"][0].pop(), lambda x: x["hh"][0].__setitem__(0, float("inf"))]:
            changed = copy.deepcopy(g)
            mutate(changed)
            raw = json.dumps(changed).encode()
            reference["gridSha256"] = hashlib.sha256(raw).hexdigest()
            with self.assertRaises(ValueError):
                evaluator.evaluate(raw, reference)


if __name__ == "__main__":
    unittest.main()
