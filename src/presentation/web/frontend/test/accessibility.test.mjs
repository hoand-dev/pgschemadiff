import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { test } from 'node:test';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';

const require = createRequire(import.meta.url);

async function load(entryPoint, react = React) {
  const { outputFiles } = await build({
    entryPoints: [entryPoint],
    bundle: true,
    write: false,
    format: 'cjs',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react/*'],
  });
  const module = { exports: {} };
  new Function('require', 'module', 'exports', outputFiles[0].text)(
    (id) => id === 'react' ? react : require(id),
    module,
    module.exports,
  );
  return module.exports;
}

let modalEffect;
let modalRef;
const modalReact = {
  useEffect: (effect) => { modalEffect = effect; },
  useId: () => 'modal-title',
  useRef: (initial) => {
    modalRef = { current: initial ?? null };
    return modalRef;
  },
};
const modalModule = await load('src/modals.jsx', modalReact);
const chromeModule = await load('src/chrome.jsx');
const historyModule = await load('src/views/history.jsx');
const connectionModule = await load('src/views/connection.jsx');

test('modal exposes dialog semantics, traps focus, restores focus and closes on Escape', () => {
  const originalDocument = globalThis.document;
  let focused;
  const previousFocus = { focus() { focused = this; } };
  globalThis.document = { activeElement: previousFocus };
  let closed = 0;

  try {
    const element = modalModule.Modal({
      title: 'Confirm apply',
      onClose: () => { closed += 1; },
      children: 'Apply migration?',
    });
    const dialog = element.props.children;
    assert.equal(dialog.props.role, 'dialog');
    assert.equal(dialog.props['aria-modal'], 'true');
    assert.equal(dialog.props['aria-labelledby'], 'modal-title');
    assert.match(renderToStaticMarkup(element), /id="modal-title"/);

    const first = { focus() { focused = this; globalThis.document.activeElement = this; } };
    const last = { focus() { focused = this; globalThis.document.activeElement = this; } };
    modalRef.current = {
      querySelectorAll: () => [first, last],
      focus() { focused = this; globalThis.document.activeElement = this; },
    };
    const restoreFocus = modalEffect();
    assert.equal(focused, first);

    let prevented = false;
    dialog.props.onKeyDown({
      key: 'Tab', shiftKey: true, target: first,
      preventDefault() { prevented = true; },
    });
    assert.equal(prevented, true);
    assert.equal(focused, last);

    dialog.props.onKeyDown({
      key: 'Escape', target: last,
      preventDefault() {}, stopPropagation() {},
    });
    assert.equal(closed, 1);

    restoreFocus();
    assert.equal(focused, previousFocus);
  } finally {
    globalThis.document = originalDocument;
  }
});

test('schema tree items use keyboard-operable buttons with selection and expansion state', () => {
  const markup = renderToStaticMarkup(React.createElement(chromeModule.TreeNode, {
    node: {
      name: 'public', type: 'schema', expanded: true,
      children: [{ name: 'tables', type: 'group', children: [] }],
    },
    depth: 1,
    expanded: {},
    setExpanded: () => {},
    selected: 'public',
    onSelect: () => {},
    path: ['public'],
  }));

  assert.match(markup, /<button[^>]*type="button"/);
  assert.match(markup, /aria-expanded="true"/);
  assert.match(markup, /aria-current="true"/);
});

test('history runs are selectable with keyboard-operable buttons', () => {
  const runs = [
    {
      bundle_id: 'bundle-1', started_at: '2026-01-01T00:00:00Z',
      finished_at: '2026-01-01T00:00:01Z', status: 'applied', units: [],
    },
    {
      bundle_id: 'bundle-2', started_at: '2026-01-02T00:00:00Z',
      finished_at: '2026-01-02T00:00:01Z', status: 'failed', units: [],
    },
  ];
  const markup = renderToStaticMarkup(React.createElement(historyModule.HistoryView, {
    history: { runs },
    onLoad: () => {},
  }));

  assert.match(markup, /<button[^>]*aria-pressed="true"[^>]*>bundle-1<\/button>/);
  assert.match(markup, /<button[^>]*aria-pressed="false"[^>]*>bundle-2<\/button>/);
});

test('saved profile switch actions stay visible and disable the active profile', () => {
  const selected = {
    name: 'development',
    source: { display: 'postgres://reader@localhost/dev', host: 'localhost', database: 'dev', user: 'reader' },
    target: { display: 'postgres://writer@localhost/prod', host: 'localhost', database: 'prod', user: 'writer' },
    schemas: ['public'],
    mode: 'schema-only',
    ignore_patterns: [],
  };
  const markup = renderToStaticMarkup(React.createElement(connectionModule.ConnectionView, {
    selected,
    profiles: [selected, { ...selected, name: 'production' }],
    onTest: async () => null,
    onCompare: () => {},
    onSelectProfile: () => {},
  }));

  const switchButtons = [...markup.matchAll(/<button type="button" class="btn profile-switch"([^>]*)>switch<\/button>/g)];
  assert.equal(switchButtons.length, 2);
  assert.equal(switchButtons[0][1], ' disabled=""');
  assert.equal(switchButtons[1][1], '');
});
