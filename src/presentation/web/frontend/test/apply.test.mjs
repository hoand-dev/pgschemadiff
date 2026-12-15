import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);
const { outputFiles } = await build({
  entryPoints: ['src/views/apply.jsx'],
  bundle: true,
  write: false,
  format: 'cjs',
  platform: 'node',
  jsx: 'automatic',
  external: ['react', 'react/*'],
});
const applyModule = { exports: {} };
new Function('require', 'module', 'exports', outputFiles[0].text)(
  require,
  applyModule,
  applyModule.exports,
);
let stateOverrides = null;
let stateIndex = 0;
const hookReact = {
  useEffect: () => {},
  useMemo: (factory) => factory(),
  useState: (initial) => {
    const index = stateIndex++;
    return [stateOverrides?.[index] ?? (typeof initial === 'function' ? initial() : initial), () => {}];
  },
};
const modalRequire = (id) => id === 'react' ? hookReact : require(id);
const modalModule = { exports: {} };
new Function('require', 'module', 'exports', outputFiles[0].text)(
  modalRequire,
  modalModule,
  modalModule.exports,
);

test('shows replayed run progress, log and cancellation without bundle state', () => {
  const markup = renderToStaticMarkup(React.createElement(applyModule.exports.ApplyView, {
    routeId: 'run-1',
    migration: null,
    bundle: null,
    selected: null,
    settings: null,
    run: { run_id: 'run-1', finished: false },
    runEvents: [
      { type: 'RunStarted', unit_count: 2, receivedAt: 0 },
      { type: 'UnitStarted', unit_index: 1, receivedAt: 1 },
    ],
    busy: {},
    onLoadBundle: () => {},
    onStartApply: () => {},
    onCancelRun: () => {},
    onStreamRun: () => {},
  }));

  assert.match(markup, /Progress · 0\/2 units/);
  assert.match(markup, /Live log/);
  assert.match(markup, /UnitStarted/);
  assert.match(markup, /cancel run/);
  assert.doesNotMatch(markup, /Save a bundle in Migration before applying/);
});

test('shows lookup status and disables apply actions while a run route loads', () => {
  const markup = renderToStaticMarkup(React.createElement(applyModule.exports.ApplyView, {
    routeId: 'run-2',
    migration: null,
    bundle: { id: 'bundle-1', slug: 'bundle', overall_max_risk: 'SAFE', units: [], has_blocked: false },
    selected: null,
    settings: null,
    run: null,
    runEvents: [],
    busy: { run: true },
    onLoadBundle: () => {},
    onStartApply: () => {},
    onCancelRun: () => {},
    onStreamRun: () => {},
  }));

  assert.match(markup, /Loading run/);
  const startButtons = markup.match(/<button[^>]*>(?:dry run|apply now)<\/button>/g);
  assert.equal(startButtons.length, 2);
  assert.ok(startButtons.every((button) => button.includes('disabled=""')));
});

test('does not show or allow cancellation of prior route run while next lookup starts', () => {
  const markup = renderToStaticMarkup(React.createElement(applyModule.exports.ApplyView, {
    routeId: 'run-b',
    migration: null,
    bundle: { id: 'bundle-1', slug: 'bundle', overall_max_risk: 'SAFE', units: [], has_blocked: false },
    selected: null,
    settings: null,
    run: { run_id: 'run-a', finished: false },
    runEvents: [{ type: 'RunStarted', unit_count: 1 }],
    busy: {},
    onLoadBundle: () => {},
    onStartApply: () => {},
    onCancelRun: () => {},
    onStreamRun: () => {},
  }));

  assert.doesNotMatch(markup, /Loading run/);
  assert.doesNotMatch(markup, /run run-a|cancel run|RunStarted/);
  const startButtons = markup.match(/<button[^>]*>(?:dry run|apply now)<\/button>/g);
  assert.ok(startButtons.every((button) => button.includes('disabled=""')));
});

test('route change removes an open confirmation for the previous run', () => {
  stateIndex = 0;
  stateOverrides = [5000, 0, true];
  try {
    const markup = renderToStaticMarkup(React.createElement(modalModule.exports.ApplyView, {
      routeId: 'run-b',
      migration: null,
      bundle: { id: 'bundle-1', slug: 'bundle', overall_max_risk: 'SAFE', units: [], has_blocked: false },
      selected: null,
      settings: null,
      run: { run_id: 'run-a', finished: false },
      runEvents: [],
      busy: {},
      onLoadBundle: () => {},
      onStartApply: () => {},
      onCancelRun: () => {},
      onStreamRun: () => {},
    }));

    assert.doesNotMatch(markup, /Confirm apply/);
  } finally {
    stateOverrides = null;
    stateIndex = 0;
  }
});

test('returning to base apply closes confirmation opened on a run route', () => {
  stateIndex = 0;
  stateOverrides = [5000, 0, true, 'run-a'];
  try {
    const markup = renderToStaticMarkup(React.createElement(modalModule.exports.ApplyView, {
      routeId: null,
      migration: null,
      bundle: { id: 'bundle-1', slug: 'bundle', overall_max_risk: 'SAFE', units: [], has_blocked: false },
      selected: null,
      settings: null,
      run: { run_id: 'run-a', finished: true },
      runEvents: [],
      busy: {},
      onLoadBundle: () => {},
      onStartApply: () => {},
      onCancelRun: () => {},
      onStreamRun: () => {},
    }));

    assert.doesNotMatch(markup, /Confirm apply/);
  } finally {
    stateOverrides = null;
    stateIndex = 0;
  }
});

test('shows live-update reconnect status for an active run', () => {
  const markup = renderToStaticMarkup(React.createElement(applyModule.exports.ApplyView, {
    routeId: 'run-1',
    migration: null,
    bundle: null,
    selected: null,
    settings: null,
    run: { run_id: 'run-1', finished: false },
    runEvents: [],
    runConnection: 'reconnecting',
    busy: {},
    onLoadBundle: () => {},
    onStartApply: () => {},
    onCancelRun: () => {},
    onStreamRun: () => {},
  }));

  assert.match(markup, /role="status"/);
  assert.match(markup, /Live updates interrupted; reconnecting/);
});

test('blank timeout fields fall back to defaults instead of disabling the timeout', () => {
  const { timeoutMs } = applyModule.exports;
  assert.equal(timeoutMs('', 5000), 5000);
  assert.equal(timeoutMs('  ', 5000), 5000);
  assert.equal(timeoutMs('0', 5000), 0);
  assert.equal(timeoutMs('1200', 5000), 1200);
  assert.equal(timeoutMs(3000, 5000), 3000);
});
