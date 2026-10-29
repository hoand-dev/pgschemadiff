import { useEffect, useId, useRef, useState } from 'react';

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function Modal({ title, onClose, children, footer, width = 640 }) {
  const dialogRef = useRef(null);
  const titleId = useId();

  useEffect(() => {
    const previousFocus = document.activeElement;
    const dialog = dialogRef.current;
    const focusable = dialog.querySelectorAll(FOCUSABLE);
    (focusable[0] || dialog).focus();
    return () => previousFocus?.focus();
  }, []);

  const handleKeyDown = (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key !== 'Tab') return;

    const dialog = dialogRef.current;
    const focusable = dialog.querySelectorAll(FOCUSABLE);
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (!first) {
      event.preventDefault();
      dialog.focus();
    } else if (event.shiftKey && (event.target === first || event.target === dialog)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (event.target === last || event.target === dialog)) {
      event.preventDefault();
      first.focus();
    }
  };

  return (
    <div className="modal-bg" onClick={onClose}>
      <div
        ref={dialogRef}
        className="modal"
        style={{ width }}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={handleKeyDown}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="modal-head">
          <span className="title" id={titleId}>{title}</span>
          <button
            type="button"
            className="x"
            style={{ background: 'transparent', border: 0, color: 'inherit', font: 'inherit', padding: 0 }}
            onClick={onClose}
          >[esc]</button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function HelpModal({ onClose }) {
  const groups = [
    {
      title: 'Views',
      rows: [
        ['gc', 'Connection'],
        ['go', 'Overview'],
        ['gd', 'Diff detail'],
        ['gm', 'Migration script'],
        ['ga', 'Apply migration'],
        ['gh', 'History'],
        ['gs', 'Settings'],
      ],
    },
    {
      title: 'Actions',
      rows: [
        [':', 'command bar'],
        ['?', 'keyboard help'],
        ['Esc', 'close help / cancel command'],
        ['gT', 'cycle theme'],
        ['q', 'show quit hint'],
      ],
    },
    {
      title: 'Commands (:)',
      rows: [
        [':diff <name>', 'show diff for object'],
        [':apply', 'open apply view'],
        [':set bg=mocha|latte', 'theme'],
        [':overview', 'open overview'],
        [':migration', 'open migration view'],
        [':history', 'open history'],
        [':settings', 'open settings'],
        [':connection', 'open connection'],
      ],
    },
  ];

  return (
    <Modal title="Keyboard help — pgschemadiff" onClose={onClose} width={760}>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 18 }}>
        {groups.map((group, index) => (
          <div key={index}>
            <div className="muted" style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: 0.8, marginBottom: 6 }}>{group.title}</div>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <tbody>
                {group.rows.map((row, rowIndex) => (
                  <tr key={rowIndex}>
                    <td style={{ padding: '3px 0', width: '38%' }}><kbd>{row[0]}</kbd></td>
                    <td style={{ padding: '3px 0', color: 'var(--subtext1)' }}>{row[1]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </Modal>
  );
}

export function ConfirmApplyModal({ bundle, target, onConfirm, onClose }) {
  const [approved, setApproved] = useState(false);
  const hasDestructive = Boolean(bundle?.has_destructive);
  const hasBlocked = Boolean(bundle?.has_blocked);
  const disabled = hasBlocked || (hasDestructive && !approved);
  const targetName = `${target?.host || '—'}/${target?.database || '—'}`;

  return (
    <Modal
      title="Confirm apply"
      onClose={onClose}
      footer={(
        <>
          <button type="button" className="btn" onClick={onClose}>cancel</button>
          <button type="button" className="btn danger" disabled={disabled} onClick={() => onConfirm(approved)}>
            apply migration
          </button>
        </>
      )}
    >
      <div className="field">
        <label>Target database</label>
        <div>{targetName}</div>
      </div>
      <div className="field">
        <label>Units</label>
        <div>{bundle?.units?.length ?? 0}</div>
      </div>
      <div className="field">
        <label>Overall risk</label>
        <div>{bundle?.overall_max_risk || '—'}</div>
      </div>
      {hasDestructive && <label className="toggle">
        <input
          type="checkbox"
          checked={approved}
          onChange={(event) => setApproved(event.target.checked)}
        />
        approve destructive changes
      </label>}
      {hasBlocked && <div className="note err">Bundle contains blocked units and cannot be applied.</div>}
    </Modal>
  );
}
