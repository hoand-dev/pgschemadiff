import { useState } from 'react';
import { Modal } from '../modals.jsx';

const CONNECTION_FIELDS = ['host', 'port', 'database', 'user', 'password'];

function lines(value) {
  return Array.isArray(value) ? value.join('\n') : '';
}

function errorsByField(errors) {
  if (!Array.isArray(errors)) return errors || {};
  return Object.fromEntries(errors.filter((item) => item.loc && item.loc !== 'body').map((item) => [item.loc, item.msg]));
}

export function ProfileModal({ profile, fieldErrors = {}, busy = false, onSave, onClose }) {
  fieldErrors = errorsByField(fieldErrors);
  const [values, setValues] = useState(() => ({
    name: profile?.name || '',
    mode: profile?.mode || 'schema-only',
    schemas: lines(profile?.schemas?.length ? profile.schemas : ['public']),
    ignore_patterns: lines(profile?.ignore_patterns),
    source: { host: '', port: 5432, database: '', user: '', ...profile?.source, password: '' },
    target: { host: '', port: 5432, database: '', user: '', ...profile?.target, password: '' },
    clear_source_password: false,
    clear_target_password: false,
  }));
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const close = () => { if (!busy && !saving) onClose(); };
  const setField = (name, value) => setValues((current) => ({ ...current, [name]: value }));
  const setConnection = (role, name, value) => setValues((current) => ({
    ...current, [role]: { ...current[role], [name]: value },
  }));
  const parseLines = (value) => value.split('\n').map((item) => item.trim()).filter(Boolean);
  const save = async (event) => {
    event.preventDefault();
    if (saving || busy) return;
    setSaving(true);
    setError('');
    const payload = {
      name: values.name.trim(), mode: values.mode,
      schemas: parseLines(values.schemas), ignore_patterns: parseLines(values.ignore_patterns),
      source: { ...values.source, port: Number(values.source.port), clear_password: values.clear_source_password },
      target: { ...values.target, port: Number(values.target.port), clear_password: values.clear_target_password },
    };
    try {
      const result = await onSave(payload);
      if (result?.ok === true) onClose();
      else setError(result?.error || 'Could not save profile.');
    } catch (failure) {
      setError(failure?.message || 'Could not save profile.');
    } finally {
      setSaving(false);
    }
  };
  const field = (label, name, value, update, type = 'text', attrs = {}) => {
    const id = `profile-${name.replaceAll('.', '-')}`;
    const message = fieldErrors[name];
    return <div className="field" key={name}>
      <label htmlFor={id}>{label}</label>
      <input id={id} type={type} value={value ?? ''} onChange={(event) => update(event.target.value)}
        aria-invalid={message ? 'true' : undefined} aria-describedby={message ? `${id}-error` : undefined} {...attrs} />
      {message && <div className="note err" id={`${id}-error`}>{message}</div>}
    </div>;
  };
  const connection = (role) => <section className="profile-connection" aria-labelledby={`profile-${role}-heading`}>
    <h3 id={`profile-${role}-heading`}>{role === 'source' ? 'Source' : 'Target'}</h3>
    {CONNECTION_FIELDS.map((name) => {
      const path = `${role}.${name}`;
      const label = `${role} ${name}`;
      if (name === 'password') return <div className="field" key={path}>
        <label htmlFor={`profile-${path.replaceAll('.', '-')}`}>{label}</label>
        {fieldErrors[path] && <div className="note err" id={`profile-${path.replaceAll('.', '-')}-error`}>{fieldErrors[path]}</div>}
        <input id={`profile-${path.replaceAll('.', '-')}`} type="password" autoComplete="new-password" value={values[role].password} placeholder="Leave blank to keep current password"
          aria-invalid={fieldErrors[path] ? 'true' : undefined} aria-describedby={fieldErrors[path] ? `profile-${path.replaceAll('.', '-')}-error` : undefined}
          onChange={(event) => setConnection(role, name, event.target.value)} />
        {profile && <label className="toggle"><input type="checkbox" checked={values[`clear_${role}_password`]} onChange={(event) => setField(`clear_${role}_password`, event.target.checked)} />Clear {role} password</label>}
      </div>;
      return field(label, path, values[role][name], (value) => setConnection(role, name, value), name === 'port' ? 'number' : 'text', name === 'port' ? { min: 1, max: 65535, step: 1 } : {});
    })}
  </section>;

  const currentMode = profile?.mode;
  return <Modal title={profile ? `Edit profile — ${profile.name}` : 'Add profile'} onClose={close} width="min(760px, calc(100vw - 32px))"
    footer={<><button type="button" className="btn" disabled={busy || saving} onClick={close}>cancel</button><button type="submit" form="profile-form" className="btn primary" disabled={busy || saving}>{saving ? 'saving…' : 'save profile'}</button></>}>
    <form id="profile-form" onSubmit={save}>
      <div className="profile-form-grid">
        {field('Profile name', 'name', values.name, (value) => setField('name', value))}
        <div className="field"><label htmlFor="profile-mode">Mode</label>{fieldErrors.mode && <div className="note err" id="profile-mode-error">{fieldErrors.mode}</div>}<select id="profile-mode" value={values.mode} aria-invalid={fieldErrors.mode ? 'true' : undefined} aria-describedby={fieldErrors.mode ? 'profile-mode-error' : undefined} onChange={(event) => setField('mode', event.target.value)}>
          {currentMode && currentMode !== 'schema-only' && <option value={currentMode}>{currentMode} (unsupported)</option>}
          <option value="schema-only">schema-only</option>
        </select>{currentMode && currentMode !== 'schema-only' && values.mode !== 'schema-only' && <div className="note warn">Select schema-only to save.</div>}</div>
      </div>
      <div className="profile-connection-grid">{connection('source')}{connection('target')}</div>
      <div className="profile-form-grid">
        <div className="field"><label htmlFor="profile-schemas">Included schemas</label>{fieldErrors.schemas && <div className="note err" id="profile-schemas-error">{fieldErrors.schemas}</div>}<textarea id="profile-schemas" value={values.schemas} aria-invalid={fieldErrors.schemas ? 'true' : undefined} aria-describedby={fieldErrors.schemas ? 'profile-schemas-error' : undefined} onChange={(event) => setField('schemas', event.target.value)} /></div>
        <div className="field"><label htmlFor="profile-ignore_patterns">Ignored object patterns</label>{fieldErrors.ignore_patterns && <div className="note err" id="profile-ignore_patterns-error">{fieldErrors.ignore_patterns}</div>}<textarea id="profile-ignore_patterns" value={values.ignore_patterns} aria-invalid={fieldErrors.ignore_patterns ? 'true' : undefined} aria-describedby={fieldErrors.ignore_patterns ? 'profile-ignore_patterns-error' : undefined} onChange={(event) => setField('ignore_patterns', event.target.value)} /></div>
      </div>
      {error && <div className="note err" role="alert">{error}</div>}
    </form>
  </Modal>;
}
