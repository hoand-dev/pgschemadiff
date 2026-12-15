import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);
const { outputFiles } = await build({
  entryPoints: ['src/app.jsx'],
  bundle: true,
  write: false,
  format: 'cjs',
  platform: 'node',
  jsx: 'automatic',
  external: ['react', 'react/*'],
});
const react = {
  useCallback: (callback) => callback,
  useEffect: () => {},
  useMemo: (factory) => factory(),
  useReducer: (_reducer, initialState) => [reducerStateOverride || initialState, () => {}],
  useRef: (current) => ({ current }),
  useState: (initialState) => [typeof initialState === 'function' ? initialState() : initialState, () => {}],
};
let reducerStateOverride = null;
const appModule = { exports: {} };
new Function('require', 'module', 'exports', outputFiles[0].text)(
  (id) => id === 'react' ? react : require(id),
  appModule,
  appModule.exports,
);

function findApplyView(element) {
  if (!element || typeof element !== 'object') return null;
  if (element.type?.name === 'ApplyView') return element;
  const children = element.props?.children;
  for (const child of Array.isArray(children) ? children : [children]) {
    const match = findApplyView(child);
    if (match) return match;
  }
  return null;
}

function findConnectionView(element) {
  if (!element || typeof element !== 'object') return null;
  if (element.type?.name === 'ConnectionView') return element;
  const children = element.props?.children;
  for (const child of Array.isArray(children) ? children : [children]) {
    const match = findConnectionView(child);
    if (match) return match;
  }
  return null;
}

function findMigrationView(element) {
  if (!element || typeof element !== 'object') return null;
  if (element.type?.name === 'MigrationView') return element;
  const children = element.props?.children;
  for (const child of Array.isArray(children) ? children : [children]) {
    const match = findMigrationView(child);
    if (match) return match;
  }
  return null;
}

function findClass(element, className) {
  if (!element || typeof element !== 'object') return null;
  if (element.props?.className?.split(/\s+/).includes(className)) return element;
  const children = element.props?.children;
  for (const child of Array.isArray(children) ? children : [children]) {
    const match = findClass(child, className);
    if (match) return match;
  }
  return null;
}

function collectText(element) {
  if (element == null || typeof element === 'boolean') return '';
  if (typeof element === 'string' || typeof element === 'number') return String(element);
  if (Array.isArray(element)) return element.map(collectText).join(' ');
  return collectText(element?.props?.children);
}

test('dry-run start navigates to its replayable run route', async (t) => {
  const originals = {
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    PopStateEvent: globalThis.PopStateEvent,
    fetch: globalThis.fetch,
    EventSource: globalThis.EventSource,
  };
  const window = {
    location: { pathname: '/apply', search: '' },
    history: {
      pushState(_state, _title, url) {
        const next = new URL(url, 'http://localhost');
        window.location.pathname = next.pathname;
        window.location.search = next.search;
      },
    },
    dispatchEvent: () => {},
  };
  globalThis.window = window;
  globalThis.localStorage = { getItem: () => null };
  globalThis.PopStateEvent = class {};
  globalThis.fetch = async () => new Response(JSON.stringify({ run_id: 'dry-run-1' }), { status: 200 });
  globalThis.EventSource = class { close() {} };
  t.after(() => {
    for (const [key, value] of Object.entries(originals)) globalThis[key] = value;
  });

  const applyView = findApplyView(appModule.exports.App());
  await applyView.props.onStartApply({ dry_run: true });

  assert.equal(window.location.pathname, '/apply/dry-run-1');
});

test('unknown run error remains visible on an apply route', (t) => {
  const originals = {
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    PopStateEvent: globalThis.PopStateEvent,
  };
  globalThis.window = { location: { pathname: '/apply/missing-run', search: '' } };
  globalThis.localStorage = { getItem: () => null };
  globalThis.PopStateEvent = class {};
  reducerStateOverride = { error: 'Run not found.', busy: {}, run: null };
  t.after(() => {
    globalThis.window = originals.window;
    globalThis.localStorage = originals.localStorage;
    globalThis.PopStateEvent = originals.PopStateEvent;
    reducerStateOverride = null;
  });

  const markupText = collectText(appModule.exports.App());

  assert.match(markupText, /Run not found\./);
});

test('stale generic Not found error is not presented as a missing apply run', (t) => {
  const originals = {
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    PopStateEvent: globalThis.PopStateEvent,
  };
  globalThis.window = { location: { pathname: '/apply/run-a', search: '' } };
  globalThis.localStorage = { getItem: () => null };
  globalThis.PopStateEvent = class {};
  reducerStateOverride = { error: 'Not found.', busy: {}, run: null };
  t.after(() => {
    globalThis.window = originals.window;
    globalThis.localStorage = originals.localStorage;
    globalThis.PopStateEvent = originals.PopStateEvent;
    reducerStateOverride = null;
  });

  const markupText = collectText(appModule.exports.App());

  assert.doesNotMatch(markupText, /Not found\./);
});

test('migration risk and output-directory controls expose their styled native controls', (t) => {
  const originals = {
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    PopStateEvent: globalThis.PopStateEvent,
  };
  globalThis.window = { location: { pathname: '/migration', search: '' } };
  globalThis.localStorage = { getItem: () => null };
  globalThis.PopStateEvent = class {};
  t.after(() => {
    globalThis.window = originals.window;
    globalThis.localStorage = originals.localStorage;
    globalThis.PopStateEvent = originals.PopStateEvent;
  });

  const migrationElement = findMigrationView(appModule.exports.App());
  assert.ok(migrationElement);
  const migrationView = migrationElement.type(migrationElement.props);
  const riskLabel = findClass(migrationView, 'migration-risk');
  const riskSelect = findClass(migrationView, 'migration-risk-select');
  const outputDirectory = findClass(migrationView, 'migration-output-dir');

  assert.ok(riskLabel, 'max risk label should expose its style hook');
  assert.ok(riskSelect, 'risk select should expose its style hook');
  assert.ok(outputDirectory, 'output-directory input should expose its style hook');
  assert.equal(riskLabel.type, 'label');
  assert.equal(riskSelect.type, 'select');
  assert.equal(outputDirectory.type, 'input');
  assert.equal(outputDirectory.props['aria-label'], 'output directory');
});

test('connection view receives profile mutation actions and apply guard', (t) => {
  const originals = {
    window: globalThis.window,
    localStorage: globalThis.localStorage,
    PopStateEvent: globalThis.PopStateEvent,
  };
  globalThis.window = { location: { pathname: '/connection', search: '' } };
  globalThis.localStorage = { getItem: () => null };
  globalThis.PopStateEvent = class {};
  reducerStateOverride = { busy: {}, run: { finished: false } };
  t.after(() => {
    globalThis.window = originals.window;
    globalThis.localStorage = originals.localStorage;
    globalThis.PopStateEvent = originals.PopStateEvent;
    reducerStateOverride = null;
  });

  const view = findConnectionView(appModule.exports.App());
  assert.equal(typeof view.props.onCreateProfile, 'function');
  assert.equal(typeof view.props.onUpdateProfile, 'function');
  assert.equal(typeof view.props.onDeleteProfile, 'function');
  assert.equal(view.props.applyBusy, true);
});
