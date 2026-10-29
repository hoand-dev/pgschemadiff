import { useEffect, useRef, useState } from 'react';

const ICONS = {
  schema: '◈',
  group: '▾',
  groupCollapsed: '▸',
  table: '▦',
  view: '◫',
  func: 'ƒ',
  index: '⌘',
  trigger: '⚡',
  type: '𝒯',
  col: '·',
};

export function Header({ mode, theme, onThemeToggle, selected, onOpenCmd }) {
  const source = selected?.source;
  const target = selected?.target;

  return (
    <div className="header">
      <div className="brand">
        <span style={{ fontSize: 16 }}>◈</span>
        <span>pgschemadiff</span>
        {selected && <span className="ver">{selected.name}</span>}
      </div>
      <span className={`mode-badge ${mode}`}>{mode.toUpperCase()}</span>

      <div className="conn-pill">
        <span className="dot" style={{ background: 'var(--overlay0)' }} />
        <span className="label">src</span>
        <span className="val">{source?.database || '—'}</span>
        {source?.host && <span className="dim" style={{ fontSize: 11 }}>@{source.host.split('.')[0]}</span>}
      </div>
      <span style={{ color: 'var(--overlay0)' }}>→</span>
      <div className="conn-pill">
        <span className="dot" style={{ background: 'var(--overlay0)' }} />
        <span className="label">tgt</span>
        <span className="val tgt">{target?.database || '—'}</span>
        {target?.host && <span className="dim" style={{ fontSize: 11 }}>@{target.host.split('.')[0]}</span>}
      </div>

      <div className="header-right">
        <button
          type="button"
          className="btn"
          style={{ padding: '1px 8px' }}
          onClick={onThemeToggle}
          title="Toggle theme (gT)"
        >
          {theme === 'mocha' ? '☾ mocha' : '☀ latte'}
        </button>
        <button type="button" className="btn" style={{ padding: '1px 8px' }} onClick={onOpenCmd}>
          : <span className="dim">cmd</span>
        </button>
      </div>
    </div>
  );
}

export function StatusGlyph({ status }) {
  if (!status) return <span className="tw-icon t-col">{ICONS.col}</span>;
  const glyph = { add: '+', mod: '~', del: '-', blocked: '!' }[status];
  if (!glyph) return <span className="tw-icon t-col">{ICONS.col}</span>;
  return <span className={`change-mark ${status === 'blocked' ? 'conflict' : status}`}>{glyph}</span>;
}

export function TreeBadges({ badge }) {
  if (!badge) return null;
  const badges = [];
  if (badge.add) badges.push(<span key="a" className="tw-badge add">+{badge.add}</span>);
  if (badge.mod) badges.push(<span key="m" className="tw-badge mod">~{badge.mod}</span>);
  if (badge.del) badges.push(<span key="d" className="tw-badge del">-{badge.del}</span>);
  if (badge.blocked) badges.push(<span key="b" className="tw-badge conflict">!{badge.blocked}</span>);
  return badges.length ? <span style={{ marginLeft: 'auto', display: 'flex', gap: 3 }}>{badges}</span> : null;
}

export function TreeNode({ node, depth, expanded, setExpanded, selected, onSelect, path }) {
  const id = path.join('/');
  const isOpen = expanded[id] ?? !!node.expanded;
  const hasChildren = node.children?.length > 0;
  let icon = null;
  let iconCls = '';
  switch (node.type) {
    case 'schema': icon = ICONS.schema; iconCls = 't-schema'; break;
    case 'group': icon = isOpen ? ICONS.group : ICONS.groupCollapsed; iconCls = 'muted'; break;
    case 'table': icon = ICONS.table; iconCls = 't-table'; break;
    case 'view': icon = ICONS.view; iconCls = 't-view'; break;
    case 'func': icon = ICONS.func; iconCls = 't-func'; break;
    case 'index': icon = ICONS.index; iconCls = 't-index'; break;
    case 'trigger': icon = ICONS.trigger; iconCls = 't-trigger'; break;
    case 'type': icon = ICONS.type; iconCls = 't-type'; break;
    case 'col': icon = null; iconCls = 't-col'; break;
    default: icon = '·';
  }

  const click = () => {
    if (hasChildren) setExpanded((current) => ({ ...current, [id]: !isOpen }));
    onSelect(node, path);
  };
  const isSelected = selected === id || node.delta_ids?.includes(selected);

  return (
    <>
      <button
        type="button"
        className={`tree-row indent-${depth} ${isSelected ? 'selected' : ''}`}
        aria-expanded={hasChildren ? isOpen : undefined}
        aria-current={isSelected ? 'true' : undefined}
        onClick={click}
      >
        <span className="tw-caret">{hasChildren ? (isOpen ? '▾' : '▸') : ''}</span>
        <StatusGlyph status={node.status} />
        {icon && <span className={`tw-icon ${iconCls}`}>{icon}</span>}
        <span className="tw-name" style={{
          color: node.status === 'del' ? 'var(--diff-del-fg)'
            : node.status === 'add' ? 'var(--diff-add-fg)'
              : node.type === 'group' ? 'var(--overlay2)'
                : 'var(--text)',
          textDecoration: node.status === 'del' ? 'line-through' : 'none',
        }}>{node.name}</span>
        {node.type === 'group' && node.children && (
          <span className="dim" style={{ marginLeft: 6, fontSize: 11 }}>{node.children.length}</span>
        )}
        <TreeBadges badge={node.badge} />
      </button>
      {isOpen && hasChildren && node.children.map((child, index) => (
        <TreeNode
          key={`${child.type}-${child.name}-${index}`}
          node={child}
          depth={depth + 1}
          expanded={expanded}
          setExpanded={setExpanded}
          selected={selected}
          onSelect={onSelect}
          path={[...path, child.name]}
        />
      ))}
    </>
  );
}

function countBadges(deltaIds, changesById) {
  const badge = { add: 0, mod: 0, del: 0, blocked: 0 };
  for (const id of deltaIds) {
    const change = changesById.get(id);
    if (!change) continue;
    if (change.op === 'create') badge.add += 1;
    else if (change.op === 'drop') badge.del += 1;
    else badge.mod += 1;
    if (change.risk === 'blocked') badge.blocked += 1;
  }
  return badge;
}

function comparisonTree(comparison) {
  if (!comparison) return [];
  const changesById = new Map((comparison.changes || []).map((change) => [change.delta_id, change]));
  return (comparison.tree || []).map((schema) => {
    const groups = (schema.groups || []).map((group) => {
      const objects = (group.objects || []).map((object) => ({
        name: object.name,
        type: object.kind === 'function' || object.kind === 'procedure' ? 'func'
          : object.kind === 'materialized_view' ? 'view'
            : object.kind === 'column' ? 'col' : object.kind,
        status: object.status,
        delta_ids: object.delta_ids || [],
        badge: countBadges(object.delta_ids || [], changesById),
        children: [],
      }));
      const deltaIds = objects.flatMap((object) => object.delta_ids);
      return {
        name: group.label,
        type: 'group',
        expanded: true,
        delta_ids: deltaIds,
        badge: countBadges(deltaIds, changesById),
        children: objects,
      };
    });
    const deltaIds = groups.flatMap((group) => group.delta_ids);
    return {
      name: schema.name,
      type: 'schema',
      status: schema.status,
      expanded: true,
      delta_ids: deltaIds,
      badge: countBadges(deltaIds, changesById),
      children: groups,
    };
  });
}

function filterTree(nodes, query, changesOnly) {
  return nodes.flatMap((node) => {
    const children = filterTree(node.children || [], query, changesOnly);
    const matches = !query || node.name.toLocaleLowerCase().includes(query);
    const hasChanges = node.status || node.delta_ids?.length || children.length;
    if ((changesOnly && !hasChanges) || (query && !matches && !children.length)) return [];
    return [{ ...node, children }];
  });
}

export function Sidebar({ comparison, onSelect, selected }) {
  const [expanded, setExpanded] = useState({});
  const [filter, setFilter] = useState('');
  const [showOnlyChanges, setShowOnlyChanges] = useState(true);
  const tree = comparisonTree(comparison);
  const visibleTree = filterTree(tree, filter.trim().toLocaleLowerCase(), showOnlyChanges);
  const counts = comparison?.counts;
  const changes = comparison?.changes || [];

  return (
    <div className="sidebar">
      <div className="sb-header">
        <span>Schema Explorer</span>
      </div>
      <div className="sb-search">
        <span className="dim">/</span>
        <input
          id="sidebar-filter"
          aria-label="Filter schema objects"
          placeholder="filter…"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
      </div>
      <div style={{
        padding: '4px 10px',
        borderBottom: '1px solid var(--surface0)',
        fontSize: 11,
        display: 'flex',
        gap: 10,
        color: 'var(--overlay1)',
      }}>
        <label className={`toggle ${showOnlyChanges ? 'on' : ''}`} onClick={() => setShowOnlyChanges((value) => !value)}>
          <span className="sw" />changes only
        </label>
        {counts && <span className="dim" style={{ marginLeft: 'auto' }}>
          <span className="ok">+{counts.added}</span> · <span className="warn">~{counts.modified}</span> ·
          {' '}<span className="err">-{counts.dropped}</span> · <span style={{ color: 'var(--peach)' }}>!{counts.blocked} blocked</span>
        </span>}
      </div>
      <div className="tree">
        {!comparison ? 'Test connections to load objects' : visibleTree.map((node, index) => (
          <TreeNode
            key={`${node.name}-${index}`}
            node={node}
            depth={1}
            expanded={expanded}
            setExpanded={setExpanded}
            selected={selected}
            onSelect={onSelect}
            path={[node.name]}
          />
        ))}
      </div>
      <div style={{
        padding: '6px 10px',
        borderTop: '1px solid var(--surface0)',
        fontSize: 11,
        color: 'var(--overlay1)',
        display: 'flex',
        flexDirection: 'column',
        gap: 2,
      }}>
        <div>legend: <span className="ok">+</span> add · <span className="warn">~</span> mod · <span className="err">-</span> del</div>
        {comparison && <div className="dim">{changes.length} changes across {tree.length} schemas</div>}
      </div>
    </div>
  );
}

export function Statusbar({ mode, view, selected, counts }) {
  const changeCount = counts
    ? counts.added + counts.modified + counts.dropped
    : null;
  return (
    <div className="statusbar">
      <span className="seg pill">{mode.toUpperCase()}</span>
      <span className="seg">pgschemadiff/<span style={{ opacity: 0.85 }}>{view}</span></span>
      <span className="seg">{selected || '—'}</span>
      {counts?.blocked > 0 && <span className="seg pill" style={{ background: 'rgba(0,0,0,0.25)', color: '#fff' }}>
        ⚠ {counts.blocked} blocked
      </span>}
      <span className="seg r">
        <span className="pill">{changeCount ?? '—'} changes</span>
      </span>
    </div>
  );
}

export function Cmdbar({ mode, onCommand, hint }) {
  const [value, setValue] = useState('');
  const inputRef = useRef(null);

  useEffect(() => {
    if (mode === 'command') inputRef.current?.focus();
  }, [mode]);

  const submit = (event) => {
    if (event.key === 'Enter') {
      onCommand(value);
      setValue('');
    } else if (event.key === 'Escape') {
      setValue('');
      onCommand('__escape');
    }
  };

  if (mode === 'command') {
    return (
      <div className="cmdbar">
        <span className="prompt">:</span>
        <input
          ref={inputRef}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={submit}
          autoFocus
          placeholder="diff users · apply · set bg=latte · history · q"
        />
        <span className="dim">↵ run · esc cancel</span>
      </div>
    );
  }

  return (
    <div className="cmdbar">
      <span className="hint"><span className="key">:</span> command</span>
      <span className="sep">│</span>
      <span className="hint"><span className="key">?</span> help</span>
      <span className="sep">│</span>
      <span className="hint"><span className="key">gc</span> conn</span>
      <span className="hint"><span className="key">go</span> overview</span>
      <span className="hint"><span className="key">gd</span> diff</span>
      <span className="hint"><span className="key">gm</span> migration</span>
      <span className="hint"><span className="key">ga</span> apply</span>
      <span className="hint"><span className="key">gh</span> history</span>
      <span className="hint"><span className="key">gs</span> settings</span>
      <span className="sep">│</span>
      <span className="hint"><span className="key">gT</span> theme</span>
      <span style={{ marginLeft: 'auto' }} className="dim">{hint}</span>
    </div>
  );
}
