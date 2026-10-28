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
