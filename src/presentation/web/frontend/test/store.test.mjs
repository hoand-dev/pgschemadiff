import assert from 'node:assert/strict';
import test from 'node:test';

test('profileChanged clears data scoped to the prior profile', async () => {
  const { initialState, reducer } = await import('../src/store.js');
  const previous = {
    ...initialState,
    comparison: { changes: [] },
    diff: { delta_id: 'delta-1' },
    migration: { plan_id: 'plan-1' },
    bundle: { id: 'bundle-1' },
    run: { run_id: 'run-1' },
    runEvents: [{ type: 'RunStarted' }],
    history: { runs: [] },
  };

  const next = reducer(previous, { type: 'profileChanged' });

  for (const key of ['comparison', 'diff', 'migration', 'bundle', 'run', 'history']) {
    assert.equal(next[key], null, `${key} cleared`);
  }
  assert.deepEqual(next.runEvents, []);
  assert.equal(next.profiles, previous.profiles);
});

test('loadProfiles stores real profiles and clears its busy flag', async (t) => {
  const payload = {
    config_path: '/profiles.yaml',
    selected: 'local',
    profiles: [{ name: 'local', source: { database: 'source' }, target: { database: 'target' } }],
  };
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async (url, init) => {
    assert.equal(url, '/api/profiles');
    assert.equal(init.method, 'GET');
    return new Response(JSON.stringify(payload), { status: 200 });
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).loadProfiles();

  assert.deepEqual(state.profiles, payload.profiles);
  assert.deepEqual(state.selected, payload.profiles[0]);
  assert.equal(state.configPath, payload.config_path);
  assert.equal(state.busy.profiles, false);
  assert.equal(state.error, '');
});

test('loadSettings records API error and clears its busy flag', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async () => new Response(JSON.stringify({ error: 'settings unavailable' }), { status: 503 });

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).loadSettings();

  assert.equal(state.error, 'settings unavailable');
  assert.equal(state.busy.settings, false);
});

test('startApply and route replay share one event stream per run', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = async () => new Response(JSON.stringify({ run_id: 'run-1' }), { status: 200 });
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };
  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);

  await app.startApply({ dry_run: true });
  app.streamRun('run-1');

  assert.equal(streams.length, 1);
  assert.equal(streams[0].url, '/api/apply/run-1/events');
  streams[0].onmessage({ data: JSON.stringify({ type: 'done', status: 'dry-run-passed' }) });
  assert.equal(state.run.finished, true);
  assert.equal(state.runEvents[0].type, 'done');
  assert.equal(typeof state.runEvents[0].receivedAt, 'number');
});
