import { useState } from 'react';
import { Modal } from '../modals.jsx';
import { ProfileModal } from './profile-modal.jsx';

function ConnectionCard({ role, profile, connection, status }) {
  const accent = role === 'source' ? 'var(--blue)' : 'var(--peach)';

  return (
    <div className="panel" style={{ borderColor: 'var(--surface0)' }}>
      <div className="panel-title">
        <span style={{ color: accent }}>● {role.toUpperCase()}</span>
        <span className="accent">{profile.name}</span>
      </div>
      <div style={{ padding: 12, display: 'flex', flexDirection: 'column', gap: 6, fontSize: 12.5 }}>
        <ConnectionRow label="connection" value={connection.display} accent={accent} />
        <ConnectionRow label="host" value={connection.host} />
        <ConnectionRow label="database" value={connection.database} />
        <ConnectionRow label="schemas" value={profile.schemas.join(', ')} />
        <ConnectionRow label="user" value={connection.user} />
        {status && (
          <span
            className={`chip ${status === 'ok' ? '' : 'del'}`}
            style={status === 'ok' ? { background: 'rgba(166,227,161,0.12)', color: 'var(--green)' } : {}}
          >
            ● {status === 'ok' ? 'online' : 'failed'}
          </span>
        )}
      </div>
    </div>
  );
}

function ConnectionRow({ label, value, accent }) {
  return (
    <div style={{ display: 'flex', gap: 8, alignItems: 'baseline' }}>
      <span className="muted" style={{ width: 86, fontSize: 11, letterSpacing: 0.4, textTransform: 'uppercase' }}>{label}</span>
      <span style={{ color: accent || 'var(--text)', wordBreak: 'break-all', flex: 1 }}>{value}</span>
    </div>
  );
}

export function ConnectionView({ selected, profiles = [], configPath, busy = {}, onTest, onCompare, onSelectProfile, onCreateProfile, onUpdateProfile, onDeleteProfile, applyBusy = false }) {
  const [testResult, setTestResult] = useState(null);
  const [editing, setEditing] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const [deleteError, setDeleteError] = useState('');
  const [fieldErrors, setFieldErrors] = useState({});
  const mutationBusy = Boolean(busy.profileMutation || applyBusy);
  const options = selected ? [
    ['Include schemas', selected.schemas.join(', ')],
    ['Mode', selected.mode],
    ['Ignore patterns', selected.ignore_patterns.length ? selected.ignore_patterns.join(', ') : 'none'],
  ] : [];

  const testBoth = async () => {
    setTestResult(null);
    const result = await onTest();
    if (result) setTestResult(result);
  };

  return (
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="section-h">
        <h2>Connections</h2>
        <span className="crumb">pgschemadiff <span className="sep">›</span> connection</span>
        <div className="right">
          <button type="button" className="btn" disabled={!selected || busy.testProfile} onClick={testBoth}>
            <span className="kb">^t</span>{busy.testProfile ? 'testing…' : 'test both'}
          </button>
          <button type="button" className="btn primary" disabled={!selected || busy.compare} onClick={onCompare}>
            {busy.compare ? 'comparing…' : 'compare'}
          </button>
        </div>
      </div>

      {selected ? (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 30px minmax(0, 1fr)', gap: 10, alignItems: 'stretch' }}>
          <ConnectionCard role="source" profile={selected} connection={selected.source} status={testResult?.source} />
          <div aria-hidden="true" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 22, color: 'var(--overlay2)' }}>→</div>
          <ConnectionCard role="target" profile={selected} connection={selected.target} status={testResult?.target} />
        </div>
      ) : (
        <div className="note">Select a profile to view connection details.</div>
      )}

      {selected && (
        <div className="panel">
          <div className="panel-title"><span>Compare options</span><span className="dim" style={{ fontSize: 11 }}>read-only</span></div>
          <div style={{ padding: 12, display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 10 }}>
            {options.map(([label, value]) => (
              <div key={label} className="field" style={{ marginBottom: 0 }}>
                <span style={{ color: 'var(--overlay1)', fontSize: 11, letterSpacing: 0.6, textTransform: 'uppercase' }}>{label}</span>
                <div style={{ background: 'var(--crust)', border: '1px solid var(--surface1)', borderRadius: 2, padding: '4px 8px', fontSize: 12, color: 'var(--text)' }}>
                  {value}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="panel">
        <div className="panel-title"><span>Saved profiles</span><span className="dim" style={{ fontSize: 11 }}>{configPath}</span><button type="button" className="btn" aria-label="Add profile" disabled={mutationBusy} onClick={() => { setFieldErrors({}); setEditing({ profile: null }); }}>Add profile</button></div>
        <table className="tui-table">
          <thead><tr><th>Name</th><th>Source → Target</th><th>Actions</th></tr></thead>
          <tbody>
            {profiles.map((profile, index) => {
              const current = profile.name === selected?.name;
              return (
                <tr key={`${profile.name}-${index}`} className={current ? 'sel' : ''}>
                  <td className={current ? 'accent' : ''}>{profile.name}</td>
                  <td>{profile.source.database} → {profile.target.database}</td>
                  <td>
                    <button
                      type="button"
                      className="chip profile-switch"
                      disabled={current || busy.profile || mutationBusy}
                      onClick={() => onSelectProfile(profile.name)}
                    >
                      switch
                    </button>{' '}
                    <button type="button" className="btn" aria-label={`Edit ${profile.name}`} disabled={mutationBusy} onClick={() => { setFieldErrors({}); setEditing({ profile }); }}>Edit</button>{' '}
                    <button type="button" className="btn danger" aria-label={`Delete ${profile.name}`} disabled={mutationBusy} onClick={() => { setDeleteError(''); setDeleting(profile.name); }}>Delete</button>{' '}
                  </td>
                </tr>
              );
            })}
            {!profiles.length && <tr><td colSpan="3" className="muted">No profiles available.</td></tr>}
          </tbody>
        </table>
      </div>
      {editing && <ProfileModal
        profile={editing.profile} fieldErrors={fieldErrors} busy={mutationBusy}
        onClose={() => { if (!mutationBusy) setEditing(null); }}
        onSave={async (payload) => {
          setFieldErrors({});
          const result = editing.profile
            ? await onUpdateProfile(editing.profile.name, payload)
            : await onCreateProfile(payload);
          if (result?.fieldErrors) setFieldErrors(result.fieldErrors);
          return result;
        }}
      />}
      {deleting && <Modal title="Delete profile" onClose={() => { if (!mutationBusy) setDeleting(null); }}
        footer={<><button type="button" className="btn" disabled={mutationBusy} onClick={() => setDeleting(null)}>cancel</button><button type="button" className="btn danger" disabled={mutationBusy} onClick={async () => { const result = await onDeleteProfile(deleting); if (result?.ok) setDeleting(null); else setDeleteError(result?.error || 'Could not delete profile.'); }}>delete profile</button></>}>
        <p>Delete profile <strong>{deleting}</strong>? This cannot be undone.</p>
        {deleteError && <p className="note err" role="alert">{deleteError}</p>}
      </Modal>}
    </div>
  );
}
