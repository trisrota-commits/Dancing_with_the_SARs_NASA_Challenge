# Detector evaluation for the paper

The paper follows this flow, without changing or removing the app's decorative features:

1. **Event matching:** `js/feeds.js` normalises agency reports; `js/incidents.js` merges candidate reports. Proximity is not causal attribution.
2. **Acquisition selection:** `js/nisar.js` and `tools/measure.py` select compatible acquisitions. Report the exact products, track, polarisation and dates.
3. **Calibrated measurement:** `tools/measure.py` averages GCOV linear power, then converts to dB. Preview brightness is not a calibrated measurement.
4. **Detection/prediction evaluation:** use mask metrics below for detection, and MAE/RMSE plus persistence-relative skill for backscatter prediction. Keep synthetic experiments separate from independent references.
5. **Interpretable display:** `js/measured.js` shows measured series, detector outputs and explicitly labelled synthetic performance. A flag indicates an anomaly, not a confirmed physical cause.

## Metric contract

The shared implementation is `tools/detect.py:evaluate_mask`, with `metrics_from_counts` used to pool counts. Inputs are aligned boolean prediction, reference and valid-domain masks of identical shape. Outside the valid domain nothing is counted.

| Field | Definition |
| --- | --- |
| `tp`, `fp`, `fn`, `tn` | Confusion counts on the evaluated cells |
| `evaluated` | TP + FP + FN + TN |
| `precision` | TP / (TP + FP) |
| `recall` | TP / (TP + FN) |
| `f1` | 2 TP / (2 TP + FP + FN) |
| `fpr` | FP / (FP + TN), **not** FP / all cells |
| `iou` | TP / (TP + FP + FN) |

A zero denominator returns JSON `null`, displayed as a dash, not perfect performance.
A complete miss or false-positive-only result has F1 and IoU zero. If both positive masks are empty, F1 and IoU are undefined. No evaluated negatives means undefined FPR. Confusion counts remain available to explain every denominator.

## Synthetic injection tests (existing sensitivity workflow)

`tools/detect.py --sensitivity` now includes counts, FPR and IoU alongside precision, recall and F1. These are **synthetic injection** scores: the injected square is positive and cells outside it are assumed negative. Unreported real changes outside the square can contribute to FP. IoU is overlap with the injected mask, not an independently mapped disaster footprint.

Results are micro-aggregated from counts within each group, patch size and amplitude. Repeated trials and neighbouring cells are not independent samples. `flaggedWithNothingPutIn` is the flag rate in unmodified, **unlabelled** observations, not a verified false-positive rate. The quiet/changing group assignment is retrospective and detector-derived.

The browser supports both old and extended sensitivity artifacts. Old artifacts show a dash for unavailable FPR/IoU; they are not silently assigned zero. This change does not regenerate the tracked sensitivity artifact or historical measurements. The existing `--sensitivity` command overwrites `data/detection/sensitivity.json`; run it only when intentionally refreshing that artifact. A source-only PR is not evidence that its new metrics have already been computed on all historical data.

## Independent-reference evaluation

`tools/evaluate_detection.py` re-runs the **existing** detector in memory, requesting its actual cell decisions and valid domain. It does not infer masks from rendered PNG colours, does not alter detector thresholds, and does not write source data or analysis artifacts. Its JSON report goes to stdout.

```bash
python -B tools/evaluate_detection.py --grid data/measured/SITE_grid.json --reference /path/to/reference.json
```

Dependencies: Python 3 and NumPy, as for `detect.py`. There is no Earthdata login or network request in this evaluator.

### Prepare the reference separately

A qualified reference must come from independently prepared mapping, annotations or another justified source—not from this detector, its images, or merely an event point. Define what counts as changed and genuinely unchanged ground, the spatial coverage, and the reference dates. Align it to the **exact** measurement grid before scoring. Do not treat unmapped areas as unchanged.

A reference JSON object contains:

- `schemaVersion`: integer `1`.
- `evaluationKind`: `"independent_reference"`.
- `independent`: boolean `true`; an explicit author declaration, **not proof** of independence.
- `source`: non-empty citation/version/URL and relevant reference dates.
- `alignment`: non-empty description of projection, extent, rasterisation/resampling, cell occupancy rule and temporal alignment. The tool does not perform or verify geospatial registration.
- `gridSha256`: SHA-256 of the exact input grid file bytes. Even reformatting that file changes the digest. This pins acquisition values and grid metadata; it does not prove the labels were mapped correctly.
- `siteId`: exact grid `id`.
- `eventTime`: explicit UTC epoch milliseconds, or `null` for a non-event site. For events use the `event` value in the matching measured site JSON. This selects the same fixed pre-event baseline policy as the normal detector. The evaluator does not look up or verify the event catalogue itself.
- `passes`: a non-empty list of acquisition references. Each has `time` and `file` exactly matching one pair in the grid's `times` and `files`, and `labels`, a flat list of exactly `n*n` entries. Duplicate references are rejected.

Labels are integers `1` (reference-positive change), `0` (reference-negative unchanged), or `null` (unknown/not mapped). Ordering is the grid writer's row-major order: rows north to south, columns west to east in the product projection. Do not align to the approximate geographic display-overlay bounds. Use the source products and `grid.setup`/`cellM`/`n` when preparing labels; use `null` for ambiguous cells.

The digest can be obtained without changing the grid:

```bash
python -c "import hashlib,pathlib; print(hashlib.sha256(pathlib.Path('data/measured/SITE_grid.json').read_bytes()).hexdigest())"
```

No independent reference masks are bundled or fabricated by this feature. Tests use explicitly synthetic fixtures to verify code, not to establish field-event accuracy.

### Read the report

Each requested acquisition reports its exact identity, detector baseline/grade, confusion counts and metrics. `unknown` counts unlabelled cells; `excludedLabelled` and `excludedReferencePositive` disclose labelled cells excluded by detector validity, water masking or an unavailable comparison. Those cells are **not true negatives** and are not quietly included in recall's denominator.

- `evaluated`: at least one jointly labelled and detector-valid cell.
- `no_evaluable_cells`: the acquisition was judged but no labelled cells overlap its valid domain.
- `not_judged`: the detector could not judge the acquisition (for example, insufficient history or open water).

`overall` is a micro-average from pooled confusion counts, not a mean of per-pass rates. Report exclusions and individual acquisitions alongside pooled results; excluding difficult positives can inflate conditional performance. No independent-sample confidence interval is implied. Preserve the report, input/reference files and source revision for reproducibility; it also records the grid digest and detector-file digest.

The detector's existing retrospective full-history quality checks and non-event water mask remain unchanged. These reports are not evidence of a strictly online evaluation. IoU is cell overlap at the analysis resolution, not sub-cell boundary accuracy. A radar-change reference and a flood-extent reference answer different questions; name the target precisely in the paper.

## Verification commands

```bash
python -B tests/test_detection_evaluation.py
python -B tests/test_detect.py
node --test tests/detection-evaluation.test.mjs
```

These test known confusion counts, undefined/zero outcomes, mask identity, unknown and excluded cells, pooling, mismatched inputs, a real CLI invocation on synthetic fixtures, and legacy/new UI output. They do not validate real-event masks or reproduce the full sensitivity experiment.
