import { useState } from 'react';
import { navigate } from '../router.js';

const SQL_KW = /\b(BEGIN|COMMIT|ROLLBACK|SET|CREATE|ALTER|DROP|TABLE|TYPE|FUNCTION|TRIGGER|INDEX|UNIQUE|PRIMARY|KEY|FOREIGN|REFERENCES|ON|DELETE|CASCADE|UPDATE|ADD|COLUMN|USING|RETURNS|LANGUAGE|AS|DECLARE|END|SELECT|FROM|WHERE|AND|OR|NULL|NOT|DEFAULT|CONCURRENTLY|IF|EXISTS|VALUE|REPLACE|VIEW|ENUM|CHECK|INSERT|INTO)\b/gi;
function hl(line) {
  return line.replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(SQL_KW, '<span class="kw">$1</span>');
}

export function MigrationView({ migration, busy = {}, onGenerate, onWriteBundle }) {
  const [maxRisk, setMaxRisk] = useState('warning');
  const [outputDir, setOutputDir] = useState('');
  const [rollback, setRollback] = useState(false);
  const sql = rollback ? migration?.down_sql : migration?.up_sql;
  return <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 12, height: '100%' }}>
    <div className="section-h"><h2>Migration script</h2><div className="right">
      <label className="migration-risk">max risk <select className="migration-risk-select" value={maxRisk} onChange={(e) => setMaxRisk(e.target.value)}>{['safe', 'warning', 'dangerous', 'destructive'].map((risk) => <option key={risk}>{risk}</option>)}</select></label>
      <button type="button" className="btn primary" disabled={busy.generate} onClick={() => onGenerate(maxRisk)}>generate</button>
      <input className="migration-output-dir" aria-label="output directory" value={outputDir} onChange={(e) => setOutputDir(e.target.value)} placeholder="output directory" />
      <button type="button" className="btn" disabled={!migration || !outputDir.trim() || busy.writeBundle} onClick={() => onWriteBundle(outputDir)}>save bundle</button>
      <button type="button" className="btn" disabled={!migration?.written_path} onClick={() => navigate('apply')}>apply →</button>
    </div></div>
    {!migration ? <div className="note">Generate a migration from current comparison.</div> : <>
      <div className="crumb">{migration.written_path || 'Bundle not saved.'} · {migration.line_count} lines · {migration.bytes} bytes · {migration.sha256}</div>
      <div style={{ display: 'flex', gap: 6 }}><button className="btn" type="button" onClick={() => setRollback(false)}>forward</button><button className="btn" type="button" onClick={() => setRollback(true)}>Rollback notes — not executable</button></div>
      <div className="panel" style={{ overflow: 'auto', flex: 1 }}><div className="panel-title">{rollback ? 'Rollback notes — not executable' : 'up.sql'}</div>
        <div className="sql">{(sql || '').split('\n').map((line, i) => <div className="diff-line" key={i}><span className="dim">{i + 1}</span> <span dangerouslySetInnerHTML={{ __html: hl(line) }} /></div>)}</div>
      </div>
      <div className="panel"><div className="panel-title">Execution plan</div><table className="tui-table"><thead><tr><th>Unit</th><th>Risk</th><th>Transaction</th><th>Changes</th><th>Statements</th></tr></thead><tbody>{migration.units.map((unit) => <tr key={unit.index}><td>{unit.index}</td><td>{unit.max_risk}</td><td>{unit.transactional ? 'yes' : 'no'}</td><td>{unit.delta_ids.join(', ') || '—'}</td><td>{unit.statement_count}</td></tr>)}</tbody></table></div>
    </>}
  </div>;
}
