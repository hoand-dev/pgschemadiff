export function SettingsView({ settings, selected, configPath, theme, onTheme }) {
  const rows = [
    ['Theme', <button type="button" className="btn" onClick={() => onTheme(theme === 'mocha' ? 'latte' : 'mocha')}>{theme} · toggle</button>],
    ['Diff mode', 'side'],
    ['Lock timeout', `${settings?.lock_timeout_ms_default ?? '—'} ms`],
    ['Statement timeout', `${settings?.statement_timeout_ms_default ?? '—'} ms`],
    ['Profile config', configPath || settings?.config_path || '—'],
    ['Selected profile', selected ? `${selected.name}: ${selected.source.display} → ${selected.target.display}` : '—'],
  ];
  return <div style={{ padding: 16 }}><div className="section-h"><h2>Settings</h2></div><div className="panel"><table className="tui-table"><tbody>{rows.map(([label, value]) => <tr key={label}><th>{label}</th><td>{value}</td></tr>)}</tbody></table></div></div>;
}
