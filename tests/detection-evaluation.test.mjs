import test from 'node:test';
import assert from 'node:assert/strict';
import { detectHtml } from '../js/measured.js';

const fixture = () => ({
  id: 'test-site',
  byDate: [{ date: '2026-01-01', time: 1, stood: 0.01, recent: 0.02, long: 0.03, grade: 'both' }],
  most: { time: 1 },
  method: 'Test method',
  limits: 'Test limits',
  generated: '2026-01-02',
});

const sensitivity = (metrics = {}) => ({
  sites: [{ id: 'test-site', group: 'quiet' }],
  trialsEach: 1,
  names: { long: 'History check', old: 'First rule' },
  limits: 'Synthetic test limits',
  groups: {
    quiet: {
      what: 'Quiet sites', places: ['test-site'], passes: 1,
      flaggedWithNothingPutIn: { new: 0.01, long: 0.02, old: 0.03 },
      rows: [{
        cells: 8, db: -3,
        new: { recall: 0.8, precision: 0.7, f1: 0.75, ...metrics },
        long: { f1: 0.6 }, old: { f1: 0.5 },
        recent: { recall: 0.4, precision: 0.3 },
        pair: { recall: 0.2, precision: 0.1 },
      }],
    },
  },
});

const metricCells = (html) => {
  const row = html.match(/<tr><th scope="row">−3 dB<\/th>(.*?)<\/tr>/s);
  assert.ok(row, 'synthetic evaluation row is rendered');
  return [...row[1].matchAll(/<td>(.*?)<\/td>/g)].map((m) => m[1]);
};

test('synthetic evaluation renders FPR and IoU alongside existing metrics and baselines', () => {
  const html = detectHtml(fixture(), sensitivity({ fpr: 0.12, iou: 0.65 }));
  assert.match(html, /<th scope="col"[^>]*>FPR<\/th>/);
  assert.match(html, /<th scope="col"[^>]*>IoU<\/th>/);
  assert.deepEqual(metricCells(html), ['0.80', '0.70', '0.75', '0.12', '0.65', '0.60', '0.50']);
});

test('legacy sensitivity artifacts show dashes for missing FPR and IoU', () => {
  assert.deepEqual(metricCells(detectHtml(fixture(), sensitivity())),
    ['0.80', '0.70', '0.75', '–', '–', '0.60', '0.50']);
});

test('valid zero scores remain zero while undefined denominators render as dashes', () => {
  for (const value of [0, null]) {
    const metrics = Object.fromEntries(['recall', 'precision', 'f1', 'fpr', 'iou'].map((key) => [key, value]));
    assert.deepEqual(metricCells(detectHtml(fixture(), sensitivity(metrics))),
      [...Array(5).fill(value === 0 ? '0.00' : '–'), '0.60', '0.50']);
  }
});

test('evaluation describes synthetic overlap and does not imply verified background negatives', () => {
  const sens = sensitivity({ fpr: 0.12, iou: 0.65 });
  sens.groups.all = { flaggedWithNothingPutIn: { new: 0.01 } };
  const html = detectHtml(fixture(), sens);
  assert.match(html, /synthetic injected-mask overlap/i);
  assert.match(html, /not independently validated disaster accuracy/i);
  assert.match(html, /FPR:.*outside the injected patch.*assumed-negative background/);
  assert.match(html, /IoU:.*intersection.*union/);
  assert.match(html, /unlabeled background flag rate, not a verified false positive rate/);
  assert.match(html, /dash.*missing.*undefined/i);
  assert.doesNotMatch(html, /when nothing has happened|nothing stood out\./);
});

test('artifact text remains escaped in synthetic evaluation and baseline titles', () => {
  const sens = sensitivity();
  const raw = `<script>"A" & 'B'</script>`;
  const escaped = '&lt;script&gt;&quot;A&quot; &amp; &#39;B&#39;&lt;/script&gt;';
  sens.groups.quiet.what = raw;
  sens.names.long = raw;
  sens.names.old = raw;
  sens.limits = raw;
  const f = fixture();
  f.method = raw;
  f.limits = raw;
  const html = detectHtml(f, sens);
  assert.ok(html.includes(`<caption>${escaped}:`));
  assert.ok(html.includes(`title="${escaped}"`));
  assert.equal(html.split(escaped).length - 1, 6);
  assert.ok(!html.includes(raw));
});

test('no sensitivity artifact leaves the measured pass table available', () => {
  const html = detectHtml(fixture(), null);
  assert.match(html, /Pass by pass:/);
  assert.doesNotMatch(html, /<details|>FPR<|>IoU</);
});
