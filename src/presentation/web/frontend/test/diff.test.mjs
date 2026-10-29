import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);
const { outputFiles } = await build({
  entryPoints: ['src/views/diff.jsx'],
  bundle: true,
  write: false,
  format: 'cjs',
  platform: 'node',
  jsx: 'automatic',
  external: ['react', 'react/*'],
});
const diffModule = { exports: {} };
new Function('require', 'module', 'exports', outputFiles[0].text)(
  require,
  diffModule,
  diffModule.exports,
);

test('renders null side-by-side values as absent', () => {
  const markup = renderToStaticMarkup(React.createElement(diffModule.exports.DiffView, {
    id: 'd1',
    mode: 'side',
    comparison: {
      source_name: 'source',
      target_name: 'target',
      changes: [{ delta_id: 'd1', reason: '' }],
    },
    diff: {
      delta_id: 'd1',
      qualified_name: 'public.example',
      kind: 'table',
      side: {
        source: { rows: [[0, 'comment', null]] },
        target: { rows: [[0, 'comment', 'present']] },
      },
      neighbours: {},
      all_ids: ['d1'],
      inline: [],
      tree: [],
      risk: 'safe',
      forward_sql: null,
      reason: '',
    },
  }));

  assert.match(markup, /comment: absent/);
  assert.match(markup, /comment: present/);
});
