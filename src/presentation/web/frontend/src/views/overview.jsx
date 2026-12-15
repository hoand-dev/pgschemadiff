import { useState } from 'react';
import { filterChanges, filterValues, riskFilterValues } from './overview-data.js';

function opClass(op) {
  if (op === 'create') return 'add';
  if (op === 'drop') return 'del';
  if (op === 'conflict') return 'conflict';
  return 'mod';
}

function riskClass(risk) {
  if (risk === 'warning') return 'warn';
  if (risk === 'dangerous' || risk === 'destructive') return 'del';
  if (risk === 'blocked') return 'conflict';
  return '';
}

function FilterOptions({ label, values, selected, onSelect, uppercase = false }) {
  return (
    <>
      <span className="dim">{label}:</span>
      {['all', ...values].map((value) => (
        <button
          key={value}
          type="button"
          aria-pressed={selected === value}
          onClick={() => onSelect(value)}
          style={{
            padding: 0,
            border: 0,
            borderBottom: selected === value ? '1px solid var(--mauve)' : '1px solid transparent',
            background: 'transparent',
            color: selected === value ? 'var(--mauve)' : 'var(--overlay1)',
            cursor: 'pointer',
            font: 'inherit',
          }}
        >
          {uppercase && value !== 'all' ? value.toUpperCase() : value}
        </button>
      ))}
    </>
  );
}

export function OverviewView({ comparison, busy = {}, onReDiff, onGenerate, onPickChange, onNavigate }) {
  const [opFilter, setOpFilter] = useState('all');
  const [riskFilter, setRiskFilter] = useState('all');

  if (!comparison) {
    return (
      <div style={{ padding: 16 }}>
        <div className="section-h"><h2>Overview</h2></div>
        <div className="note">
          No comparison yet. Select a profile and compare schemas.{' '}
          <a className="note-link" href="/connection" onClick={(event) => { event.preventDefault(); onNavigate('connection'); }}>Go to connection</a>
        </div>
      </div>
    );
  }

  const changes = comparison.changes || [];
  const counts = comparison.counts || {};
  const operations = filterValues(changes, 'op');
  const risks = riskFilterValues();
  const rows = filterChanges(changes, opFilter, riskFilter);

  return (
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="section-h">
        <h2>Overview</h2>
        <span className="crumb">{comparison.source_name} <span className="sep">→</span> {comparison.target_name}</span>
        <div className="right">
          <button type="button" className="btn" disabled={busy.compare} onClick={onReDiff}>re-diff</button>
          <button type="button" className="btn primary" onClick={onGenerate}><span className="kb">ga</span>generate migration</button>
        </div>
      </div>

      <div className="stat-grid">
        {[
          ['add', 'added', '+', counts.added ?? 0],
          ['mod', 'modified', '~', counts.modified ?? 0],
          ['del', 'dropped', '-', counts.dropped ?? 0],
          ['conflict', 'blocked', '!', counts.blocked ?? 0],
        ].map(([className, label, prefix, value]) => (
          <div key={label} className={`stat ${className}`}>
            <span className="label">{label}</span>
            <span className="value">{prefix}{value}</span>
          </div>
        ))}
      </div>

      <div className="panel">
        <div className="panel-title">
          <span>Changes ({rows.length}/{changes.length})</span>
          <div style={{ display: 'flex', gap: 8, fontSize: 11, textTransform: 'none', letterSpacing: 0 }}>
            <FilterOptions label="op" values={operations} selected={opFilter} onSelect={setOpFilter} uppercase />
            <span className="dim" style={{ marginLeft: 8 }}>risk:</span>
            {['all', ...risks].map((risk) => (
              <button
                key={risk}
                type="button"
                aria-pressed={riskFilter === risk}
                onClick={() => setRiskFilter(risk)}
                style={{
                  padding: 0,
                  border: 0,
                  borderBottom: riskFilter === risk ? '1px solid var(--mauve)' : '1px solid transparent',
                  background: 'transparent',
                  color: riskFilter === risk ? 'var(--mauve)' : 'var(--overlay1)',
                  cursor: 'pointer',
                  font: 'inherit',
                }}
              >{risk}</button>
            ))}
          </div>
        </div>
        <table className="tui-table">
          <thead><tr><th style={{ width: 72 }}>#</th><th style={{ width: 88 }}>op</th><th style={{ width: 140 }}>kind</th><th>object</th><th>detail</th><th style={{ width: 100 }}>risk</th></tr></thead>
          <tbody>
            {rows.map((change) => (
              <tr
                key={change.delta_id}
                tabIndex={0}
                onClick={() => onPickChange(change)}
                onKeyDown={(event) => { if (event.key === 'Enter') onPickChange(change); }}
                style={{ cursor: 'pointer' }}
              >
                <td className="dim">{change.delta_id}</td>
                <td><span className={`chip ${opClass(change.op)}`}>{change.op.toUpperCase()}</span></td>
                <td className="muted">{change.kind}</td>
                <td><span className="accent">{change.qualified_name}</span></td>
                <td className="muted" style={{ fontSize: 12 }}>{change.reason || '—'}</td>
                <td>
                  <span
                    className={`chip ${riskClass(change.risk)}`}
                    style={change.risk === 'safe' ? { background: 'rgba(166,227,161,0.10)', color: 'var(--green)' } : {}}
                  >{change.risk}</span>
                </td>
              </tr>
            ))}
            {!rows.length && <tr><td colSpan="6" className="muted">No changes match these filters.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
