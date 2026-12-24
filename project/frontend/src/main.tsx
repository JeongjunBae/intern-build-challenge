import { StrictMode, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AlertCircle, ArrowDownToLine, ArrowLeft, ArrowRight, ArrowUp, Building2, Check, CheckCircle2, ChevronDown, ChevronLeft, ChevronRight, ClipboardList, Database, FileUp, GitMerge, Layers3, LoaderCircle, Search, UploadCloud, X } from 'lucide-react';
import type { Dashboard, Evidence, ImportReport, Observation, Property, PropertyDetail, ReviewStatus, RollbackImpact, Tag, Value } from './types';
import { displayValue, fieldLabels, numberFormat, valueText } from './format';
import { RecordBadge, SourceComparison, SourceRecord } from './source-records';
import { RulesDraft } from './rules-draft';
import { PossibleDuplicates } from './possible-duplicates';
import { request } from './api';
import './style.css';

const issueLabels: Record<string, string> = { missing: 'Missing values', invalid: 'Invalid values', invalid_identity: 'Unusable identities', normalized: 'Formatting issues', duplicate: 'Duplicate observations', conflict: 'Conflicting fields', tie: 'Tied votes', suspicious: 'Suspicious values', ambiguous_date: 'Ambiguous dates', inferred: 'Values recovered', reviewer_override: 'Reviewer override' };
const reviewIssueStyles: Record<string, { label: string; tone: string; priority: number }> = {
  invalid: { label: 'Invalid', tone: 'critical', priority: 0 },
  invalid_identity: { label: 'Invalid identity', tone: 'critical', priority: 0 },
  missing: { label: 'Missing', tone: 'missing', priority: 1 },
  suspicious: { label: 'Suspicious', tone: 'suspicious', priority: 2 },
  conflict: { label: 'Conflict', tone: 'conflict', priority: 3 },
  tie: { label: 'Tied vote', tone: 'ambiguity', priority: 4 },
  ambiguous_date: { label: 'Ambiguous', tone: 'ambiguity', priority: 4 },
  review_reopened: { label: 'Review reopened', tone: 'ambiguity', priority: 4 },
};
const statusLabels: Record<ReviewStatus, string> = { ready: 'Ready', needs_review: 'Needs review', approved: 'Approved', rejected: 'Rejected' };
function timeText(value: string): string {
  const normalized = /Z$|[+-]\d{2}:\d{2}$/.test(value) ? value : `${value}Z`;
  return new Intl.DateTimeFormat('en-US', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(normalized));
}

function submitReview(property: PropertyDetail, action: 'approve' | 'reject' | 'edit', edits: Record<string, string>, note: string, sourceSelections: Record<string, number> = {}) {
  return request<PropertyDetail>(`/properties/${property.id}/review`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, version: property.version, edits, note, source_selections: sourceSelections }),
  });
}

function StatusBadge({ status }: { status: ReviewStatus }) {
  return <span className={`status ${status}`}><i />{statusLabels[status]}</span>;
}

function Report({ report, expanded = false, onQuarantine, onRollback, onArchive }: { report: ImportReport; expanded?: boolean; onQuarantine: () => void; onRollback?: () => void; onArchive?: () => void }) {
  const issueCodes = [...new Set([...Object.keys(report.before), ...Object.keys(report.after)])].sort((a, b) => (report.before[b] || 0) - (report.before[a] || 0));
  return <section className="card import-report">
    <div className="section-heading"><div><p className="eyebrow">{report.baseline ? "Initial catalog" : `Import #${report.id}`}</p><h2>{report.filename}</h2><p className="muted small">{timeText(report.created_at)}</p></div><div className="import-report-actions">
      {report.rolled_back_at ? <span className="muted small" title={timeText(report.rolled_back_at)}>Rolled back</span> : <span className="complete"><CheckCircle2 size={15} /> Processed</span>}
      {onRollback && <button className="button danger small-button" onClick={onRollback}>Roll back import</button>}
      {onArchive && <button className="button secondary small-button" onClick={onArchive}>Archived records</button>}
    </div></div>
    <div className="report-numbers">
      {[['Received', report.records_received], ['New properties', report.new_properties], ['Updated properties', report.updated_properties], ['Merged observations', report.merged_observations], ['Fields recovered', report.fields_inferred]].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}
      {report.quarantined > 0 && (report.rolled_back_at ? <div><span>Quarantined</span><strong>{report.quarantined}</strong></div> : <button className="quarantine-link" onClick={onQuarantine}><span>Quarantined</span><strong>{report.quarantined}</strong></button>)}
      {report.already_seen > 0 && <div><span>Already imported</span><strong>{report.already_seen}</strong></div>}
    </div>
    <details open={expanded || undefined} className="report-details"><summary>Before and after <ChevronDown size={16} /></summary>
      <p className="muted small">Counts reflect the rules in effect when the batch was processed. Before counts source issues; after counts review tags on the resulting canonical fields.</p>
      <div className="quality-table"><div className="quality-row quality-head"><span>Issue type</span><span>Before</span><span>After</span></div>
      {issueCodes.filter(code => (report.before[code] || report.after[code])).map(code => <div className="quality-row" key={code}><span>{issueLabels[code] || code}</span><strong>{report.before[code] || 0}</strong><strong className={(report.after[code] || 0) > 0 ? 'amber-text' : 'green-text'}>{report.after[code] || 0}</strong></div>)}</div>
    </details>
  </section>;
}

function RollbackDialog({ report, onClose, onDone }: { report: ImportReport; onClose: () => void; onDone: (impact: RollbackImpact) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [preview, setPreview] = useState<(RollbackImpact & { version: string }) | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const path = `/imports/${report.id}/rollback`;

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    const controller = new AbortController();
    request<RollbackImpact & { version: string }>(path, { signal: controller.signal })
      .then(setPreview).catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => { controller.abort(); element?.close(); };
  }, [path]);

  async function confirm() {
    if (!preview) return;
    setBusy(true);
    try {
      const impact = await request<RollbackImpact>(path, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ version: preview.version }),
      });
      onDone(impact);
    } catch (error) {
      setError((error as Error).message);
      setBusy(false);
    }
  }

  return <dialog ref={dialog} className="rollback-dialog" aria-labelledby="rollback-title" onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <h2 id="rollback-title">Roll back {report.filename}?</h2>
    <p className="muted small">This removes the import’s observations from the catalog. The file’s history and original records remain available.</p>
    {error && <div className="error" role="alert">{error}</div>}
    {!preview && !error && <p className="muted small" role="status">Checking rollback impact…</p>}
    {preview && <dl className="rollback-impact">
      {([['Observations removed', preview.observations_removed], ['Properties removed', preview.properties_removed], ['Properties recalculated', preview.properties_recalculated], ['Reviews reopened', preview.reviews_reopened]] as const).map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{numberFormat.format(count)}</dd></div>)}
      {!!preview.properties_restored && <div><dt>Properties restored</dt><dd>{numberFormat.format(preview.properties_restored)}</dd></div>}
      {!!preview.matches_reopened && <div><dt>Duplicate matches reopened</dt><dd>{numberFormat.format(preview.matches_reopened)}</dd></div>}
    </dl>}
    <div className="rollback-actions"><button className="button secondary" autoFocus disabled={busy} onClick={onClose}>{error ? 'Close' : 'Cancel'}</button><button className="button danger" disabled={!preview || busy || !!error} onClick={() => void confirm()}>{busy ? 'Rolling back…' : 'Confirm rollback'}</button></div>
  </dialog>;
}

function metricIcon(label: string) {
  switch (label) { case 'Source records': return <Database size={20} />; case 'Properties': return <Building2 size={20} />; case 'Needs review': return <ClipboardList size={20} />; default: return <GitMerge size={20} />; }
}

function Metrics({ data, onReview }: { data: Dashboard; onReview: () => void }) {
  const metrics = [{ label: 'Source records', value: data.observations, note: `${data.imports.length} import${data.imports.length === 1 ? '' : 's'}` }, { label: 'Properties', value: data.properties, note: `${data.ready} ready or approved` }, { label: 'Needs review', value: data.needs_review, note: 'Open review queue' }, { label: 'Duplicates merged', value: data.merged, note: 'Extra observations combined' }];
  return <div className="metrics">{metrics.map(metric => <div className={`metric card ${metric.label === 'Needs review' ? 'review-metric' : ''}`} key={metric.label}>
    <div className="metric-heading"><span>{metric.label}</span><span className="metric-icon">{metricIcon(metric.label)}</span></div><strong className="metric-value">{numberFormat.format(metric.value)}</strong>
    {metric.label === 'Needs review' ? <button className="metric-link" onClick={onReview}>{metric.note}<ArrowRight size={13} /></button> : <span className="muted small">{metric.note}</span>}
  </div>)}</div>;
}

function evidenceTitle(property: Property, field: string): string {
  const evidence = property.provenance[field] || [];
  return evidence.map(candidate => `${candidate.record_id || 'Imported row'} · ${candidate.source}: ${candidate.raw_value ?? 'Missing'}`).join('\n');
}

function issueStyle(tag: Tag) {
  return reviewIssueStyles[tag.code] ?? { label: tag.code.replaceAll('_', ' '), tone: 'ambiguity', priority: 5 };
}

function IssueGroups({ tags, onSelect }: { tags: Tag[]; onSelect: (field: string) => void }) {
  const grouped = new Map<string, Tag>();
  for (const tag of tags) {
    if (tag.severity !== 'review') continue;
    const existing = grouped.get(tag.field);
    if (!existing || issueStyle(tag).priority < issueStyle(existing).priority) grouped.set(tag.field, tag);
  }
  const groups = [...grouped.entries()].sort((a, b) => issueStyle(a[1]).priority - issueStyle(b[1]).priority);

  if (!groups.length) return <span className="no-issues">No review issues</span>;
  return <div className="issue-groups">
    {groups.map(([field, tag]) => {
      const label = fieldLabels[field] || field;
      const style = issueStyle(tag);
      return <button
        key={field}
        className="issue-group"
        aria-label={`Review ${label}: ${style.label}`}
        title={tag.message}
        onClick={event => { event.stopPropagation(); onSelect(field); }}
      >
        <span className="issue-field-name">{label}</span>
        <span className={`issue-pill ${style.tone}`}>{style.label}</span>
      </button>;
    })}
  </div>;
}

function PropertyTable({ properties, reviewOnly, onSelect, onCompare, onSample, busy }: { properties: Property[]; reviewOnly: boolean; onSelect: (id: number, field?: string) => void; onCompare: (id: number) => void; onSample: () => void; busy: boolean }) {
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [page, setPage] = useState(0);
  const rowsPerPage = 15;
  const query = search.toLowerCase().trim();
  const filtered = properties.filter(property => {
    const values = property.values;
    return (!reviewOnly || property.review_status === 'needs_review') && (reviewOnly || statusFilter === 'all' || property.review_status === statusFilter) && (!query || `${values.address} ${values.city} ${values.state} ${values.zip ?? ''} ${property.sources.join(' ')}`.toLowerCase().includes(query));
  }).sort((a, b) => reviewOnly ? b.review_tag_count - a.review_tag_count || a.id - b.id : a.id - b.id);
  const lastPage = Math.max(0, Math.ceil(filtered.length / rowsPerPage) - 1);
  const currentPage = Math.min(page, lastPage);
  const visible = filtered.slice(currentPage * rowsPerPage, (currentPage + 1) * rowsPerPage);
  return <section className="card property-card">
    <div className="table-heading"><div><h2>{reviewOnly ? 'Review queue' : 'Canonical properties'}</h2><p className="muted small">{reviewOnly ? 'Inspect uncertain fields and confirm or correct the selected values.' : 'Trace each property to its original source records.'}</p></div><span className="count-label">{filtered.length} {filtered.length === 1 ? 'property' : 'properties'}</span></div>
    <div className="table-toolbar"><label className="search"><Search size={17} /><input value={search} onChange={event => { setSearch(event.target.value); setPage(0); }} placeholder="Search address, city or source" aria-label="Search properties" /></label>
      {!reviewOnly && <label className="select-wrap"><select value={statusFilter} aria-label="Filter review status" onChange={event => { setStatusFilter(event.target.value); setPage(0); }}><option value="all">All statuses</option>{Object.entries(statusLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select><ChevronDown size={15} /></label>}
      <a className="button secondary small-button" href="/api/export.csv?reviewed_only=true"><ArrowDownToLine size={15} /> Ready export</a>
    </div>
    {properties.length === 0 ? <div className="empty"><span className="empty-icon"><Layers3 size={30} /></span><h3>No properties imported</h3><p>Upload the supplied CSV to reconcile property data from five sources.</p><button className="button primary" disabled={busy} onClick={onSample}><FileUp size={17} /> Import messy sample</button></div> : filtered.length === 0 ? <div className="empty"><CheckCircle2 size={30} /><h3>{reviewOnly && !query ? 'Review queue is clear' : 'No matching properties'}</h3><p>{reviewOnly && !query ? 'All current review items have been handled.' : 'Try adjusting your search or status filter.'}</p></div> : <div className="table-scroll"><table className="properties-table catalog-table"><thead><tr><th>Property <ArrowUp size={12} /></th><th>Property type</th><th>Listing price</th><th>Status</th><th>Issues</th><th>Beds / baths</th><th>Area</th><th>Records</th><th><span className="sr-only">Open property</span></th></tr></thead><tbody>
      {visible.map(property => <tr key={property.id} onClick={() => onSelect(property.id)}>
        <td className="cell-address"><button className="address-button" onClick={event => { event.stopPropagation(); onSelect(property.id); }}>{property.values.address}</button><div className="location">{property.values.city}, {property.values.state} {property.values.zip ?? ''}</div></td>
        <td className="cell-type" data-label="Property type">{valueText('property_type', property.values.property_type)}</td>
        <td className="cell-price price" data-label="Listing price" title={evidenceTitle(property, 'list_price')}>{valueText('list_price', property.values.list_price)}</td>
        <td className="cell-status"><StatusBadge status={property.review_status} /></td>
        <td className="cell-issues" data-label="Issues"><IssueGroups tags={property.tags} onSelect={field => onSelect(property.id, field)} /></td>
        <td className="cell-beds" data-label="Beds / baths" title={`${evidenceTitle(property, 'beds')}\n${evidenceTitle(property, 'baths')}`}>{valueText('beds', property.values.beds)} <span className="muted">/</span> {valueText('baths', property.values.baths)}</td>
        <td className="cell-area" data-label="Area" title={evidenceTitle(property, 'sqft')}>{valueText('sqft', property.values.sqft)}{property.values.sqft != null && <span className="muted tiny"> ft²</span>}</td>
        <td className="cell-records" data-label="Records"><RecordBadge property={property} onCompare={() => onCompare(property.id)} /></td>
        <td className="cell-arrow"><ChevronRight size={17} className="muted" /></td>
      </tr>)}
    </tbody></table></div>}
    {filtered.length > 0 && <div className="pagination"><span>Showing {currentPage * rowsPerPage + 1}–{Math.min((currentPage + 1) * rowsPerPage, filtered.length)} of {filtered.length}</span><div><button className="icon-button" aria-label="Previous page" disabled={currentPage === 0} onClick={() => setPage(currentPage - 1)}><ChevronLeft size={18} /></button><span>{currentPage + 1} / {lastPage + 1}</span><button className="icon-button" aria-label="Next page" disabled={currentPage === lastPage} onClick={() => setPage(currentPage + 1)}><ChevronRight size={18} /></button></div></div>}
  </section>;
}

function FieldEvidence({ field, evidence, tags, value, draft, editing, focused, onEdit }: { field: string; evidence: Evidence; tags: Tag[]; value: Value; draft?: string; editing: boolean; focused: boolean; onEdit: (field: string, value: string) => void }) {
  const reviewTags = tags.filter(tag => tag.severity === 'review').sort((a, b) => issueStyle(a).priority - issueStyle(b).priority);
  const fieldRef = useRef<HTMLElement>(null);
  useEffect(() => { if (focused) fieldRef.current?.focus({ preventScroll: true }); }, [focused]);
  return <section ref={fieldRef} tabIndex={-1} aria-label={`${fieldLabels[field] || field} evidence`} className={`field-evidence ${reviewTags.length ? 'flagged-field' : ''} ${focused ? 'focused-field' : ''}`}><div className="field-header"><div><span className="field-label">{fieldLabels[field] || field}</span>{editing ? <input className="edit-input" aria-label={fieldLabels[field] || field} value={draft ?? (value === null ? '' : String(value))} onChange={event => onEdit(field, event.target.value)} placeholder="Unknown" /> : <strong>{valueText(field, value)}</strong>}</div><div className="field-right">{reviewTags.map(tag => <span key={tag.code} className={`issue-pill ${issueStyle(tag).tone}`}>{issueStyle(tag).label}</span>)}{evidence.override && <span className="override-label"><Check size={13} /> Edited</span>}</div></div>
    {tags.map((tag, index) => <p key={`${tag.code}-${index}`} className={`tag-message ${tag.severity}`}>{tag.severity === 'review' ? <AlertCircle size={14} /> : <CheckCircle2 size={14} />}<span>{tag.message}</span></p>)}
    <details className="evidence-details" open={focused || undefined}><summary><span>{evidence.method === 'weighted_median' ? 'Weighted median' : 'Weighted mode'} · {evidence.total_weight} voting weight{evidence.support !== null && ` · ${Math.round(evidence.support * 100)}% selected-value support`}</span><ChevronDown size={15} /></summary><div className="evidence-table"><div className="evidence-head"><span>Source / record</span><span>Reported value</span><span>Vote</span></div>{evidence.candidates.map(candidate => <div className="evidence-row" key={candidate.observation_id}><div><b>{candidate.source}</b><small>{candidate.record_id || `Row ${candidate.observation_id}`} · Import #{candidate.batch_id}</small></div><div title={candidate.issues.join(', ')}>{candidate.provided === false ? 'Not supplied' : displayValue(candidate.raw_value)}{candidate.provided !== false && candidate.raw_value !== null && String(candidate.raw_value) !== String(candidate.value) && <small>Parsed: {displayValue(candidate.value)}</small>}</div><div className={candidate.weight ? 'green-text' : 'muted'}>{candidate.weight || '—'}<small>{candidate.weight ? `of ${candidate.base_weight}` : 'no vote'}</small></div></div>)}</div>{evidence.override && <p className="muted small">Automatic selection: {valueText(field, evidence.value)}. Reviewer override{evidence.override.source_record_id ? ` from ${evidence.override.source} (${evidence.override.source_record_id})` : ''}: {evidence.override.note}</p>}</details>
  </section>;
}

function Drawer({ property, focusedField, closing, comparisonOpen, onCompare, onClose, onReview, busy, error }: { property: PropertyDetail | null; focusedField: string | null; closing: boolean; comparisonOpen: boolean; onCompare: () => void; onClose: () => void; onReview: (action: 'approve' | 'reject' | 'edit', edits: Record<string, string>, note: string) => void; busy: boolean; error: string }) {
  const [tab, setTab] = useState<'fields' | 'audit'>('fields');
  const [editing, setEditing] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [note, setNote] = useState('');
  const [onlyFlagged, setOnlyFlagged] = useState(false);
  useEffect(() => { if (comparisonOpen) return; function handle(event: KeyboardEvent) { if (event.key === 'Escape') onClose(); } window.addEventListener('keydown', handle); return () => window.removeEventListener('keydown', handle); }, [onClose, comparisonOpen]);
  useEffect(() => { const previous = document.body.style.overflow; document.body.style.overflow = 'hidden'; return () => { document.body.style.overflow = previous; }; }, []);
  const fields = property ? Object.keys(property.evidence).filter(field => !onlyFlagged || property.tags.some(tag => tag.field === field && tag.severity === 'review')).sort((a, b) => Number(b === focusedField) - Number(a === focusedField) || Number(property.tags.some(tag => tag.field === b && tag.severity === 'review')) - Number(property.tags.some(tag => tag.field === a && tag.severity === 'review'))) : [];
  const changed = Object.fromEntries(Object.entries(edits).filter(([field, value]) => value !== String(property?.values[field] ?? '')));
  return <div className="drawer-overlay" onClick={onClose}><aside className="drawer" role="dialog" aria-modal="true" aria-label="Property details" onClick={event => event.stopPropagation()}>
    <header className="drawer-header"><button className="icon-button" aria-label="Close details" onClick={onClose}><X size={22} /></button>{property && <><div className="drawer-title"><div><p className="eyebrow">Property #{property.id}</p><h2>{property.values.address}</h2><p className="muted">{property.values.city}, {property.values.state} {property.values.zip ?? ''}</p></div><StatusBadge status={property.review_status} /></div><div className="drawer-meta"><button className="source-records-link" onClick={onCompare}><GitMerge size={15} /> Compare {property.observation_count} source record{property.observation_count === 1 ? '' : 's'}</button><span><AlertCircle size={15} /> {property.review_tag_count} review tags</span></div></>}</header>
    {closing || !property ? <div className="drawer-body empty">{error ? <div className="error">{error}</div> : <><LoaderCircle className="spin" size={28} /><p>Loading property evidence…</p></>}</div> : <><nav className="drawer-tabs">{([['fields', 'Fields'], ['audit', 'Audit history']] as const).map(([key, label]) => <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{label}</button>)}</nav>
    <div className="drawer-body">{error && <div className="error" role="alert">{error}</div>}{tab === 'fields' && <><div className="drawer-toolbar"><label className="check-label"><input type="checkbox" checked={onlyFlagged} onChange={event => setOnlyFlagged(event.target.checked)} /> Flagged fields only</label><button className="button secondary small-button" onClick={() => { setEditing(!editing); setEdits({}); }}>{editing ? 'Cancel edits' : 'Edit values'}</button></div>
      {property.review_note && <p className="review-note">Reviewer note: {property.review_note}</p>}
      {property.tags.filter(tag => tag.code === 'review_reopened').map(tag => <p key={tag.code} className="tag-message review"><AlertCircle size={14} /><span>{tag.message}</span></p>)}
      {fields.map(field => <FieldEvidence key={field} field={field} evidence={property.evidence[field]} tags={property.tags.filter(tag => tag.field === field)} value={property.values[field]} draft={edits[field]} editing={editing} focused={field === focusedField} onEdit={(key, value) => setEdits(previous => ({ ...previous, [key]: value }))} />)}
      {!fields.length && <p className="muted">No flagged fields.</p>}
    </>}
    {tab === 'audit' && <div className="audit-list">{property.audit.map(event => <article key={event.id} className="audit-event"><span className="audit-dot" /><div><div className="audit-title"><b>{event.field ? fieldLabels[event.field] || event.field : event.action.replaceAll('_', ' ')}</b><span>{event.actor}</span></div><p>{event.reason}</p>{(event.before !== null || event.after !== null) && <div className="audit-change">{displayValue(event.before)} <ArrowRight size={14} /> {displayValue(event.after)}</div>}<small className="muted">{timeText(event.created_at)}{event.batch_id ? ` · Import #${event.batch_id}` : ''}</small></div></article>)}</div>}</div>
    <footer className="drawer-footer"><label htmlFor="review-note" className="field-label">Review note (optional)</label><textarea id="review-note" rows={2} value={note} onChange={event => setNote(event.target.value)} placeholder="Explain your decision" /><div className="review-actions"><button disabled={busy} className="button danger" onClick={() => onReview('reject', {}, note)}>Reject</button><div>{editing ? <button className="button primary" disabled={busy || !Object.keys(changed).length} onClick={() => onReview('edit', changed, note)}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={17} />} Save & approve</button> : <button className="button primary" disabled={busy} onClick={() => onReview('approve', {}, note)}>{busy ? <LoaderCircle className="spin" size={16} /> : <Check size={17} />} Approve record</button>}</div></div></footer></>}
  </aside></div>;
}

function Sources({ data }: { data: Dashboard }) {
  return <section className="card sources-card"><div className="table-heading"><div><h2>Source quality</h2><p className="muted small">Reported input quality and field-specific voting weights.</p></div></div><div className="table-scroll"><table className="properties-table"><thead><tr><th>Source</th><th>Observations</th><th>Rows with issues</th><th>Missing fields</th><th>Invalid fields</th><th>Physical / Listing / Estimate</th></tr></thead><tbody>{data.source_stats.map(source => <tr key={source.source}><td><strong>{source.source}</strong></td><td>{source.observations}</td><td><div className="source-quality"><div className="quality-track"><div style={{ width: `${source.flagged_rows / source.observations * 100}%` }} /></div><span>{source.flagged_rows} / {source.observations}</span></div></td><td>{source.missing_fields}</td><td>{source.invalid_fields}</td><td>{source.weights.physical} / {source.weights.listing} / {source.weights.estimate}</td></tr>)}</tbody></table></div>{data.source_stats.length === 0 && <div className="empty">Import data to see source metrics.</div>}<p className="source-footnote">Weights are field-specific assumptions. Each source contributes one vote per property field. Screening-range outliers receive a vote only when every usable value is suspicious.</p></section>;
}

function App() {
  const [data, setData] = useState<Dashboard | null>(null);
  const [properties, setProperties] = useState<Property[]>([]);
  const [view, setView] = useState<'properties' | 'review' | 'imports' | 'sources' | 'rules'>('properties');
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [focusedField, setFocusedField] = useState<string | null>(null);
  const [detail, setDetail] = useState<PropertyDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [reviewBusy, setReviewBusy] = useState(false);
  const [drawerError, setDrawerError] = useState('');
  const [comparison, setComparison] = useState<{ id: number; property: PropertyDetail | null; error: string } | null>(null);
  const [comparisonBusy, setComparisonBusy] = useState(false);
  const [importRecords, setImportRecords] = useState<{ report: ImportReport; rows: Observation[]; kind: 'quarantine' | 'archived'; offset: number; total: number } | null>(null);
  const [rollbackReport, setRollbackReport] = useState<ImportReport | null>(null);
  const [importId, setImportId] = useState<number | null>(null);
  const uploadRef = useRef<HTMLInputElement>(null);
  const selection = useRef<number | null>(null);
  const comparisonRequest = useRef<AbortController | null>(null);

  async function refresh() {
    const [nextDashboard, nextProperties] = await Promise.all([request<Dashboard>('/dashboard'), request<Property[]>('/properties')]);
    setData(nextDashboard); setProperties(nextProperties);
  }
  useEffect(() => { refresh().catch(error => setError(error.message)); }, []);
  async function runImport(file?: File) {
    setUploading(true); setError(''); setNotice('');
    try {
      const form = new FormData(); if (file) form.append('file', file);
      const report = await request<ImportReport>(file ? '/imports' : '/imports/sample', { method: 'POST', body: file ? form : undefined });
      setNotice(report.repeat_upload ? 'This exact file was already imported. Existing records were preserved.' : `Imported ${report.records_received} records. ${report.new_properties} properties created and ${report.updated_properties} updated.`);
      setView('properties'); setImportId(report.id); await refresh();
    } catch (error) { setError((error as Error).message); } finally { setUploading(false); if (uploadRef.current) uploadRef.current.value = ''; }
  }
  async function openProperty(id: number, field?: string) {
    selection.current = id; setSelectedId(id); setFocusedField(field ?? null); setDetail(null); setLoadingDetail(true); setDrawerError('');
    try { const next = await request<PropertyDetail>(`/properties/${id}`); if (selection.current === id) setDetail(next); }
    catch (error) { if (selection.current === id) setDrawerError((error as Error).message); }
    finally { if (selection.current === id) setLoadingDetail(false); }
  }
  function closeProperty() { selection.current = null; setSelectedId(null); setFocusedField(null); setDetail(null); setDrawerError(''); }
  async function openComparison(id: number) {
    comparisonRequest.current?.abort();
    const existing = detail?.id === id ? detail : null;
    setComparison({ id, property: existing, error: '' });
    if (existing) return;
    const controller = new AbortController();
    comparisonRequest.current = controller;
    try {
      const property = await request<PropertyDetail>(`/properties/${id}`, { signal: controller.signal });
      if (!controller.signal.aborted) setComparison({ id, property, error: '' });
    } catch (error) {
      if (!controller.signal.aborted) setComparison({ id, property: null, error: (error as Error).message });
    }
  }
  function closeComparison() {
    comparisonRequest.current?.abort();
    setComparison(null);
  }
  function reviewFromComparison() {
    if (!comparison) return;
    const id = comparison.id;
    closeComparison();
    if (selectedId !== id) void openProperty(id);
  }
  async function applyComparison(sourceSelections: Record<string, number>, note: string) {
    if (!comparison?.property) return false;
    const property = comparison.property;
    setComparisonBusy(true);
    setComparison(current => current?.id === property.id ? { ...current, error: '' } : current);
    try {
      const updated = await submitReview(property, 'edit', {}, note, sourceSelections);
      if (selection.current === updated.id) setDetail(updated);
      setComparison(current => current?.id === updated.id ? { ...current, property: updated, error: '' } : current);
      setNotice('Selected source values saved and property approved.');
      await refresh().catch(error => setError(error.message));
      return true;
    } catch (error) {
      setComparison(current => current?.id === property.id ? { ...current, error: (error as Error).message } : current);
      return false;
    } finally { setComparisonBusy(false); }
  }
  async function review(action: 'approve' | 'reject' | 'edit', edits: Record<string, string>, note: string) {
    if (!detail) return;
    setReviewBusy(true); setDrawerError('');
    try {
      const updated = await submitReview(detail, action, edits, note);
      if (selection.current === updated.id) setDetail(updated);
      setNotice(`Property ${updated.review_status}. Review history saved.`); await refresh();
    } catch (error) { setDrawerError((error as Error).message); }
    finally { setReviewBusy(false); }
  }
  async function showQuarantine(report: ImportReport) {
    try {
      const rows = await request<Observation[]>(`/imports/${report.id}/quarantine`);
      setImportRecords({ report, rows, kind: 'quarantine', offset: 0, total: rows.length });
    }
    catch (error) { setError((error as Error).message); }
  }

  async function showArchive(report: ImportReport, offset = 0) {
    try {
      const { rows, total } = await request<{ rows: Observation[]; total: number }>(`/imports/${report.id}/archived-records?offset=${offset}`);
      setImportRecords({ report, rows, kind: 'archived', offset, total });
    } catch (error) { setError((error as Error).message); }
  }

  function finishRollback(impact: RollbackImpact) {
    setRollbackReport(null);
    setError('');
    const count = impact.observations_removed;
    setNotice(`Import rolled back. ${numberFormat.format(count)} source ${count === 1 ? 'record' : 'records'} archived.`);
    void refresh().catch(error => setError(error.message));
  }

  const latest = data?.imports.find(report => !report.rolled_back_at);
  const selectedImport = data?.imports.find(report => report.id === importId) ?? data?.imports[0];
  return <><header className="app-header"><div className="header-inner"><a className="brand" href="/"><span className="brand-mark" aria-hidden="true"><Building2 size={23} strokeWidth={2} /></span><span>Property Ledger</span></a><nav className="navigation">{([['properties', 'Properties'], ['review', 'Review queue'], ['imports', 'Imports'], ['sources', 'Sources'], ['rules', 'Rules']] as const).map(([key, label]) => <button key={key} className={view === key ? 'active' : ''} onClick={() => { setView(key); setError(''); }}>{label}{key === 'review' && !!data?.needs_review && <span className="nav-count">{data.needs_review}</span>}</button>)}</nav><div className="header-actions"><a className="button secondary export-button" href="/api/export.csv"><ArrowDownToLine size={17} /> <span>Export CSV</span></a><button className="button primary" disabled={uploading} onClick={() => uploadRef.current?.click()}>{uploading ? <LoaderCircle className="spin" size={17} /> : <UploadCloud size={17} />} <span>{uploading ? 'Importing…' : 'Import CSV'}</span></button><input type="file" accept=".csv,text/csv" ref={uploadRef} hidden onChange={event => { const file = event.target.files?.[0]; if (file) void runImport(file); }} /></div></div></header>
    <main className="main"><section className="page-intro"><div><p className="eyebrow">Data workspace</p><h1>{view === 'properties' ? 'Property catalog' : view === 'review' ? 'Review queue' : view === 'imports' ? 'Import history' : view === 'rules' ? 'Reconciliation rules' : 'Source quality'}</h1><p>{view === 'rules' ? 'Configure how individual fields handle missing values, conflicts, and ties.' : 'Reconcile property records, inspect uncertainty, and export trustworthy data.'}</p></div>{data && view !== 'rules' && (view === 'properties' || view === 'imports' ? <button className="button secondary sample-button" disabled={uploading} onClick={() => runImport()}><FileUp size={16} /> Import messy sample</button> : <span className="live-label"><span /> Persistent catalog</span>)}</section>
      {error && <div className="error banner" role="alert"><AlertCircle size={19} /> <span>{error}</span><button className="icon-button" aria-label="Dismiss error" onClick={() => setError('')}><X size={16} /></button></div>}
      {notice && <div className="success banner" role="status"><CheckCircle2 size={19} /> <span>{notice}</span><button className="icon-button" aria-label="Dismiss message" onClick={() => setNotice('')}><X size={16} /></button></div>}
      {!data ? <section className="card empty">{error ? <button className="button secondary" onClick={() => refresh().catch(error => setError(error.message))}>Retry</button> : <LoaderCircle className="spin" size={30} />}</section> : <>{view === 'properties' && <><Metrics data={data} onReview={() => setView('review')} />{latest && <Report key={latest.id} report={latest} onQuarantine={() => showQuarantine(latest)} />}<PropertyTable key="properties" properties={properties} reviewOnly={false} onSelect={openProperty} onCompare={openComparison} onSample={() => runImport()} busy={uploading} /></>}
      {view === 'review' && <><PossibleDuplicates onCatalogChange={() => void refresh().catch(error => setError(error.message))} /><PropertyTable key="review" properties={properties} reviewOnly onSelect={openProperty} onCompare={openComparison} onSample={() => runImport()} busy={uploading} /></>}
      {view === 'imports' && <>{!selectedImport ? <section className="card empty"><FileUp size={30} /><h3>No imports yet</h3><button className="button primary" disabled={uploading} onClick={() => uploadRef.current?.click()}>Import a CSV</button></section> : <div className="import-history">
        <Report key={selectedImport.id} report={selectedImport} expanded onQuarantine={() => showQuarantine(selectedImport)} onRollback={selectedImport.can_rollback && !uploading ? () => setRollbackReport(selectedImport) : undefined} onArchive={selectedImport.rolled_back_at && selectedImport.new_observations ? () => showArchive(selectedImport) : undefined} />
        <section className="card history-card"><div className="table-heading"><h2>All imports</h2></div>{data.imports.map(report => <button key={report.id} className={`history-row ${selectedImport.id === report.id ? 'selected' : ''}`} onClick={() => setImportId(report.id)}><FileUp size={19} /><div><strong>{report.filename}</strong><p className="muted small">{report.rolled_back_at ? 'Rolled back · ' : ''}{timeText(report.created_at)}</p></div><span>{report.records_received} records</span><ChevronRight size={16} /></button>)}</section>
      </div>}</>}
      {view === 'sources' && <Sources data={data} />}<div hidden={view !== 'rules'}><RulesDraft /></div></>}
      <footer className="app-footer"><span>Synthetic demo data · Address-based identity · Field-level voting</span><a href="/docs" target="_blank" rel="noreferrer">API documentation ↗</a></footer>
    </main>{selectedId !== null && <Drawer key={`${selectedId}-${detail?.version ?? 'loading'}`} property={detail} focusedField={focusedField} closing={loadingDetail} comparisonOpen={comparison !== null} onCompare={() => openComparison(selectedId)} onClose={closeProperty} onReview={review} busy={reviewBusy} error={drawerError} />}
    {comparison && <SourceComparison key={comparison.id} property={comparison.property} error={comparison.error} busy={comparisonBusy} onClose={closeComparison} onReview={reviewFromComparison} onApply={applyComparison} />}
    {rollbackReport && <RollbackDialog report={rollbackReport} onClose={() => setRollbackReport(null)} onDone={finishRollback} />}
    {importRecords && <div className="drawer-overlay" onClick={() => setImportRecords(null)}><aside className="drawer" role="dialog" aria-modal="true" aria-label={importRecords.kind === 'archived' ? 'Archived records' : 'Quarantined records'} onClick={event => event.stopPropagation()}><header className="drawer-header">
      <button className="button secondary small-button" onClick={() => setImportRecords(null)}><ArrowLeft size={16} /> Back</button><h2>{importRecords.kind === 'archived' ? 'Archived records' : 'Quarantined records'}</h2>
      <p className="muted">Import #{importRecords.report.id} · {importRecords.kind === 'archived' ? `${numberFormat.format(importRecords.total)} archived source records` : `${importRecords.total} rows lack usable identity. Correct the source file and import it again.`}</p>
    </header><div className="drawer-body">{importRecords.rows.map(observation => <SourceRecord key={observation.id} observation={observation} />)}</div>
      {importRecords.kind === 'archived' && importRecords.total > importRecords.rows.length && <div className="pagination"><span>Showing {importRecords.offset + 1}–{importRecords.offset + importRecords.rows.length} of {importRecords.total}</span><div>
        <button className="icon-button" aria-label="Previous archived records" disabled={importRecords.offset === 0} onClick={() => void showArchive(importRecords.report, Math.max(0, importRecords.offset - 50))}><ChevronLeft size={18} /></button>
        <button className="icon-button" aria-label="Next archived records" disabled={importRecords.offset + importRecords.rows.length >= importRecords.total} onClick={() => void showArchive(importRecords.report, importRecords.offset + importRecords.rows.length)}><ChevronRight size={18} /></button>
      </div></div>}
    </aside></div>}
  </>;
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>);
