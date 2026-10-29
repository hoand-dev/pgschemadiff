import { api, streamRun } from './api.js';

export const initialState = {
  profiles: null, selected: null, configPath: '',
  comparison: null, diff: null, migration: null, bundle: null,
  run: null, runEvents: [], runConnection: null, history: null, settings: null,
  busy: {}, status: '', error: '',
};

export function reducer(state, action) {
  switch (action.type) {
    case 'set': return { ...state, ...action.patch };
    case 'busy': return { ...state, busy: { ...state.busy, [action.key]: action.on } };
    case 'event': return { ...state, runEvents: [...state.runEvents, action.payload] };
    case 'profileMutation': {
      const wasSelected = action.oldName !== null && action.oldName === state.selected?.name;
      const next = {
        ...state,
        profiles: action.data.profiles,
        selected: action.operation === 'create'
          ? state.selected
          : action.data.profiles.find((profile) => profile.name === action.data.selected) || null,
        configPath: action.data.config_path,
      };
      if (wasSelected && action.operation !== 'create') {
        return reducer({ ...next, selected: action.data.profiles.find((profile) => profile.name === action.data.selected) || null }, { type: 'profileChanged' });
      }
      return next;
    }
    case 'profileChanged': return {
      ...state,
      comparison: null,
      diff: null,
      migration: null,
      bundle: null,
      run: null,
      runEvents: [],
      runConnection: null,
      history: null,
    };
    default: return state;
  }
}

export function actions(dispatch) {
  let streamedRunId = null;
  let closeRunStream = null;
  let runStreamGeneration = 0;
  let runLookupGeneration = 0;
  let selectedProfileName = null;
  const set = (patch) => dispatch({ type: 'set', patch });
  const closeActiveRunStream = () => {
    runStreamGeneration += 1;
    closeRunStream?.();
    closeRunStream = null;
    streamedRunId = null;
  };
  const request = async (key, operation, isCurrent = () => true) => {
    dispatch({ type: 'busy', key, on: true });
    set({ error: '' });
    try {
      return await operation();
    } catch (error) {
      if (isCurrent()) set({ error: error?.message || String(error) });
      return null;
    } finally {
      if (isCurrent()) dispatch({ type: 'busy', key, on: false });
    }
  };
  const saveProfiles = (data) => set({
    profiles: data.profiles,
    selected: data.profiles.find((profile) => profile.name === data.selected) || null,
    configPath: data.config_path,
  });
  const mutateProfile = async (method, operation, oldName, path, payload) => {
    dispatch({ type: 'busy', key: 'profileMutation', on: true });
    set({ error: '' });
    try {
      const data = await method(path, payload);
      if (operation !== 'create' && oldName === selectedProfileName) {
        runLookupGeneration += 1;
        dispatch({ type: 'busy', key: 'run', on: false });
        closeActiveRunStream();
      }
      dispatch({ type: 'profileMutation', data, operation, oldName });
      selectedProfileName = data.selected;
      return { ok: true };
    } catch (error) {
      const message = error?.message || String(error);
      set({ error: message });
      return { ok: false, error: message, fieldErrors: error?.fieldErrors || {} };
    } finally {
      dispatch({ type: 'busy', key: 'profileMutation', on: false });
    }
  };
  const attachRunStream = (runId, reset = false, initialRun = null) => {
    if (!runId || (streamedRunId === runId && !reset)) return;
    const changedRun = streamedRunId !== runId;
    closeActiveRunStream();
    const generation = runStreamGeneration;
    streamedRunId = runId;
    if (reset || changedRun) set({ runEvents: [] });
    const run = initialRun || { run_id: runId, finished: false };
    set({ run, runConnection: 'connecting' });
    const closeStream = streamRun(runId, (payload) => {
      if (generation !== runStreamGeneration) return;
      dispatch({ type: 'event', payload: { ...payload, receivedAt: Date.now() } });
      if (payload.type === 'done') {
        set({ run: { ...run, finished: true, result: payload }, runConnection: 'closed' });
        closeStream();
      }
    }, (runConnection) => {
      if (generation === runStreamGeneration) set({ runConnection });
    });
    closeRunStream = closeStream;
  };

  return {
    createProfile: (payload) => mutateProfile(api.post, 'create', null, '/profiles', payload),
    updateProfile: (oldName, payload) => mutateProfile(api.put, 'update', oldName, `/profiles/${encodeURIComponent(oldName)}`, payload),
    deleteProfile: (name) => mutateProfile(api.delete, 'delete', name, `/profiles/${encodeURIComponent(name)}`),
    loadProfiles: () => request('profiles', async () => {
      const data = await api.get('/profiles');
      saveProfiles(data);
      selectedProfileName = data.selected;
      return data;
    }),
    selectProfile: (name) => request('profile', async () => {
      const data = await api.post(`/profiles/${encodeURIComponent(name)}/select`, {});
      selectedProfileName = data.selected;
      runLookupGeneration += 1;
      dispatch({ type: 'busy', key: 'run', on: false });
      closeActiveRunStream();
      dispatch({ type: 'profileChanged' });
      saveProfiles(data);
      return data;
    }),
    testProfile: (name) => request('testProfile', () =>
      api.post(`/profiles/${encodeURIComponent(name)}/test`, {})),
    compare: () => request('compare', async () => {
      const data = await api.post('/compare', {});
      set({ comparison: data, diff: null, migration: null, bundle: null });
      return data;
    }),
    loadComparison: () => request('comparison', async () => {
      const data = await api.get('/comparison');
      set({ comparison: data, diff: null });
      return data;
    }),
    loadDiff: (id) => request('diff', async () => {
      const data = await api.get(`/diff/${encodeURIComponent(id)}`);
      set({ diff: data });
      return data;
    }),
    generate: (maxRisk) => request('generate', async () => {
      const data = await api.post('/migration', { max_risk: maxRisk });
      set({ migration: data, bundle: null, diff: null });
      return data;
    }),
    writeBundle: (dir) => request('writeBundle', async () => {
      const data = await api.post('/migration/write', { output_dir: dir });
      set({ migration: data, bundle: null });
      return data;
    }),
    loadBundle: (path) => request('loadBundle', async () => {
      const data = await api.post('/apply/bundle', path ? { path } : {});
      set({ bundle: data });
      return data;
    }),
    startApply: (opts = {}) => request('apply', async () => {
      const data = await api.post('/apply', opts);
      runLookupGeneration += 1;
      dispatch({ type: 'busy', key: 'run', on: false });
      attachRunStream(data.run_id, true);
      return data;
    }),
    streamRun: (id) => {
      if (streamedRunId === id) return Promise.resolve(null);
      const lookup = ++runLookupGeneration;
      closeActiveRunStream();
      set({ run: null, runEvents: [], runConnection: null });
      return request('run', async () => {
        const run = await api.get(`/apply/${encodeURIComponent(id)}`).catch((error) => {
          if (error?.message === 'Not found.') throw new Error('Run not found.');
          throw error;
        });
        if (lookup !== runLookupGeneration) return null;
        attachRunStream(id, false, run);
        return run;
      }, () => lookup === runLookupGeneration);
    },
    cancelRun: (id) => request('cancelRun', () =>
      api.post(`/apply/${encodeURIComponent(id)}/cancel`, {}).catch((error) => {
        if (error?.message === 'Not found.') throw new Error('Run not found.');
        throw error;
      })),
    loadHistory: () => request('history', async () => {
      const data = await api.get('/history');
      set({ history: data });
      return data;
    }),
    loadSettings: () => request('settings', async () => {
      const data = await api.get('/settings');
      set({ settings: data, configPath: data.config_path });
      return data;
    }),
  };
}
