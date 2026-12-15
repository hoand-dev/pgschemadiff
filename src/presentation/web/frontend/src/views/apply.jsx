import { useEffect, useMemo, useState } from 'react';
import { ConfirmApplyModal } from '../modals.jsx';

// A blank field means the default: lock_timeout_ms 0 would disable PostgreSQL's lock timeout.
export function timeoutMs(value, fallback) { return String(value).trim() === '' ? fallback : Number(value); }
function time(value) { return new Date(value).toLocaleTimeString('en-GB', { hour12: false }); }
function eventDetails(event) {
  return ['unit_index', 'statement_index', 'delta_id', 'line_range', 'sqlstate'].filter((key) => event[key] !== undefined)
    .map((key) => `${key}=${Array.isArray(event[key]) ? event[key].join('-') : event[key]}`).join(' ');
}

export function ApplyView({ routeId, migration, bundle, selected, settings, run, runEvents = [], runConnection, busy = {}, onLoadBundle, onStartApply, onCancelRun, onStreamRun }) {
  const [lockTimeout, setLockTimeout] = useState(settings?.lock_timeout_ms_default ?? 5000);
  const [statementTimeout, setStatementTimeout] = useState(settings?.statement_timeout_ms_default ?? 0);
  const [confirm, setConfirm] = useState(false);
  const [confirmRouteId, setConfirmRouteId] = useState(null);
  useEffect(() => { if (migration?.written_path && !bundle) onLoadBundle(); }, [migration?.written_path, bundle, onLoadBundle]);
  useEffect(() => {
    setConfirm(false);
    setConfirmRouteId(null);
    if (routeId) onStreamRun(routeId);
  }, [routeId, onStreamRun]);
  const routeMatchesRun = !routeId || run?.run_id === routeId;
  const visibleRun = routeMatchesRun ? run : null;
  const visibleEvents = visibleRun ? runEvents : [];
  const loadingRun = Boolean(routeId && busy.run);
  const confirmationMatchesRoute = routeId === confirmRouteId && routeMatchesRun && !loadingRun;
  const started = visibleEvents.find((event) => event.type === 'RunStarted');
  const finished = visibleEvents.filter((event) => ['UnitFinished', 'UnitFailed'].includes(event.type)).length;
  const unitCount = started?.unit_count ?? visibleEvents.find((event) => event.unit_count !== undefined)?.unit_count ?? bundle?.units?.length ?? 0;
  const units = useMemo(() => bundle?.units || [], [bundle]);
  const statusEvent = visibleEvents.find((event) => event.type === 'status');
  const terminal = visibleEvents.find((event) => event.type === 'done');
  const connectionMessage = {
    connecting: 'Connecting to live updates…',
    connected: 'Live updates connected.',
    reconnecting: 'Live updates interrupted; reconnecting…',
  }[runConnection];
  const start = (dryRun, approved = false) => onStartApply({ dry_run: dryRun, approve_destructive: approved, lock_timeout_ms: timeoutMs(lockTimeout, settings?.lock_timeout_ms_default ?? 5000), statement_timeout_ms: timeoutMs(statementTimeout, settings?.statement_timeout_ms_default ?? 0) });
  return <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
    <div className="section-h"><h2>Apply migration</h2>{loadingRun && <span className="crumb">Loading run…</span>}{visibleRun?.run_id && <span className="crumb">run {visibleRun.run_id}</span>}</div>
    {visibleRun && connectionMessage && <div className={`note ${runConnection === 'reconnecting' ? 'err' : ''}`} role="status" aria-live="polite">{connectionMessage}</div>}
    {bundle && <>
      <div className="panel"><div className="panel-title">Validated bundle</div><div style={{ padding: 10 }}>{bundle.id} · {bundle.slug} · {bundle.overall_max_risk || '—'} · {units.length} units</div></div>
      <div className="panel"><div className="panel-title">Options</div><div style={{ padding: 10, display: 'flex', gap: 12 }}>
        <label>lock timeout (ms) <input type="number" min="0" step="1" value={lockTimeout} onChange={(e) => setLockTimeout(e.target.value)} /></label>
        <label>statement timeout (ms) <input type="number" min="0" step="1" value={statementTimeout} onChange={(e) => setStatementTimeout(e.target.value)} /></label>
        <button className="btn" type="button" disabled={busy.apply || loadingRun || !routeMatchesRun || (visibleRun && !visibleRun.finished)} onClick={() => start(true)}>dry run</button>
        <button className="btn danger" type="button" disabled={busy.apply || loadingRun || !routeMatchesRun || (visibleRun && !visibleRun.finished) || bundle.has_blocked} onClick={() => { setConfirmRouteId(routeId); setConfirm(true); }}>apply now</button>
      </div></div>
      <div className="panel"><div className="panel-title">Pre-flight</div><div style={{ padding: 10 }}>✓ bundle validated{statusEvent && ` · ${statusEvent.message}`} · {bundle.has_blocked ? '✗ BLOCKED units present' : '✓ no BLOCKED units'}</div></div>
    </>}
    {!bundle && !routeId && <div className="note">Save a bundle in Migration before applying.</div>}
    {visibleRun && <><div className="panel"><div className="panel-title">Progress · {finished}/{unitCount} units</div><div style={{ padding: 10 }}>{units.map((unit) => {
        const events = visibleEvents.filter((event) => event.unit_index === unit.index && ['UnitStarted', 'UnitFinished', 'UnitFailed'].includes(event.type));
        return <div key={unit.index}>Unit {unit.index}: {events.at(-1)?.type || 'pending'} {events.at(-1)?.error_class || ''} {events.at(-1)?.sqlstate || ''}</div>;
      })}{!units.length && !visibleRun.finished && <div className="dim">Waiting for replayed run events…</div>}{terminal && <div className={`note ${terminal.status === 'applied' || terminal.status === 'dry-run-passed' ? 'ok' : 'err'}`}>{terminal.message || `Run ${terminal.status}.`}</div>}{visibleRun.run_id && !visibleRun.finished && <button className="btn" type="button" disabled={busy.cancelRun} onClick={() => { if (window.confirm('Cancel this migration run?')) onCancelRun(visibleRun.run_id); }}>cancel run</button>}</div></div>
        <div className="panel"><div className="panel-title">Live log</div><div className="sql" style={{ maxHeight: 240, overflow: 'auto' }}>{visibleEvents.map((event, i) => <div className={`diff-line ${event.type === 'done' ? (event.status === 'applied' || event.status === 'dry-run-passed' ? 'add' : 'del') : ''}`} key={`${i}-${event.type}`}>{time(event.receivedAt || Date.now())} {event.type} {eventDetails(event)} {event.message || event.status || ''}</div>)}</div></div></>}
    {confirm && bundle && confirmationMatchesRoute && <ConfirmApplyModal bundle={bundle} target={selected?.target} onClose={() => { setConfirm(false); setConfirmRouteId(null); }} onConfirm={(approved) => { setConfirm(false); setConfirmRouteId(null); if (confirmationMatchesRoute) start(false, approved); }} />}
  </div>;
}
