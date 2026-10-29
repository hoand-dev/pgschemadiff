import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);
const { outputFiles } = await build({
  entryPoints: ['src/views/connection.jsx'],
  bundle: true,
  write: false,
  format: 'cjs',
  platform: 'node',
  jsx: 'automatic',
  external: ['react', 'react/*'],
});

const states = [];
let stateIndex = 0;
const react = {
  useState(initial) {
    const index = stateIndex++;
    if (!(index in states)) states[index] = typeof initial === 'function' ? initial() : initial;
    return [states[index], (value) => {
      states[index] = typeof value === 'function' ? value(states[index]) : value;
    }];
  },
};
const connectionModule = { exports: {} };
new Function('require', 'module', 'exports', outputFiles[0].text)(
  (id) => id === 'react' ? react : require(id),
  connectionModule,
  connectionModule.exports,
);

function find(element, predicate) {
  if (Array.isArray(element)) {
    for (const child of element) {
      const match = find(child, predicate);
      if (match) return match;
    }
    return null;
  }
  if (!element || typeof element !== 'object') return null;
  if (predicate(element)) return element;
  const props = element.props || {};
  return find(props.children, predicate) || find(props.footer, predicate);
}

function render(props) {
  stateIndex = 0;
  return connectionModule.exports.ConnectionView(props);
}

test('delete-profile failure stays visible in confirmation dialog', async () => {
  const profile = {
    name: 'development',
    source: { display: 'postgres://reader@localhost/dev', host: 'localhost', database: 'dev', user: 'reader' },
    target: { display: 'postgres://writer@localhost/prod', host: 'localhost', database: 'prod', user: 'writer' },
    schemas: ['public'], mode: 'schema-only', ignore_patterns: [],
  };
  const props = {
    selected: profile,
    profiles: [profile],
    onSelectProfile: () => {},
    onDeleteProfile: async () => ({ ok: false, error: 'Could not delete profile.' }),
  };

  let tree = render(props);
  find(tree, (element) => element.props?.['aria-label'] === 'Delete development').props.onClick();
  tree = render(props);
  const confirmation = find(tree, (element) => element.type?.name === 'Modal');
  assert.ok(confirmation, 'delete confirmation remains open');
  await find(confirmation.props.footer, (element) => element.type === 'button' && element.props.className === 'btn danger')
    .props.onClick();

  tree = render(props);
  const updatedConfirmation = find(tree, (element) => element.type?.name === 'Modal');
  const error = find(updatedConfirmation, (element) => element.props?.role === 'alert');
  assert.ok(error, 'failed delete exposes an alert');
  assert.match(error.props.children, /Could not delete profile\./);
});
