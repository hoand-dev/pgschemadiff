const SQL_KW = /\b(BEGIN|COMMIT|ROLLBACK|SET|CREATE|ALTER|DROP|TABLE|TYPE|FUNCTION|TRIGGER|INDEX|UNIQUE|PRIMARY|KEY|FOREIGN|REFERENCES|ON|DELETE|CASCADE|UPDATE|ADD|COLUMN|USING|RETURNS|LANGUAGE|AS|DECLARE|END|FOR|LOOP|SELECT|FROM|WHERE|AND|OR|NULL|NOT|DEFAULT|CONCURRENTLY|IF|EXISTS|VALUE|REPLACE|VIEW|ENUM|CHECK|IN|CASE|WHEN|THEN|ELSE|EXECUTE|EACH|ROW|AFTER|BEFORE|INSERT|INTO|COALESCE|SUM|NOW|GEN_RANDOM_UUID|LOWER)\b/gi;
const SQL_TYPE = /\b(uuid|text|citext|varchar|bigint|integer|smallint|numeric|jsonb|json|timestamptz|timestamp|bytea|bool|boolean|date|interval)\b/g;
const SQL_NUM = /\b\d+\b/g;
const SQL_STR = /'[^']*'/g;
const SQL_COM = /--.*$/gm;

function hl(line) {
  if (typeof line !== 'string') return '';
  let output = line
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(SQL_COM, (match) => `\u0001com\u0002${match}\u0001/com\u0002`)
    .replace(SQL_STR, (match) => `\u0001str\u0002${match}\u0001/str\u0002`)
    .replace(SQL_KW, (match) => `\u0001kw\u0002${match}\u0001/kw\u0002`)
    .replace(SQL_TYPE, (match) => `\u0001ty\u0002${match}\u0001/ty\u0002`)
    .replace(SQL_NUM, (match) => `\u0001num\u0002${match}\u0001/num\u0002`);
  output = output
    .replace(/\u0001com\u0002/g, '<span class="com">').replace(/\u0001\/com\u0002/g, '</span>')
    .replace(/\u0001str\u0002/g, '<span class="str">').replace(/\u0001\/str\u0002/g, '</span>')
    .replace(/\u0001kw\u0002/g, '<span class="kw">').replace(/\u0001\/kw\u0002/g, '</span>')
    .replace(/\u0001ty\u0002/g, '<span class="ty">').replace(/\u0001\/ty\u0002/g, '</span>')
    .replace(/\u0001num\u0002/g, '<span class="num">').replace(/\u0001\/num\u0002/g, '</span>');
  return output;
}

function EmptyDiff({ children, onNavigate }) {
  return (
    <div style={{ padding: 16 }}>
      <div className="section-h"><h2>Diff</h2></div>
      <div className="note">
        {children}{' '}
        <a href="/connection" onClick={(event) => { event.preventDefault(); onNavigate('connection'); }}>Connection</a>
      </div>
    </div>
  );
}

function SideBySideDiff({ diff, comparison }) {
  const renderRows = (side) => side
    ? side.rows.map(([depth, label, value], index) => (
      <div key={`${label}-${index}`} className="diff-line" style={{ paddingLeft: 8 + depth * 18 }}>
        <span className="ct sql">{value === null ? `${label}:` : `${label}: ${value}`}</span>
      </div>
    ))
    : <div className="diff-line"><span className="ct sql">absent</span></div>;

  return (
    <div className="split-h" style={{ minWidth: 0, flex: '0 0 auto' }}>
      <div>
        <div className="split-head src">SOURCE · {comparison.source_name} · definitions</div>
        <div style={{ padding: '6px 0' }}>{renderRows(diff.side.source)}</div>
      </div>
      <div>
        <div className="split-head tgt">TARGET · {comparison.target_name} · definitions</div>
        <div style={{ padding: '6px 0' }}>{renderRows(diff.side.target)}</div>
      </div>
    </div>
  );
}

function InlineDiff({ lines }) {
  return (
    <div className="panel" style={{ flex: '0 0 auto' }}>
      <div className="panel-title"><span>Inline diff</span></div>
      <div style={{ padding: '6px 0' }}>
        {lines.map((line, index) => {
          const added = line.startsWith('+ ');
          const deleted = line.startsWith('- ');
          return (
            <div key={`${index}-${line}`} className={`diff-line ${added ? 'add' : deleted ? 'del' : ''}`}>
              <span className="sg">{added ? '+' : deleted ? '−' : ' '}</span>
              <span className="ct sql" dangerouslySetInnerHTML={{ __html: hl(added || deleted ? line.slice(2) : line) }} />
            </div>
          );
        })}
      </div>
    </div>
  );
}

function TreeDiff({ rows }) {
  return (
    <div className="panel" style={{ flex: '0 0 auto' }}>
      <div className="panel-title"><span>Tree diff</span></div>
      <div style={{ padding: '6px 0' }}>
        {rows.map(([depth, label, value], index) => (
          <div key={`${label}-${index}`} className="diff-line" style={{ paddingLeft: 8 + depth * 18 }}>
            <span className="ct sql">{value === null ? label : `${label}: ${value}`}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function DiffView({ id, mode, comparison, diff, busy = {}, onPickId, onModeChange, onNavigate }) {
  if (!comparison) return <EmptyDiff onNavigate={onNavigate}>No comparison available. Compare schemas to inspect a delta.</EmptyDiff>;
  if (!id) {
    return <div style={{ padding: 16 }}><div className="section-h"><h2>Diff</h2></div><div className="note">Select a changed object from Overview.</div></div>;
  }

  const ids = (comparison.changes || []).map((change) => change.delta_id);
  if (!ids.includes(id)) {
    return (
      <div style={{ padding: 16 }}>
        <div className="section-h"><h2>Diff</h2></div>
        <div className="note">
          <div>Unknown delta ID: {id}</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8 }}>
            {ids.map((deltaId) => <button key={deltaId} type="button" className="chip" onClick={() => onPickId(deltaId)}>{deltaId}</button>)}
          </div>
        </div>
      </div>
    );
  }
  if (diff?.delta_id !== id) {
    return <div style={{ padding: 16 }} className="muted" role="status">{busy.diff ? 'Loading diff…' : 'Diff details unavailable.'}</div>;
  }

  const change = comparison.changes.find((item) => item.delta_id === id);
  const neighbours = diff.neighbours || {};
  const modes = ['side', 'inline', 'tree'];

  return (
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 12, minHeight: '100%', minWidth: 0 }}>
      <div className="section-h">
        <h2>Diff: <span className="accent">{diff.qualified_name}</span></h2>
        <span className="crumb">{comparison.source_name} <span className="sep">→</span> {comparison.target_name} <span className="sep">·</span> {diff.kind}</span>
        <div className="right">
          <div role="group" aria-label="Diff display mode" style={{ display: 'flex', border: '1px solid var(--surface1)', borderRadius: 2, overflow: 'hidden', height: 22 }}>
            {modes.map((nextMode) => (
              <button
                key={nextMode}
                type="button"
                aria-pressed={mode === nextMode}
                onClick={() => onModeChange(nextMode)}
                style={{ padding: '0 12px', minWidth: 56, height: '100%', border: 0, cursor: 'pointer', background: mode === nextMode ? 'var(--mauve)' : 'transparent', color: mode === nextMode ? 'var(--base)' : 'var(--overlay1)', font: 'inherit', fontSize: 11.5, fontWeight: mode === nextMode ? 600 : 400 }}
              >{nextMode}</button>
            ))}
          </div>
        </div>
      </div>

      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center', fontSize: 11.5 }}>
        <span className="dim">jump:</span>
        <button type="button" className="chip" disabled={!neighbours.previous} onClick={() => onPickId(neighbours.previous)}>← previous</button>
        {diff.all_ids.map((deltaId) => (
          <button
            key={deltaId}
            type="button"
            className="chip"
            aria-current={deltaId === id ? 'page' : undefined}
            onClick={() => onPickId(deltaId)}
            style={{ background: deltaId === id ? 'var(--mauve)' : 'var(--surface0)', color: deltaId === id ? 'var(--base)' : 'var(--subtext1)', fontWeight: deltaId === id ? 600 : 400 }}
          >{deltaId}</button>
        ))}
        <button type="button" className="chip" disabled={!neighbours.next} onClick={() => onPickId(neighbours.next)}>next →</button>
      </div>

      {mode === 'side' && <SideBySideDiff diff={diff} comparison={comparison} />}
      {mode === 'inline' && <InlineDiff lines={diff.inline} />}
      {mode === 'tree' && <TreeDiff rows={diff.tree} />}

      <div className="panel">
        <div className="panel-title"><span>Forward migration · DDL</span><span className="chip">{diff.risk}</span></div>
        <div style={{ padding: 8 }}>
          {diff.forward_sql === null
            ? <div className="muted">Generate a plan to preview SQL</div>
            : diff.forward_sql.map((line, index) => <div key={`${index}-${line}`} className="sql" dangerouslySetInnerHTML={{ __html: hl(line) }} />)}
        </div>
      </div>

      <div className="panel">
        <div className="panel-title"><span>Rollback SQL</span></div>
        <div style={{ padding: 8 }} className="muted">Rollback SQL is not generated</div>
      </div>
      <div className="muted" style={{ fontSize: 11 }}>{change.reason}</div>
    </div>
  );
}
