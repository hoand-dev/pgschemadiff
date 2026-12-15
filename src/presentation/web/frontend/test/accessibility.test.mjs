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
let profileState = [];
let profileStateIndex = 0;
const profileModalModule = await load('src/views/profile-modal.jsx', {
  ...modalReact,
  useState: (initial) => {
    const index = profileStateIndex++;
    if (!(index in profileState)) profileState[index] = typeof initial === 'function' ? initial() : initial;
    return [profileState[index], (value) => { profileState[index] = typeof value === 'function' ? value(profileState[index]) : value; }];
  },
});
const overviewModule = await load('src/views/overview.jsx');
const diffModule = await load('src/views/diff.jsx');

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

test('empty-state connection links expose the shared accessible link style', () => {
  const overview = renderToStaticMarkup(React.createElement(overviewModule.OverviewView, {
    comparison: null,
    onNavigate: () => {},
  }));
  const diff = renderToStaticMarkup(React.createElement(diffModule.DiffView, {
    comparison: null,
    onNavigate: () => {},
  }));

  assert.match(overview, /<a(?=[^>]*href="\/connection")(?=[^>]*class="note-link")[^>]*>Go to connection<\/a>/);
  assert.match(diff, /<a(?=[^>]*href="\/connection")(?=[^>]*class="note-link")[^>]*>Go to connection<\/a>/);
});

test('saved profile switches use chip styling and disable the active profile', () => {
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

  const switchButtons = [...markup.matchAll(/<button type="button" class="chip profile-switch"([^>]*)>switch<\/button>/g)];
  assert.equal(switchButtons.length, 2);
  assert.equal(switchButtons[0][1], ' disabled=""');
  assert.equal(switchButtons[1][1], '');
});

test('saved profiles expose CRUD actions without changing active chip behavior', () => {
  const selected = {
    name: 'development',
    source: { display: 'postgres://reader@localhost/dev', host: 'localhost', database: 'dev', user: 'reader' },
    target: { display: 'postgres://writer@localhost/prod', host: 'localhost', database: 'prod', user: 'writer' },
    schemas: ['public'], mode: 'schema-only', ignore_patterns: [],
  };
  const markup = renderToStaticMarkup(React.createElement(connectionModule.ConnectionView, {
    selected, profiles: [selected], onSelectProfile: () => {},
  }));

  assert.match(markup, /aria-label="Add profile"/);
  assert.match(markup, /aria-label="Edit development"/);
  assert.match(markup, /aria-label="Delete development"/);
  assert.match(markup, /class="chip profile-switch" disabled=""/);
  assert.match(markup, /switch<\/button>.*Edit<\/button>.*Delete<\/button>/);
});

test('profile form exposes labeled connection fields, empty secrets, and inline errors', () => {
  profileState = [];
  profileStateIndex = 0;
  const element = profileModalModule.ProfileModal({
    profile: {
      name: 'development', mode: 'data-only', schemas: ['public'], ignore_patterns: [],
      source: { host: 'localhost', port: 5432, database: 'dev', user: 'reader' },
      target: { host: 'localhost', port: 5433, database: 'prod', user: 'writer' },
    },
    fieldErrors: { 'source.port': 'Invalid port' }, onSave: async () => ({ ok: true }), onClose: () => {},
  });
  const markup = renderToStaticMarkup(element);

  assert.match(markup, /role="dialog"/);
  assert.match(markup, /for="profile-source-host"/);
  assert.match(markup, /for="profile-target-host"/);
  assert.match(markup, /type="password"[^>]*value=""/);
  assert.match(markup, /Clear source password/);
  assert.match(markup, /Clear target password/);
  assert.match(markup, /Invalid port/);
  assert.match(markup, /Select schema-only to save/);
});

test('editing a profile with no included schemas preserves the empty selection', () => {
  profileState = [];
  profileStateIndex = 0;
  const element = profileModalModule.ProfileModal({
    profile: {
      name: 'all-schemas', mode: 'schema-only', schemas: [], ignore_patterns: [],
      source: { host: 'localhost', port: 5432, database: 'source', user: 'reader' },
      target: { host: 'localhost', port: 5433, database: 'target', user: 'writer' },
    },
    onSave: async () => ({ ok: true }), onClose: () => {},
  });
  const markup = renderToStaticMarkup(element);

  assert.match(markup, /<textarea id="profile-schemas"><\/textarea>/);
});

test('failed profile save keeps dialog open and submits trimmed line values', async () => {
  profileState = [];
  profileStateIndex = 0;
  let submitted;
  let closed = false;
  const props = {
    profile: null, onSave: async (payload) => { submitted = payload; return { ok: false, error: 'Save failed' }; },
    onClose: () => { closed = true; },
  };
  const findInput = (element, id) => {
    if (!element || typeof element !== 'object') return null;
    if (Array.isArray(element)) {
      for (const child of element) {
        const found = findInput(child, id);
        if (found) return found;
      }
      return null;
    }
    if (element.props?.id === id) return element;
    const children = element.props?.children;
    for (const child of Array.isArray(children) ? children : [children]) {
      const found = findInput(child, id);
      if (found) return found;
    }
    return null;
  };
  profileStateIndex = 0;
  let element = profileModalModule.ProfileModal(props);
  findInput(element, 'profile-name').props.onChange({ target: { value: '  staging  ' } });
  findInput(element, 'profile-schemas').props.onChange({ target: { value: ' public \n\n billing  ' } });
  findInput(element, 'profile-source-password').props.onChange({ target: { value: 'secret' } });
  profileStateIndex = 0;
  element = profileModalModule.ProfileModal(props);
  const form = element.props.children;
  await form.props.onSubmit({ preventDefault() {} });
  profileStateIndex = 0;
  element = profileModalModule.ProfileModal(props);

  assert.equal(closed, false);
  assert.equal(submitted.name, 'staging');
  assert.equal(submitted.mode, 'schema-only');
  assert.deepEqual(submitted.schemas, ['public', 'billing']);
  assert.deepEqual(submitted.ignore_patterns, []);
  assert.equal(submitted.source.port, 5432);
  assert.equal(submitted.source.password, 'secret');
  assert.equal(findInput(element, 'profile-name').props.value, '  staging  ');
  assert.equal(findInput(element, 'profile-schemas').props.value, ' public \n\n billing  ');
});
