import { useEffect, useRef, useState } from 'react';
import { GitMerge, LoaderCircle, Search, X } from 'lucide-react';
import { request } from './api';
import { fieldLabels, valueText } from './format';
import type { Override, Value } from './types';

type MatchProperty = {
  id: number;
  values: Record<string, Value>;
  overrides: Record<string, Override>;
  observation_count: number;
  version: number;
};

type Match = {
  id: number;
  status: 'pending' | 'reopened';
  left: MatchProperty;
  right: MatchProperty;
  probability: number | null;
  model: string | null;
  address_similarity: number;
};

type ScanResult = { scanned: number; scored_by_jev: number; jev_available: boolean };
type MatchAction = 'merge' | 'dismiss';

function matchScore(match: Match) {
  if (match.probability !== null) return `${Math.round(match.probability * 100)}% Jev match estimate`;
  if (match.status === 'reopened') return 'Reopened after rollback';
  return `${Math.round(match.address_similarity * 100)}% street similarity`;
}

function MatchDialog({ match, close, onReviewed }: { match: Match; close: () => void; onReviewed: (action: MatchAction) => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [keepId, setKeepId] = useState<number | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const properties = [match.left, match.right];
  const fields = ['address', 'city', 'state', 'zip', 'property_type', 'beds', 'baths', 'sqft', 'year_built', 'list_price'];
  const conflictingEdits = Object.keys(match.left.overrides).filter(field => match.right.overrides[field] && match.left.overrides[field].value !== match.right.overrides[field].value);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  async function review(action: MatchAction) {
    setBusy(true);
    setError('');
    try {
      await request(`/matches/${match.id}/review`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, keep_id: keepId, note, left_version: match.left.version, right_version: match.right.version }),
      });
      onReviewed(action);
    } catch (error) {
      setError((error as Error).message);
      setBusy(false);
    }
  }

  return <dialog ref={dialog} className="comparison-modal match-modal" aria-labelledby="match-title" onCancel={event => { event.preventDefault(); if (!busy) close(); }}>
    <header className="comparison-header"><div><h2 id="match-title">Compare possible duplicates</h2><p className="muted small" title={match.model ?? undefined}>{matchScore(match)}</p></div><button className="icon-button" aria-label="Close duplicate comparison" onClick={close} disabled={busy}><X size={19} /></button></header>
    <div className="match-modal-body">
      <div className="table-scroll"><table className="properties-table match-table"><thead><tr><th>Field</th>{properties.map(property => <th key={property.id} scope="col"><label className="match-keep"><input type="radio" name="keep-address" disabled={busy} checked={keepId === property.id} onChange={() => setKeepId(property.id)} /><span>Keep {valueText('address', property.values.address)}</span></label><span className="muted small">{property.observation_count} source {property.observation_count === 1 ? 'record' : 'records'}</span></th>)}</tr></thead><tbody>
        {fields.map(field => <tr key={field}><th scope="row">{fieldLabels[field]}</th>{properties.map(property => <td key={property.id} className={match.left.values[field] !== match.right.values[field] ? 'comparison-different' : ''}>{valueText(field, property.values[field])}{property.overrides[field] && <small className="match-override">Saved correction</small>}</td>)}</tr>)}
      </tbody></table></div>
      {conflictingEdits.length > 0 && <p className="small match-correction-note">Both listings have saved corrections for {conflictingEdits.map(field => fieldLabels[field] || field).join(', ')}. The address you keep determines which correction applies to those fields.</p>}
      <label className="comparison-note"><span>Review note (optional)</span><input value={note} maxLength={1000} disabled={busy} onChange={event => setNote(event.target.value)} /></label>
      {error && <div className="error" role="alert">{error}</div>}
    </div>
    <footer className="comparison-footer"><button className="button secondary" disabled={busy} onClick={() => void review('dismiss')}>Keep separate</button><button className="button primary" disabled={busy || keepId === null} onClick={() => void review('merge')}><GitMerge size={16} /> Confirm merge</button></footer>
  </dialog>;
}

export function PossibleDuplicates({ onCatalogChange }: { onCatalogChange: () => void }) {
  const [matches, setMatches] = useState<Match[]>([]);
  const [selected, setSelected] = useState<Match | null>(null);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    request<Match[]>('/matches', { signal: controller.signal }).then(setMatches)
      .catch(error => { if (!controller.signal.aborted) setError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  async function scan() {
    setScanning(true);
    setError('');
    setStatus('');
    try {
      const result = await request<ScanResult>('/matches/scan', { method: 'POST' });
      setMatches(await request<Match[]>('/matches'));
      if (result.scanned === 0) setStatus('No new pairs found.');
      else if (result.scored_by_jev === result.scanned) setStatus(`Jev ranked ${result.scanned} ${result.scanned === 1 ? 'pair' : 'pairs'} for review.`);
      else if (result.jev_available) setStatus('Pairs without a Jev score are ranked by street similarity.');
      else setStatus('Ranked new pairs by street similarity.');
      onCatalogChange();
    } catch (error) {
      setError((error as Error).message);
    } finally {
      setScanning(false);
    }
  }

  async function reviewed(action: MatchAction) {
    setSelected(null);
    setStatus(action === 'merge' ? 'Merge confirmed. The combined evidence has been reconciled.' : 'Decision saved. These properties will stay separate.');
    onCatalogChange();
    try { setMatches(await request<Match[]>('/matches')); }
    catch (error) { setError((error as Error).message); }
  }

  return <section className="card match-panel"><div className="table-heading"><div><h2>Possible duplicates</h2><p className="muted small">Compare similar addresses before joining their source records.</p></div><button className="button secondary small-button" disabled={loading || scanning} onClick={() => void scan()}>{scanning ? <LoaderCircle size={16} className="spin" /> : <Search size={16} />}{scanning ? 'Scanning…' : 'Scan for duplicates'}</button></div>
    {error && <p className="error match-feedback" role="alert">{error}</p>}
    {status && <p className="muted small match-feedback" role="status">{status}</p>}
    {loading ? <p className="muted small match-feedback">Loading suggestions…</p> : matches.length === 0 && !status && <p className="muted small match-feedback">No pairs awaiting review.</p>}
    {matches.map(match => <div key={match.id} className="match-row"><div><strong>{valueText('address', match.left.values.address)} / {valueText('address', match.right.values.address)}</strong><p className="muted small">{match.left.values.city}, {match.left.values.state} · {matchScore(match)}</p></div><button className="button secondary small-button" disabled={scanning} onClick={() => setSelected(match)}>Compare</button></div>)}
    {selected && <MatchDialog match={selected} close={() => setSelected(null)} onReviewed={action => void reviewed(action)} />}
  </section>;
}
