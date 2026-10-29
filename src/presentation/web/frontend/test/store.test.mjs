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
    runConnection: 'reconnecting',
    history: { runs: [] },
  };

  const next = reducer(previous, { type: 'profileChanged' });

  for (const key of ['comparison', 'diff', 'migration', 'bundle', 'run', 'runConnection', 'history']) {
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

test('compare clears migration and bundle state invalidated by the server', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async () => new Response(JSON.stringify({ changes: [] }), { status: 200 });

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = {
    ...initialState,
    diff: { delta_id: 'delta-1' },
    migration: { written_path: '/old/bundle' },
    bundle: { id: 'old-bundle' },
  };
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).compare();

  assert.equal(state.diff, null);
  assert.equal(state.migration, null);
  assert.equal(state.bundle, null);
});

test('generate clears diff details containing SQL from an older migration', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const migration = { plan_id: 'plan-2', written_path: null };
  globalThis.fetch = async () => new Response(JSON.stringify(migration), { status: 200 });

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = {
    ...initialState,
    comparison: { changes: [] },
    diff: { delta_id: 'delta-1', forward_sql: ['old SQL'] },
    bundle: { id: 'old-bundle' },
  };
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).generate('warning');

  assert.equal(state.diff, null);
  assert.deepEqual(state.migration, migration);
  assert.equal(state.bundle, null);
});

test('writing a bundle clears previously validated bundle state', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  const migration = { plan_id: 'plan-1', written_path: '/new/bundle' };
  globalThis.fetch = async () => new Response(JSON.stringify(migration), { status: 200 });

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = {
    ...initialState,
    migration: { plan_id: 'plan-1' },
    bundle: { id: 'old-bundle' },
  };
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).writeBundle('/new');

  assert.deepEqual(state.migration, migration);
  assert.equal(state.bundle, null);
});

test('startApply and route replay share one event stream per run', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const streams = [];
  const requests = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = async (url, init) => {
    requests.push({ url, method: init.method });
    return new Response(JSON.stringify({ run_id: 'run-1' }), { status: 200 });
  };
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };
  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);

  await app.startApply({ dry_run: true });
  await app.streamRun('run-1');

  assert.equal(streams.length, 1);
  assert.deepEqual(requests, [{ url: '/api/apply', method: 'POST' }]);
  assert.equal(streams[0].url, '/api/apply/run-1/events');
  streams[0].onmessage({ data: JSON.stringify({ type: 'done', status: 'dry-run-passed' }) });
  assert.equal(state.run.finished, true);
  assert.equal(state.runEvents[0].type, 'done');
  assert.equal(typeof state.runEvents[0].receivedAt, 'number');
});

test('streamRun reports reconnecting and lets EventSource retry natively', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = async () => new Response(JSON.stringify({
    run_id: 'run-1', finished: false, dry_run: false,
  }), { status: 200 });
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).streamRun('run-1');
  assert.equal(state.runConnection, 'connecting');
  streams[0].onopen();
  assert.equal(state.runConnection, 'connected');
  streams[0].onerror();
  assert.equal(state.runConnection, 'reconnecting');
  assert.equal(streams[0].closed, undefined);
  streams[0].onopen();
  assert.equal(state.runConnection, 'connected');
});

test('late EventSource events cannot overwrite the current run or close its stream', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = async (url) => {
    const runId = url.endsWith('/run-a') ? 'run-a' : 'run-b';
    return new Response(JSON.stringify({ run_id: runId, finished: false }), { status: 200 });
  };
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);

  await app.streamRun('run-a');
  await app.streamRun('run-b');
  assert.equal(state.run.run_id, 'run-b');
  assert.equal(state.runConnection, 'connecting');

  streams[0].onerror();

  assert.equal(state.runConnection, 'connecting');

  streams[0].onmessage({ data: JSON.stringify({ type: 'done', status: 'applied' }) });

  assert.equal(state.run.run_id, 'run-b');
  assert.equal(state.runConnection, 'connecting');
  assert.deepEqual(state.runEvents, []);
  assert.equal(streams[1].closed, undefined);
});

test('streamRun validates replay IDs and reports unknown runs without opening a stream', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = async (url) => url === '/api/apply/run-2'
    ? new Response(JSON.stringify({ run_id: 'run-2', finished: false, dry_run: false }), { status: 200 })
    : new Response(JSON.stringify({ error: 'Not found.' }), { status: 404 });
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);

  await app.streamRun('run-2');
  assert.equal(state.run.run_id, 'run-2');
  assert.equal(streams.length, 1);

  await app.streamRun('missing');

  assert.equal(streams[0].closed, true);
  assert.equal(streams.length, 1);
  assert.equal(state.run, null);
  assert.equal(state.runEvents.length, 0);
  assert.equal(state.error, 'Run not found.');
});

test('cancelRun keeps missing-run errors visible outside Diff', async (t) => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async () => new Response(JSON.stringify({ error: 'Not found.' }), { status: 404 });

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };

  await actions(dispatch).cancelRun('missing-run');

  assert.equal(state.error, 'Run not found.');
  assert.equal(state.busy.cancelRun, false);
});

test('late run lookup cannot replace the run for the current route', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const pending = new Map();
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = (url) => new Promise((resolve) => pending.set(url, resolve));
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);
  const runA = app.streamRun('run-a');
  const runB = app.streamRun('run-b');

  pending.get('/api/apply/run-a')(
    new Response(JSON.stringify({ run_id: 'run-a', finished: false }), { status: 200 }),
  );
  await runA;
  assert.equal(state.busy.run, true);
  assert.equal(state.run, null);
  assert.equal(streams.length, 0);

  pending.get('/api/apply/run-b')(
    new Response(JSON.stringify({ run_id: 'run-b', finished: false }), { status: 200 }),
  );
  await runB;

  assert.equal(state.busy.run, false);
  assert.equal(state.run.run_id, 'run-b');
  assert.equal(streams.length, 1);
  assert.equal(streams[0].url, '/api/apply/run-b/events');
});

test('profile change invalidates pending run lookup and clears its busy state', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  let resolveLookup;
  const streams = [];
  const profile = { name: 'next' };
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = (url) => url === '/api/apply/run-old'
    ? new Promise((resolve) => { resolveLookup = resolve; })
    : Promise.resolve(new Response(JSON.stringify({
      profiles: [profile], selected: profile.name, config_path: '/profiles.yaml',
    }), { status: 200 }));
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);
  const lookup = app.streamRun('run-old');
  assert.equal(state.busy.run, true);

  await app.selectProfile('next');

  assert.equal(state.busy.run, false);
  resolveLookup(new Response(JSON.stringify({ run_id: 'run-old', finished: false }), { status: 200 }));
  await lookup;

  assert.equal(state.busy.run, false);
  assert.equal(state.run, null);
  assert.equal(streams.length, 0);
});

test('profile change ignores callbacks from its previously attached run stream', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  const profile = { name: 'next' };
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = async (url) => url === '/api/apply/run-old'
    ? new Response(JSON.stringify({ run_id: 'run-old', finished: false }), { status: 200 })
    : new Response(JSON.stringify({
      profiles: [profile], selected: profile.name, config_path: '/profiles.yaml',
    }), { status: 200 });
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);

  await app.streamRun('run-old');
  await app.selectProfile('next');

  assert.equal(streams[0].closed, true);
  streams[0].onmessage({ data: JSON.stringify({ type: 'done', status: 'applied' }) });
  streams[0].onerror();
  streams[0].onopen();

  assert.equal(state.run, null);
  assert.deepEqual(state.runEvents, []);
  assert.equal(state.runConnection, null);
});

test('starting a run invalidates any pending route replay lookup', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  let resolveLookup;
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = (url, init) => url === '/api/apply/old-run'
    ? new Promise((resolve) => { resolveLookup = resolve; })
    : Promise.resolve(new Response(JSON.stringify({ run_id: 'new-run' }), { status: 200 }));
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);
  const oldLookup = app.streamRun('old-run');

  await app.startApply({ dry_run: false });
  resolveLookup(new Response(JSON.stringify({ run_id: 'old-run', finished: false }), { status: 200 }));
  await oldLookup;

  assert.equal(state.run.run_id, 'new-run');
  assert.equal(streams.length, 1);
  assert.equal(streams[0].url, '/api/apply/new-run/events');
});

test('failed apply request leaves pending route replay valid', async (t) => {
  const originalFetch = globalThis.fetch;
  const originalEventSource = globalThis.EventSource;
  let resolveLookup;
  const streams = [];
  t.after(() => { globalThis.fetch = originalFetch; globalThis.EventSource = originalEventSource; });
  globalThis.fetch = (url) => url === '/api/apply/old-run'
    ? new Promise((resolve) => { resolveLookup = resolve; })
    : Promise.resolve(new Response(JSON.stringify({ error: 'Apply failed.' }), { status: 500 }));
  globalThis.EventSource = class {
    constructor(url) { this.url = url; streams.push(this); }
    close() { this.closed = true; }
  };

  const { actions, initialState, reducer } = await import('../src/store.js');
  let state = initialState;
  const dispatch = (action) => { state = reducer(state, action); };
  const app = actions(dispatch);
  const oldLookup = app.streamRun('old-run');

  assert.equal(await app.startApply({ dry_run: false }), null);
  resolveLookup(new Response(JSON.stringify({ run_id: 'old-run', finished: false }), { status: 200 }));
  await oldLookup;

  assert.equal(state.run.run_id, 'old-run');
  assert.equal(streams.length, 1);
  assert.equal(streams[0].url, '/api/apply/old-run/events');
});
