import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertCircle, CheckCircle2, ChevronDown, GitMerge, LoaderCircle, X } from 'lucide-react';
import { displayValue, fieldLabels, valueText } from './format';
import type { Observation, Property, PropertyDetail, Value } from './types';

const previewLimit = 6;

type PreviewPosition = { left: number; width: number; top?: number; bottom?: number; maxHeight: number };

export function RecordBadge({ property, onCompare }: { property: Property; onCompare: () => void }) {
  const previewId = useId();
  const [position, setPosition] = useState<PreviewPosition | null>(null);
  const records = property.record_refs;

  function showPreview(anchor: HTMLButtonElement) {
    if (records.length <= 1) return;
    const rect = anchor.getBoundingClientRect();
    const width = Math.min(350, window.innerWidth - 24);
    const above = rect.top - 12;
    const below = window.innerHeight - rect.bottom - 12;
    const desiredHeight = 90 + Math.min(records.length, previewLimit) * 48;
    const placeBelow = below >= desiredHeight || below >= above;
    setPosition({
      left: Math.max(12, Math.min(rect.left, window.innerWidth - width - 12)),
      width,
      ...(placeBelow ? { top: rect.bottom + 7 } : { bottom: window.innerHeight - rect.top + 7 }),
      maxHeight: Math.max(90, (placeBelow ? below : above) - 7),
    });
  }

  useEffect(() => {
    if (!position) return;
    const dismiss = () => setPosition(null);
    window.addEventListener('scroll', dismiss, true);
    window.addEventListener('resize', dismiss);
    return () => {
      window.removeEventListener('scroll', dismiss, true);
      window.removeEventListener('resize', dismiss);
    };
  }, [position]);

  return <>
    <button
      className={`record-pill ${property.observation_count > 1 ? 'multiple' : ''}`}
      aria-label={`Compare ${property.observation_count} source record${property.observation_count === 1 ? '' : 's'} for ${property.values.address}`}
      aria-describedby={position ? previewId : undefined}
      onMouseEnter={event => showPreview(event.currentTarget)}
      onMouseLeave={() => setPosition(null)}
      onFocus={event => showPreview(event.currentTarget)}
      onBlur={() => setPosition(null)}
      onClick={event => { event.stopPropagation(); setPosition(null); onCompare(); }}
    >
      {property.observation_count > 1 && <GitMerge size={13} />}{property.observation_count}
    </button>
    {position && createPortal(<div id={previewId} role="tooltip" className="match-preview" style={position}>
      <div className="match-preview-heading"><GitMerge size={16} /><strong>{records.length} records matched</strong></div>
      <div className="match-preview-identity">Normalized address · {property.values.address}, {property.values.city}, {property.values.state}</div>
      <ul>{records.slice(0, previewLimit).map(record => <li key={record.observation_id}>
        <span><b>{record.record_id || `Row ${record.observation_id}`}</b><span className="match-preview-source">{record.source}</span></span>
        <span className="match-preview-address">{record.address}, {record.city}, {record.state}</span>
      </li>)}</ul>
      <div className="match-preview-footer">{records.length > previewLimit ? `+${records.length - previewLimit} more · ` : ''}Click to compare all source records</div>
    </div>, document.body)}
  </>;
}

export function SourceRecord({ observation }: { observation: Observation }) {
  return <details className="source-record">
    <summary><div><strong>{observation.source}</strong><p className="muted small">{observation.raw.record_id || observation.raw.id || `Row ${observation.id}`} · Import #{observation.batch_id}</p></div><ChevronDown size={17} /></summary>
    <div className="raw-grid">{Object.entries(observation.raw).map(([field, value]) => <div key={field}><span>{fieldLabels[field] || field}</span><b>{displayValue(value)}</b></div>)}</div>
    {observation.issues.map((tag, index) => <p className={`tag-message ${tag.severity}`} key={index}>{tag.severity === 'review' ? <AlertCircle size={14} /> : <CheckCircle2 size={14} />}<span>{tag.message}{tag.code === 'normalized' && ` ${displayValue(tag.before)} → ${displayValue(tag.after)}`}</span></p>)}
  </details>;
}

function differsFromCanonical(observation: Observation, field: string, canonical: Value): boolean {
  if (field === 'listed_date' || !Object.hasOwn(observation.raw, field)) return false;
  return (observation.values[field] ?? null) !== canonical || observation.issues.some(issue => issue.field === field && issue.severity === 'review');
}

function ReportedValue({ observation, field, canonical, selecting, selected, busy, onSelect }: { observation: Observation; field: string; canonical: Value; selecting: boolean; selected: boolean; busy: boolean; onSelect: () => void }) {
  const supplied = Object.hasOwn(observation.raw, field);
  const raw = observation.raw[field];
  const normalized = observation.values[field] ?? null;
  const difference = differsFromCanonical(observation, field, canonical);
  const rawIssue = observation.issues.find(issue => issue.field === field && issue.severity === 'review');
  const label = !supplied ? 'Not supplied' : raw === null || raw === '' ? 'Missing' : displayValue(raw);
  const issueText = rawIssue ? rawIssue.code.replaceAll('_', ' ') : 'Different value';
  return <td className={`${difference ? 'comparison-different' : ''} ${!supplied || normalized === null ? 'comparison-unknown' : ''} ${selected ? 'comparison-source-selected' : ''}`} title={rawIssue?.message}>
    <span>{label}</span>
    {supplied && raw !== null && raw !== '' && String(normalized) !== String(raw) && normalized !== null && <small>Normalized: {valueText(field, normalized)}</small>}
    {difference && issueText.toLowerCase() !== label.toLowerCase() && <small className="comparison-difference-label">{issueText}</small>}
    {selecting && supplied && normalized !== null && <button className={`source-pick ${selected ? 'selected' : ''}`} aria-pressed={selected} aria-label={`${selected ? 'Remove' : 'Use'} ${fieldLabels[field] || field} from ${observation.raw.record_id || observation.raw.id || `row ${observation.id}`}`} disabled={busy} onClick={onSelect}>{selected && <CheckCircle2 size={13} />}{selected ? 'Selected' : 'Use value'}</button>}
  </td>;
}

export function SourceComparison({ property, error, busy, onClose, onReview, onApply }: { property: PropertyDetail | null; error: string; busy: boolean; onClose: () => void; onReview: () => void; onApply: (selections: Record<string, number>, note: string) => Promise<boolean> }) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [differencesOnly, setDifferencesOnly] = useState(false);
  const [selecting, setSelecting] = useState(false);
  const [selections, setSelections] = useState<Record<string, number>>({});
  const [note, setNote] = useState('');
  const [saved, setSaved] = useState(0);

  useEffect(() => {
    const dialog = dialogRef.current;
    const previous = document.body.style.overflow;
    if (dialog && !dialog.open) dialog.showModal();
    document.body.style.overflow = 'hidden';
    return () => {
      if (dialog?.open) dialog.close();
      document.body.style.overflow = previous;
    };
  }, []);

  const fields = property ? Object.keys(property.values).filter(field => !differencesOnly || field in selections || property.tags.some(tag => tag.field === field && tag.severity === 'review') || property.observations.some(record => differsFromCanonical(record, field, property.values[field] ?? null))) : [];
  const selectedCount = Object.keys(selections).length;

  function toggleSelecting() {
    setSelecting(!selecting);
    setSelections({});
    setNote('');
    setSaved(0);
    if (!selecting) setDifferencesOnly(true);
  }

  function choose(field: string, observationId: number) {
    setSelections(previous => {
      const next = { ...previous };
      if (next[field] === observationId) delete next[field];
      else next[field] = observationId;
      return next;
    });
  }

  async function apply() {
    if (await onApply(selections, note)) {
      setSaved(selectedCount);
      setSelections({});
      setNote('');
      setSelecting(false);
    }
  }

  return <dialog ref={dialogRef} aria-labelledby={titleId} className="comparison-modal" onCancel={event => { event.preventDefault(); if (!busy) onClose(); }} onClick={event => { if (!busy && event.target === event.currentTarget) onClose(); }}>
    <header className="comparison-header">
      <div>
        <h2 id={titleId}>Source records</h2>
        {property && <p>{property.values.address}, {property.values.city}, {property.values.state} · {property.observation_count} matched record{property.observation_count === 1 ? '' : 's'}</p>}
      </div>
      <button className="icon-button" aria-label="Close source comparison" onClick={onClose} disabled={busy} autoFocus><X size={22} /></button>
    </header>
    {!property ? <div className="empty">{error ? <div className="error" role="alert">{error}</div> : <><LoaderCircle size={25} className="spin" /><p>Loading source records…</p></>}</div> : <>
      <div className="comparison-body">
        {error && <div className="error banner" role="alert">{error}</div>}
        {saved > 0 && <div className="success banner" role="status"><CheckCircle2 size={18} /> {saved} source value{saved === 1 ? '' : 's'} saved and property approved.</div>}
        <div className="comparison-toolbar">
          <p className="small muted">{selecting ? 'Choose a usable source value for each field you want to override. Review the canonical preview before saving.' : 'Matched by normalized address, city and state. Compare the original values with the canonical property.'}</p>
          <div className="comparison-toolbar-actions"><label className="check-label"><input type="checkbox" checked={differencesOnly} onChange={event => setDifferencesOnly(event.target.checked)} /> Differences only</label><button className="button secondary small-button" disabled={busy} onClick={toggleSelecting}>{selecting ? 'Cancel selection' : 'Select source values'}</button></div>
        </div>
        {fields.length ? <div className="comparison-scroll"><table className="comparison-table">
          <thead><tr><th scope="col" className="comparison-field">Field</th><th scope="col" className="comparison-canonical">{selecting ? 'Canonical preview' : 'Canonical'}<small>{selecting ? 'Selected changes' : 'Current selected value'}</small></th>{property.observations.map(record => <th scope="col" key={record.id}><span>{record.source}</span><small>{record.raw.record_id || record.raw.id || `Row ${record.id}`} · Import #{record.batch_id}</small></th>)}</tr></thead>
          <tbody>{fields.map(field => {
            const selectedRecord = property.observations.find(record => record.id === selections[field]);
            const override = property.overrides[field];
            return <tr key={field}>
            <th scope="row" className="comparison-field">{fieldLabels[field] || field}{property.tags.some(tag => tag.field === field && tag.severity === 'review') && <small className="comparison-review-label">Review issue</small>}</th>
            <td className={`comparison-canonical ${selectedRecord ? 'comparison-preview-value' : ''}`}>
              {valueText(field, selectedRecord ? selectedRecord.values[field] : property.values[field])}
              {selectedRecord ? <><small>Current: {valueText(field, property.values[field])}</small><small>From {selectedRecord.raw.record_id || selectedRecord.raw.id || `row ${selectedRecord.id}`}</small></> : override?.source_record_id && <small>Reviewed source: {override.source_record_id}</small>}
            </td>
            {property.observations.map(record => <ReportedValue key={record.id} observation={record} field={field} canonical={property.values[field] ?? null} selecting={selecting && field in property.evidence} selected={record.id === selections[field]} busy={busy} onSelect={() => choose(field, record.id)} />)}
          </tr>})}</tbody>
        </table></div> : <div className="comparison-empty"><CheckCircle2 size={20} /><span>No review differences in the supplied values.</span></div>}
        <details className="comparison-originals"><summary>Original source records <ChevronDown size={17} /></summary>{property.observations.map(record => <SourceRecord key={record.id} observation={record} />)}</details>
      </div>
      <footer className="comparison-footer">{selecting ? <><label className="comparison-note"><span>Review note (optional)</span><input value={note} maxLength={1000} disabled={busy} onChange={event => setNote(event.target.value)} placeholder="Explain the source choices" /></label><div className="comparison-save-actions"><span className="muted small">{selectedCount} field{selectedCount === 1 ? '' : 's'} selected · Save and approve this property</span><button className="button primary" disabled={busy || selectedCount === 0} onClick={apply}>{busy ? <LoaderCircle size={16} className="spin" /> : <CheckCircle2 size={16} />} Save & approve</button></div></> : <><span className="muted small">Highlighted cells differ from the selected value or require validation. Listing dates describe source-specific events.</span><button className="button primary" onClick={onReview}>Review property</button></>}</footer>
    </>}
  </dialog>;
}
