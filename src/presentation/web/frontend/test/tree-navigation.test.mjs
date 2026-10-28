import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const app = await readFile(new URL('../src/app.jsx', import.meta.url), 'utf8');
const selectionHandler = app.match(/onSelect=\{\(node\) => \{([\s\S]*?)\n\s*\}\}/);
assert.ok(selectionHandler, 'App must pass a tree selection handler to Sidebar');
const selectTreeNode = new Function('node', 'navigate', selectionHandler[1]);

test('aggregate schema and group rows do not navigate; changed leaf rows do', () => {
  const navigations = [];
  const navigate = (...args) => navigations.push(args);

  selectTreeNode({ type: 'schema', delta_ids: ['d-schema'], children: [{ type: 'group' }] }, navigate);
  selectTreeNode({ type: 'group', delta_ids: ['d-group'], children: [{ type: 'table' }] }, navigate);
  assert.deepEqual(navigations, []);

  selectTreeNode({ type: 'table', delta_ids: ['d-table'], children: [] }, navigate);
  assert.deepEqual(navigations, [['diff', 'd-table']]);
});
