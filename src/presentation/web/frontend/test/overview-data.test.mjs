import assert from 'node:assert/strict';
import test from 'node:test';

import * as overviewData from '../src/views/overview-data.js';
import { filterChanges, filterValues } from '../src/views/overview-data.js';

const changes = [
  { delta_id: 'd1', op: 'create', risk: 'safe' },
  { delta_id: 'd2', op: 'alter', risk: 'warning' },
  { delta_id: 'd3', op: 'alter', risk: 'dangerous' },
];

test('filterValues exposes only present values once, preserving API order', () => {
  assert.deepEqual(filterValues(changes, 'op'), ['create', 'alter']);
  assert.deepEqual(filterValues(changes, 'risk'), ['safe', 'warning', 'dangerous']);
});

test('filterChanges applies operation and risk filters together', () => {
  assert.deepEqual(filterChanges(changes, 'alter', 'dangerous'), [changes[2]]);
  assert.deepEqual(filterChanges(changes, 'all', 'all'), changes);
});

test('risk filters include supported categories absent from current changes', () => {
  assert.deepEqual(overviewData.riskFilterValues?.() ?? [], [
    'safe', 'warning', 'dangerous', 'destructive', 'blocked',
  ]);
});
