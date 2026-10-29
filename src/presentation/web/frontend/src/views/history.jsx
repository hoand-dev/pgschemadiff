import { useEffect, useState } from 'react';

function duration(run) { if (!run.finished_at) return 'running'; return `${Math.max(0, Math.round((Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000))}s`; }
export function HistoryView({ history, busy = {}, onLoad }) {
  const [selected, setSelected] = useState(null);
  useEffect(() => { onLoad(); }, [onLoad]);
  const runs = history?.runs || [];
  const current = runs.find((run) => run.bundle_id === selected) || runs[0];
  return <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
    <div className="section-h"><h2>Migration history</h2><div className="right"><button type="button" className="btn" disabled={busy.history} onClick={onLoad}>refresh</button></div></div>
    {!runs.length ? <div className={history?.status ? 'note' : 'note err'}>{history?.status || 'History unavailable.'}</div> : <div className="panel"><table className="tui-table"><thead><tr><th>Bundle</th><th>Started</th><th>Duration</th><th>Status</th></tr></thead><tbody>{runs.map((run) => <tr key={`${run.bundle_id}-${run.started_at}`} style={{ background: current === run ? 'var(--surface0)' : undefined }}><td><button type="button" className="history-run-select" aria-pressed={current === run} onClick={() => setSelected(run.bundle_id)}>{run.bundle_id}</button></td><td>{new Date(run.started_at).toLocaleString()}</td><td>{duration(run)}</td><td><span className={`chip ${run.status === 'applied' ? 'add' : run.status === 'failed' ? 'del' : 'mod'}`}>{run.status}</span></td></tr>)}</tbody></table></div>}
    {current && <div className="panel"><div className="panel-title">Run units</div><table className="tui-table"><thead><tr><th>Unit</th><th>Status</th><th>Transaction</th><th>Started</th><th>Finished</th><th>Failed statement</th><th>Error</th><th>SQLSTATE</th></tr></thead><tbody>{current.units.map((unit) => <tr key={unit.index}><td>{unit.index}</td><td>{unit.status}</td><td>{unit.transactional ? 'yes' : 'no'}</td><td>{unit.started_at || '—'}</td><td>{unit.finished_at || '—'}</td><td>{unit.failed_statement_index ?? '—'}</td><td>{unit.error_class || '—'}</td><td>{unit.sqlstate || '—'}</td></tr>)}</tbody></table></div>}
  </div>;
}
