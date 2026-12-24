import { useEffect, useRef, useState } from 'react';
import type { RefObject } from 'react';
import { ArrowRight, CheckCircle2, ChevronRight, Database, GitBranch, LoaderCircle, RotateCcw, Save, SlidersHorizontal } from 'lucide-react';
import './rules-draft.css';

type FieldDefinition = { label: string; kind: string; method: string; group: string; minimum: number | null; maximum: number | null; suspicious_minimum: number | null; suspicious_maximum: number | null };
type RuleCatalog = { fields: Record<string, FieldDefinition>; source_weights: Record<string, Record<string, number>> };
type Stage = 'invalid' | 'suspicious' | 'missing' | 'conflict' | 'tie';
type ReviewPolicy = 'always' | 'unresolved' | 'never';
type StepDraft = { action: string; review: ReviewPolicy; minimum?: string; maximum?: string; multiplier?: string; source?: string };
type FieldDraft = Record<Stage, StepDraft>;
type Drafts = Record<string, FieldDraft>;
type RuleOption = { value: string; label: string; description: string };

const storageKey = 'property-ledger-field-rules-draft-v1';
const stages: Stage[] = ['invalid', 'suspicious', 'missing', 'conflict', 'tie'];
const groups: Record<string, string> = { physical: 'Physical attributes', listing: 'Listing information', estimate: 'Estimates' };
const numberKinds = new Set(['integer', 'decimal', 'currency']);
const stageInfo: Record<Stage, { title: string; condition: string; when: string; description: string; next: string }> = {
  invalid: { title: 'Invalid value', condition: 'Any invalid candidates?', when: 'a supplied candidate is invalid', description: 'A supplied value fails the field type or hard validation limits.', next: 'Continue with usable candidates' },
  suspicious: { title: 'Suspicious value', condition: 'Outside screening range?', when: 'a value falls outside the screening range', description: 'A parsed numerical value falls outside the configured screening range.', next: 'Continue with eligible candidates' },
  missing: { title: 'Missing value', condition: 'Any missing values?', when: 'a field value is missing', description: 'One or more sources lack a usable value for this field.', next: 'Continue with available values' },
  conflict: { title: 'Conflicting values', condition: 'Do candidates disagree?', when: 'candidate values disagree', description: 'Two or more sources report different eligible values for the same property.', next: 'Continue with the selected candidate' },
  tie: { title: 'Tied selection', condition: 'Is the selection tied?', when: 'the selection is tied', description: 'The chosen reconciliation method leaves two or more equally preferred values.', next: 'Finalize field' },
};
const reviewLabels: Record<ReviewPolicy, string> = { always: 'Flag for review', unresolved: 'Flag if unresolved', never: 'No review flag' };

const options: Record<Stage, RuleOption[]> = {
  invalid: [
    { value: 'exclude', label: 'Exclude invalid candidates', description: 'Discard values that fail hard validation. Use any remaining eligible evidence.' },
    { value: 'previous', label: 'Keep previous valid value', description: 'Retain a previously verified value when available.' },
    { value: 'manual_review', label: 'Request human decision', description: 'Send the field for review before accepting a replacement.' },
  ],
  suspicious: [
    { value: 'exclude_if_plausible', label: 'Exclude if plausible alternatives exist', description: 'Prefer values inside the screening range while retaining all source evidence.' },
    { value: 'retain', label: 'Retain for normal voting', description: 'Keep suspicious candidates eligible for reconciliation.' },
    { value: 'reduce_weight', label: 'Reduce voting weight', description: 'Allow suspicious candidates to vote with a reduced source weight.' },
    { value: 'manual_review', label: 'Request human decision', description: 'Flag the suspicious value for a reviewer to resolve.' },
  ],
  missing: [
    { value: 'recover_or_empty', label: 'Recover from matched records', description: 'Fill the field from usable matched evidence. Leave it empty when no usable value exists.' },
    { value: 'previous_then_recover', label: 'Prefer previous valid value', description: 'Keep a previous valid value, then recover from available source evidence if needed.' },
    { value: 'leave_empty', label: 'Leave the field empty', description: 'Keep the canonical field blank when the missing-value condition applies.' },
    { value: 'manual_review', label: 'Request human decision', description: 'Require a reviewer to confirm the missing field.' },
  ],
  conflict: [
    { value: 'weighted_median', label: 'Weighted median', description: 'Choose a reported numerical value at the midpoint of the source voting weights.' },
    { value: 'weighted_mode', label: 'Weighted mode', description: 'Choose the reported value with the highest combined source weight.' },
    { value: 'latest', label: 'Most recent eligible value', description: 'Prefer the latest eligible source observation by import order.' },
    { value: 'highest', label: 'Highest plausible value', description: 'Choose the largest numerical candidate that passes screening.' },
    { value: 'lowest', label: 'Lowest plausible value', description: 'Choose the smallest numerical candidate that passes screening.' },
    { value: 'preferred_source', label: 'Prefer a specific source', description: 'Use a valid value from the preferred source when one is available.' },
    { value: 'manual_review', label: 'Request human decision', description: 'Keep a provisional value and allow the reviewer to choose from the conflicting evidence.' },
  ],
  tie: [
    { value: 'previous_then_stable', label: 'Prefer previous, then stable order', description: 'Retain the previous value if it is tied. Otherwise select a deterministic candidate.' },
    { value: 'highest', label: 'Choose highest tied value', description: 'Select the higher numerical candidate among equally preferred values.' },
    { value: 'lowest', label: 'Choose lowest tied value', description: 'Select the lower numerical candidate among equally preferred values.' },
    { value: 'latest', label: 'Most recent tied value', description: 'Use the eligible tied value from the latest import.' },
    { value: 'preferred_source', label: 'Prefer a specific source', description: 'Resolve the tie with the preferred source if it reported a tied value.' },
    { value: 'manual_review', label: 'Request human decision', description: 'Flag the unresolved tie and defer selection to a reviewer.' },
  ],
};

function availableOptions(stage: Stage, definition: FieldDefinition) {
  return options[stage].filter(option => numberKinds.has(definition.kind) || !['weighted_median', 'highest', 'lowest'].includes(option.value));
}

function defaultDraft(field: string, definition: FieldDefinition, catalog: RuleCatalog): FieldDraft {
  const review: ReviewPolicy = field === 'listed_date' ? 'never' : 'always';
  const unresolved: ReviewPolicy = field === 'listed_date' ? 'never' : 'unresolved';
  const source = Object.keys(catalog.source_weights).sort((a, b) => (catalog.source_weights[b][definition.group] ?? 1) - (catalog.source_weights[a][definition.group] ?? 1))[0] || '';
  return {
    invalid: { action: 'exclude', review: unresolved },
    suspicious: { action: 'exclude_if_plausible', review, minimum: definition.suspicious_minimum?.toString() ?? '', maximum: definition.suspicious_maximum?.toString() ?? '', multiplier: '0.5' },
    missing: { action: 'recover_or_empty', review: unresolved },
    conflict: { action: definition.method, review, source },
    tie: { action: 'previous_then_stable', review, source },
  };
}

function readDrafts(catalog: RuleCatalog): { drafts: Drafts; saved: boolean } {
  let stored: Drafts = {};
  let saved = false;
  try {
    const raw = localStorage.getItem(storageKey);
    if (raw) { stored = JSON.parse(raw) || {}; saved = true; }
  } catch { /* Start with current rules if local draft storage is unavailable. */ }
  const drafts: Drafts = {};
  for (const [field, definition] of Object.entries(catalog.fields)) {
    const defaults = defaultDraft(field, definition, catalog);
    for (const stage of stages) {
      const draft = stored[field]?.[stage];
      if (draft && availableOptions(stage, definition).some(option => option.value === draft.action) && draft.review in reviewLabels) {
        defaults[stage] = { ...defaults[stage], ...draft };
      }
    }
    drafts[field] = defaults;
  }
  return { drafts, saved };
}

function formatLimit(value: number, kind: string) {
  return new Intl.NumberFormat('en-US', kind === 'currency' ? { style: 'currency', currency: 'USD', maximumFractionDigits: 0 } : {}).format(value);
}

function rangeText(step: StepDraft, kind: string) {
  const lower = step.minimum ? formatLimit(Number(step.minimum), kind) : '';
  const upper = step.maximum ? formatLimit(Number(step.maximum), kind) : '';
  if (lower && upper) return `${lower}–${upper}`;
  if (lower) return `Below ${lower}`;
  if (upper) return `Above ${upper}`;
  return 'No screening range';
}

function validateDrafts(drafts: Drafts, catalog: RuleCatalog) {
  for (const [field, draft] of Object.entries(drafts)) {
    const { minimum = '', maximum = '', multiplier = '', action } = draft.suspicious;
    if (numberKinds.has(catalog.fields[field].kind)) {
      if ((minimum && !Number.isFinite(Number(minimum))) || (maximum && !Number.isFinite(Number(maximum))) || (minimum && maximum && Number(minimum) > Number(maximum))) {
        return `${catalog.fields[field].label} needs a valid screening range.`;
      }
      if (action === 'reduce_weight' && (!multiplier || !Number.isFinite(Number(multiplier)) || Number(multiplier) <= 0 || Number(multiplier) > 1)) {
        return `${catalog.fields[field].label} voting multiplier must be greater than 0 and at most 1.`;
      }
    }
    for (const stage of ['conflict', 'tie'] as const) {
      const step = draft[stage];
      if (step.action === 'preferred_source' && (!step.source || !(step.source in catalog.source_weights))) return `${catalog.fields[field].label} needs a preferred source.`;
    }
  }
  return '';
}

function RuleFlow({ field, definition, draft, activeStage, onSelect }: { field: string; definition: FieldDefinition; draft: FieldDraft; activeStage: Stage; onSelect: (stage: Stage) => void }) {
  const visibleStages = stages.filter(stage => stage !== 'suspicious' || numberKinds.has(definition.kind));
  return <section className="card rule-flow-card">
    <div className="rule-flow-heading"><div><p className="eyebrow">{groups[definition.group]}</p><h2>{definition.label}</h2><p className="muted small">Select a decision or action to edit its rule.</p></div><span className="rule-kind">{definition.kind.replaceAll('_', ' ')}</span></div>
    <div className="rule-flow-canvas">
      <div className="rule-flow-start"><Database size={17} /><span>Matched source values</span></div>
      <div className="rule-flow-line" />
      {visibleStages.map(stage => {
        const info = stageInfo[stage];
        const step = draft[stage];
        const option = availableOptions(stage, definition).find(item => item.value === step.action);
        return <div className="rule-flow-stage" key={stage}>
          <div className="rule-flow-row">
            <button className={`rule-flow-node rule-condition ${activeStage === stage ? 'active' : ''}`} onClick={() => onSelect(stage)} aria-label={`Edit ${info.title} condition`} aria-pressed={activeStage === stage}>
              <span className="rule-node-icon"><GitBranch size={17} /></span><span><strong>{info.condition}</strong><small>{stage === 'suspicious' ? rangeText(step, definition.kind) : info.title}</small></span>
            </button>
            <div className="rule-flow-branch"><span>Yes</span><ArrowRight size={16} /></div>
            <button className={`rule-flow-node rule-action ${activeStage === stage ? 'active' : ''}`} onClick={() => onSelect(stage)} aria-label={`Edit ${info.title} action`} aria-pressed={activeStage === stage}>
              <strong>{option?.label || step.action}</strong><small className={step.review === 'never' ? 'rule-no-review' : 'rule-review'}>{reviewLabels[step.review]}</small>
            </button>
          </div>
          <div className="rule-flow-continue"><div className="rule-flow-line" /><span>{info.next}</span></div>
        </div>;
      })}
      <div className="rule-flow-end"><CheckCircle2 size={17} /><span>Canonical {field === 'listed_date' ? 'listing date' : 'field value'} and review outcome</span></div>
    </div>
  </section>;
}

function RuleInspector({ stage, definition, step, catalog, onChange, inspectorRef }: { stage: Stage; definition: FieldDefinition; step: StepDraft; catalog: RuleCatalog; onChange: (delta: Partial<StepDraft>) => void; inspectorRef: RefObject<HTMLElement | null> }) {
  const info = stageInfo[stage];
  const actionOptions = availableOptions(stage, definition);
  const current = actionOptions.find(option => option.value === step.action);
  return <aside className="card rule-inspector" ref={inspectorRef}>
    <div className="rule-inspector-heading"><SlidersHorizontal size={19} /><div><p className="eyebrow">Edit decision</p><h2>{info.title}</h2></div></div>
    <div className="rule-editor-condition"><span className="rule-editor-label">When</span><strong>{info.condition}</strong><p className="muted small">{info.description}</p></div>
    {stage === 'suspicious' && <div className="rule-input-row">
      <label className="rule-input"><span>Lower screening limit</span><input aria-label="Lower screening limit" type="number" value={step.minimum ?? ''} onChange={event => onChange({ minimum: event.target.value })} placeholder="No minimum" /></label>
      <label className="rule-input"><span>Upper screening limit</span><input aria-label="Upper screening limit" type="number" value={step.maximum ?? ''} onChange={event => onChange({ maximum: event.target.value })} placeholder="No maximum" /></label>
    </div>}
    <label className="rule-input"><span>Then</span><select aria-label="Then" value={step.action} onChange={event => onChange({ action: event.target.value, ...(event.target.value === 'manual_review' ? { review: 'always' } : {}) })}>{actionOptions.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
    {current && <p className="rule-action-description muted small">{current.description}</p>}
    {step.action === 'preferred_source' && <label className="rule-input"><span>Preferred source</span><select aria-label="Preferred source" value={step.source || ''} onChange={event => onChange({ source: event.target.value })}><option value="">Select a source</option>{Object.keys(catalog.source_weights).map(source => <option key={source}>{source}</option>)}</select></label>}
    {step.action === 'reduce_weight' && <label className="rule-input"><span>Voting weight multiplier</span><input aria-label="Voting weight multiplier" type="number" min="0.1" max="1" step="0.1" value={step.multiplier || ''} onChange={event => onChange({ multiplier: event.target.value })} /></label>}
    <label className="rule-input"><span>Review outcome</span><select aria-label="Review outcome" value={step.review} disabled={step.action === 'manual_review'} onChange={event => onChange({ review: event.target.value as ReviewPolicy })}>{Object.entries(reviewLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
    <div className="rule-preview-summary"><span className="rule-editor-label">Draft rule</span><p><b>If</b> {info.when}, <b>then</b> {current?.label.toLowerCase() || 'apply the selected action'}. {reviewLabels[step.review]}.</p></div>
    {definition.minimum !== null || definition.maximum !== null ? <p className="rule-hard-limits small muted">Hard validation range: {definition.minimum !== null ? formatLimit(definition.minimum, definition.kind) : 'unbounded'} to {definition.maximum !== null ? formatLimit(definition.maximum, definition.kind) : 'unbounded'}.</p> : null}
  </aside>;
}

export function RulesDraft() {
  const [catalog, setCatalog] = useState<RuleCatalog | null>(null);
  const [drafts, setDrafts] = useState<Drafts>({});
  const [savedSignature, setSavedSignature] = useState('');
  const [hasSaved, setHasSaved] = useState(false);
  const [selectedField, setSelectedField] = useState('list_price');
  const [activeStage, setActiveStage] = useState<Stage>('missing');
  const [error, setError] = useState('');
  const inspectorRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/rules', { signal: controller.signal })
      .then(response => { if (!response.ok) throw new Error('Could not load the current rules.'); return response.json() as Promise<RuleCatalog>; })
      .then(data => { const loaded = readDrafts(data); setCatalog(data); setDrafts(loaded.drafts); setSavedSignature(JSON.stringify(loaded.drafts)); setHasSaved(loaded.saved); })
      .catch(error => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, []);

  if (!catalog || !drafts[selectedField]) return <section className="card empty">{error ? <div className="error" role="alert">{error}</div> : <LoaderCircle className="spin" size={28} />}</section>;
  const definition = catalog.fields[selectedField];
  const draft = drafts[selectedField];
  const dirty = JSON.stringify(drafts) !== savedSignature;
  const validationError = validateDrafts(drafts, catalog);

  function chooseField(field: string) {
    setSelectedField(field);
    setActiveStage('missing');
  }

  function chooseStage(stage: Stage) {
    setActiveStage(stage);
    if (window.innerWidth <= 900) inspectorRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function updateStep(delta: Partial<StepDraft>) {
    setDrafts(previous => ({ ...previous, [selectedField]: { ...previous[selectedField], [activeStage]: { ...previous[selectedField][activeStage], ...delta } } }));
  }

  function resetField() {
    if (!catalog) return;
    setDrafts(previous => ({ ...previous, [selectedField]: defaultDraft(selectedField, definition, catalog) }));
  }

  function saveDraft() {
    try {
      const signature = JSON.stringify(drafts);
      localStorage.setItem(storageKey, signature);
      setSavedSignature(signature);
      setHasSaved(true);
      setError('');
    } catch { setError('Draft storage is unavailable in this browser.'); }
  }

  return <div className="rules-workspace">
    <section className="card rules-draft-toolbar">
      <div><span className="rule-draft-badge">Draft editor</span><p className="muted small">Draft changes are saved in this browser for review. Live imports use the current reconciliation rules.</p></div>
      <div className="rules-draft-actions"><span className="muted small" role="status">{dirty ? 'Unsaved changes' : hasSaved ? 'Draft saved' : 'Current rule defaults'}</span><button className="button secondary" onClick={resetField}><RotateCcw size={15} /> Reset field</button><button className="button primary" disabled={!dirty || !!validationError} onClick={saveDraft}><Save size={16} /> Save draft</button></div>
    </section>
    {(error || validationError) && <div className="error banner" role="alert">{error || validationError}</div>}
    <div className="rules-layout">
      <aside className="card rule-field-list"><h2>Fields</h2>{Object.entries(groups).map(([group, title]) => <div className="rule-field-group" key={group}><h3>{title}</h3>{Object.entries(catalog.fields).filter(([, field]) => field.group === group).map(([field, definition]) => <button key={field} className={`rule-field-option ${field === selectedField ? 'active' : ''}`} onClick={() => chooseField(field)}><span>{definition.label}</span>{JSON.stringify(drafts[field]) !== JSON.stringify(defaultDraft(field, definition, catalog)) && <span className="rule-modified" aria-label="Modified draft" />}<ChevronRight size={14} /></button>)}</div>)}</aside>
      <label className="card rule-field-mobile rule-input"><span>Select field</span><select aria-label="Select field" value={selectedField} onChange={event => chooseField(event.target.value)}>{Object.entries(groups).map(([group, title]) => <optgroup key={group} label={title}>{Object.entries(catalog.fields).filter(([, field]) => field.group === group).map(([field, definition]) => <option key={field} value={field}>{definition.label}</option>)}</optgroup>)}</select></label>
      <RuleFlow field={selectedField} definition={definition} draft={draft} activeStage={activeStage} onSelect={chooseStage} />
      <RuleInspector stage={activeStage} definition={definition} step={draft[activeStage]} catalog={catalog} onChange={updateStep} inspectorRef={inspectorRef} />
    </div>
  </div>;
}
