import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import { actions, initialState, reducer } from './store.js';
import { navigate, useRoute } from './router.js';
import { Cmdbar, Header, Sidebar, Statusbar } from './chrome.jsx';
import { HelpModal } from './modals.jsx';
import { ConnectionView } from './views/connection.jsx';
import { OverviewView } from './views/overview.jsx';
import { DiffView } from './views/diff.jsx';
import { MigrationView } from './views/migration.jsx';
import { ApplyView } from './views/apply.jsx';
import { HistoryView } from './views/history.jsx';
import { SettingsView } from './views/settings.jsx';

const VIEW_TABS = [
  { id: 'connection', key: 'c', label: 'Connection', kb: 'gc' },
  { id: 'overview', key: 'o', label: 'Overview', kb: 'go' },
  { id: 'diff', key: 'd', label: 'Diff', kb: 'gd' },
  { id: 'migration', key: 'm', label: 'Migration', kb: 'gm' },
  { id: 'apply', key: 'a', label: 'Apply', kb: 'ga' },
  { id: 'history', key: 'h', label: 'History', kb: 'gh' },
  { id: 'settings', key: 's', label: 'Settings', kb: 'gs' },
];

function storedTheme() {
  try {
    return localStorage.getItem('pgsd-theme') === 'latte' ? 'latte' : 'mocha';
  } catch {
    return 'mocha';
  }
}

export function App() {
  const route = useRoute();
  const [state, dispatch] = useReducer(reducer, initialState);
  const appActions = useMemo(() => actions(dispatch), [dispatch]);
  const [theme, setTheme] = useState(storedTheme);
  const [mode, setMode] = useState('normal');
  const [showHelp, setShowHelp] = useState(false);
  const [hint, setHint] = useState('press ? for help');
  const [termSize, setTermSize] = useState(null);
  const pendingG = useRef(false);
  const metricsRef = useRef(null);

  const switchTheme = useCallback(() => {
    setTheme((current) => current === 'mocha' ? 'latte' : 'mocha');
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem('pgsd-theme', theme);
    } catch {
      // Theme remains usable when storage is unavailable.
    }
    document.documentElement.setAttribute('data-theme', theme);
  }, [theme]);

  useEffect(() => {
    appActions.loadProfiles();
    appActions.loadComparison();
    appActions.loadSettings();
  }, [appActions]);

  useEffect(() => {
    if (route.view === 'diff' && route.id && state.comparison && state.diff?.delta_id !== route.id) {
      appActions.loadDiff(route.id);
    }
  }, [appActions, route.id, route.view, state.comparison, state.diff]);

  const applyFromView = useCallback(async (options) => {
    const result = await appActions.startApply(options);
    if (result?.run_id) navigate('apply', result.run_id);
  }, [appActions]);

  useEffect(() => {
    const measure = () => {
      const element = metricsRef.current;
      if (!element) return;
      const charWidth = element.getBoundingClientRect().width / 10;
      const styles = window.getComputedStyle(element);
      const lineHeight = Number.parseFloat(styles.lineHeight)
        || Number.parseFloat(styles.fontSize) * 1.55;
      if (charWidth > 0 && lineHeight > 0) {
        setTermSize({
          cols: Math.floor(window.innerWidth / charWidth),
          rows: Math.floor(window.innerHeight / lineHeight),
        });
      }
    };
    measure();
    window.addEventListener('resize', measure);
    document.fonts?.ready?.then(measure);
    return () => window.removeEventListener('resize', measure);
  }, []);

  const runCommand = (command) => {
    if (command === '__escape' || command === '') {
      setMode('normal');
      return;
    }
    const normalized = command.trim().toLowerCase();
    setHint(`:${normalized} — executed`);
    if (normalized === 'q') {
      setHint('goodbye :)');
    } else if (normalized === '?' || normalized === 'help') {
      setShowHelp(true);
    } else if (normalized.startsWith('set bg=') || normalized.startsWith('set theme=')) {
      const nextTheme = normalized.split('=')[1];
      if (nextTheme === 'mocha' || nextTheme === 'latte') setTheme(nextTheme);
    } else if (normalized === 'apply') {
      navigate('apply');
    } else if (normalized === 'overview' || normalized === 'o') {
      navigate('overview');
    } else if (normalized === 'diff' || normalized.startsWith('diff ')) {
      const text = normalized.slice(5).trim();
      const change = text && state.comparison?.changes.find((item) =>
        item.qualified_name.toLowerCase().includes(text));
      if (change) navigate('diff', change.delta_id);
      else if (!text) navigate(
        'diff',
        route.view === 'diff' ? route.id : null,
        route.view === 'diff' && route.mode !== 'side' ? route.mode : null,
      );
      else setHint(`No change matches: ${text}`);
    } else if (normalized === 'migration' || normalized === 'm') {
      navigate('migration');
    } else if (normalized === 'history' || normalized === 'h') {
      navigate('history');
    } else if (normalized === 'settings' || normalized === 'config') {
      navigate('settings');
    } else if (normalized === 'conn' || normalized === 'connection') {
      navigate('connection');
    } else {
      setHint(`E492: not an editor command: ${command}`);
    }
    setMode('normal');
  };

  useEffect(() => {
    const handleKeyDown = (event) => {
      if (mode === 'command') return;
      if (event.target.tagName === 'INPUT' || event.target.tagName === 'TEXTAREA') return;
      if (['Shift', 'Control', 'Alt', 'Meta'].includes(event.key)) return;

      if (event.key === ':') {
        event.preventDefault();
        setMode('command');
        return;
      }
      if (event.key === '?') {
        event.preventDefault();
        setShowHelp(true);
        return;
      }
      if (event.key === 'Escape') {
        setMode('normal');
        setShowHelp(false);
        pendingG.current = false;
        return;
      }

      const viewByKey = {
        c: 'connection', o: 'overview', d: 'diff', m: 'migration',
        a: 'apply', h: 'history', s: 'settings',
      };
      if (pendingG.current) {
        pendingG.current = false;
        if (viewByKey[event.key]) {
          const view = viewByKey[event.key];
          const keepRouteId = view === route.view && (view === 'diff' || view === 'apply');
          const keepDiffMode = view === 'diff' && route.view === 'diff' && route.mode !== 'side';
          navigate(view, keepRouteId ? route.id : null, keepDiffMode ? route.mode : null);
          setHint(`g${event.key} — ${view}`);
          return;
        }
        if (event.key === 'T') {
          switchTheme();
          setHint('theme toggled');
          return;
        }
      }
      if (event.key === 'g') {
        pendingG.current = true;
        setHint('g…');
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [mode, route.id, route.mode, switchTheme]);

  const comparison = state.comparison;
  const counts = comparison?.counts;
  const changes = comparison?.changes || [];
  const unknownDiff = route.view === 'diff' && route.id && comparison
    && !changes.some((change) => change.delta_id === route.id);
  const staleDiffNotFound = state.error === 'Not found.'
    && (route.view !== 'diff' || unknownDiff);
  const selectedChange = route.view === 'diff' && route.id && (state.diff?.qualified_name
    || changes.find((change) => change.delta_id === route.id)?.qualified_name
    || route.id);
  const profileName = state.selected?.name || '—';
  const sourceDb = state.selected?.source?.database || '—';
  const targetDb = state.selected?.target?.database || '—';
  const titleSize = termSize ? `${termSize.cols}×${termSize.rows}` : '—×—';

  const tabbar = (
    <div className="tabbar">
      {VIEW_TABS.map((view) => {
        const count = view.id === 'overview' || view.id === 'diff'
          ? comparison ? changes.length : null
          : view.id === 'history' ? state.history?.runs.length ?? null : null;
        const showApply = view.id === 'apply' && state.run && !state.run.finished;
        return (
          <div
            key={view.id}
            className={`tab ${route.view === view.id ? 'active' : ''}`}
            onClick={() => {
              const keepRouteId = view.id === route.view && (view.id === 'diff' || view.id === 'apply');
              const keepDiffMode = view.id === 'diff' && route.view === 'diff' && route.mode !== 'side';
              navigate(view.id, keepRouteId ? route.id : null, keepDiffMode ? route.mode : null);
            }}
          >
            <span>{view.label}</span>
            <span className="tkey">{view.kb}</span>
            {count !== null && <span className="tcount">{count}</span>}
            {showApply && <span className="tcount" style={{ color: 'var(--green)' }}>●</span>}
          </div>
        );
      })}
      <div style={{ flex: 1, borderBottom: '1px solid var(--surface0)' }} />
      {counts && <div style={{
        display: 'flex',
        alignItems: 'center',
        padding: '0 12px',
        fontSize: 11,
        color: 'var(--overlay1)',
        gap: 12,
        borderBottom: '1px solid var(--surface0)',
        borderLeft: '1px solid var(--surface0)',
      }}>
        <span><span className="ok">+{counts.added}</span> added</span>
        <span><span className="warn">~{counts.modified}</span> modified</span>
        <span><span className="err">-{counts.dropped}</span> dropped</span>
        <span style={{ color: 'var(--peach)' }}>!{counts.blocked} blocked</span>
      </div>}
    </div>
  );

  return (
    <div className="terminal">
      <span
        ref={metricsRef}
        aria-hidden="true"
        style={{ position: 'fixed', left: '-10000px', top: 0, visibility: 'hidden', whiteSpace: 'pre' }}
      >MMMMMMMMMM</span>
      <div className="term-titlebar">
        <div className="term-dots"><span className="term-dot r" /><span className="term-dot y" /><span className="term-dot g" /></div>
        <div className="term-title">pgschemadiff — {profileName} — {sourceDb} → {targetDb} — {titleSize}</div>
        <div style={{ color: 'var(--overlay0)', fontSize: 11 }}>tmux 0:pgsd*</div>
      </div>
      <div className="app">
        <Header
          mode={mode}
          theme={theme}
          onThemeToggle={switchTheme}
          selected={state.selected}
          onOpenCmd={() => setMode('command')}
        />
        <div className="body">
          <Sidebar
            comparison={comparison}
            onSelect={(node) => {
              if (!node.children?.length && node.delta_ids?.[0]) navigate('diff', node.delta_ids[0]);
            }}
            selected={route.view === 'diff' ? route.id : null}
          />
          <div className="main">
            {tabbar}
            <div className="view" aria-live="polite">
              {state.error && !staleDiffNotFound && <div className="note err">{state.error}</div>}
              {route.view === 'connection' && <ConnectionView
                key={state.selected?.name || 'no-profile'}
                selected={state.selected}
                profiles={state.profiles || []}
                configPath={state.configPath}
                busy={state.busy}
                applyBusy={Boolean(state.run && !state.run.finished)}
                onCreateProfile={appActions.createProfile}
                onUpdateProfile={appActions.updateProfile}
                onDeleteProfile={appActions.deleteProfile}
                onTest={() => state.selected && appActions.testProfile(state.selected.name)}
                onCompare={async () => {
                  const result = await appActions.compare();
                  if (result) navigate('overview');
                }}
                onSelectProfile={(name) => appActions.selectProfile(name)}
              />}
              {route.view === 'overview' && <OverviewView
                comparison={comparison}
                busy={state.busy}
                onReDiff={() => appActions.compare()}
                onGenerate={() => navigate('migration')}
                onPickChange={(change) => navigate('diff', change.delta_id)}
                onNavigate={(view) => navigate(view)}
              />}
              {route.view === 'diff' && <DiffView
                id={route.id}
                mode={route.mode}
                comparison={comparison}
                diff={state.diff}
                busy={state.busy}
                onPickId={(id) => navigate('diff', id, route.mode === 'side' ? null : route.mode)}
                onModeChange={(mode) => navigate('diff', route.id, mode)}
                onNavigate={(view) => navigate(view)}
              />}
              {route.view === 'migration' && <MigrationView migration={state.migration} busy={state.busy} onGenerate={appActions.generate} onWriteBundle={appActions.writeBundle} />}
              {route.view === 'apply' && <ApplyView routeId={route.id} migration={state.migration} bundle={state.bundle} selected={state.selected} settings={state.settings} run={state.run} runEvents={state.runEvents} runConnection={state.runConnection} busy={state.busy} onLoadBundle={appActions.loadBundle} onStartApply={applyFromView} onCancelRun={appActions.cancelRun} onStreamRun={appActions.streamRun} />}
              {route.view === 'history' && <HistoryView history={state.history} busy={state.busy} onLoad={appActions.loadHistory} />}
              {route.view === 'settings' && <SettingsView settings={state.settings} selected={state.selected} configPath={state.configPath} theme={theme} onTheme={setTheme} />}
            </div>
          </div>
        </div>
        <Statusbar mode={mode} view={route.view} selected={selectedChange} counts={counts} />
        <Cmdbar mode={mode} onCommand={runCommand} hint={hint} />
      </div>
      {showHelp && <HelpModal onClose={() => setShowHelp(false)} />}
    </div>
  );
}
