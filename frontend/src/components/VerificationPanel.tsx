/** Panneau de vérification/correction des metadata d'un document (Member 1). */
import { useCallback, useEffect, useRef, useState } from 'react';
import { apiClient, ApiError } from '../api/client';
import { useToast } from './Toast';
import { MetadataCorrectionForm } from './MetadataCorrectionForm';
import { Icon } from './Icon';
import type { Category, DocumentAnalysis, GedDocument, VerificationResult } from '../types';

const SOURCE_LABELS: Record<string, string> = {
  groq: 'IA (Groq)', deterministic: 'Déterministe', agreement: 'Accord IA/déterministe',
};

function fmtValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'boolean') return value ? 'Oui' : 'Non';
  if (typeof value === 'object') return JSON.stringify(value);
  return String(value);
}

const STATUT_LABELS: Record<string, string> = {
  non_verifie: 'Non vérifié', en_cours: 'En cours', incomplet: 'Incomplet',
  complet: 'Complet', corrige: 'À corriger',
};

interface Props {
  document: GedDocument;
  category?: Category | null;
  canWrite: boolean;
  onRefreshed?: () => Promise<void> | void;
  suggestions?: Array<{ field_name: string; value: unknown }>;
  analysis?: DocumentAnalysis | null;
  showAnalysisSummary?: boolean;
}

export function VerificationPanel({ document, category, canWrite, onRefreshed, suggestions, analysis, showAnalysisSummary = true }: Props) {
  const { showToast } = useToast();
  const [verification, setVerification] = useState<VerificationResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [verifying, setVerifying] = useState(false);
  const [saving, setSaving] = useState(false);
  const [apiErr, setApiErr] = useState<string | null>(null);
  const [analysisResult, setCurrentAnalysis] = useState<DocumentAnalysis | null>(analysis ?? null);
  const currentAnalysis = analysisResult?.document_id === document.id &&
    analysisResult?.version === document.current_version ? analysisResult : null;
  const [busyFields, setBusyFields] = useState<Record<string, boolean>>({});
  const [docRevision, setDocRevision] = useState<number | undefined>(document.metadata_revision);
  const [baseMetadata, setBaseMetadata] = useState<Record<string, unknown> | null>(null);
  const preserveFormRef = useRef(false);

  useEffect(() => { if (analysis !== undefined) setCurrentAnalysis(analysis); }, [analysis]);
  useEffect(() => { setDocRevision(document.metadata_revision); }, [document.id, document.metadata_revision]);
  // Keep confirmed metadata in sync with the parent document (e.g. after a
  // whole-suggestion application) — the form merges per dirty field.
  useEffect(() => { setBaseMetadata(document.metadata); }, [document.id, document.metadata, document.metadata_revision]);

  const load = useCallback(async (preserve = false) => {
    setLoading(true); setApiErr(null);
    try {
      const fresh = await apiClient.getVerificationStatus(document.id);
      setVerification(fresh);
      if (!preserve && !preserveFormRef.current) setBaseMetadata(fresh.metadata);
    }
    catch (err) {
      const m = err instanceof ApiError ? err.message : 'Erreur lors du chargement du statut de vérification';
      setApiErr(m);
    } finally { setLoading(false); }
  }, [document.id]);

  const reloadAnalysis = useCallback(async () => {
    if (typeof apiClient.getDocumentAnalysis !== 'function') return;
    try { setCurrentAnalysis(await apiClient.getDocumentAnalysis(document.id)); }
    catch { setCurrentAnalysis(null); }
  }, [document.id]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (analysis === undefined) { void reloadAnalysis(); } }, [analysis, reloadAnalysis]);

  const handleConflict409 = async () => {
    preserveFormRef.current = true;
    showToast('warning', 'Conflit de version (409) : analyse actualisée. Vos corrections non enregistrées sont conservées.');
    try {
      if (typeof apiClient.getDocument === 'function') {
        const freshDoc = await apiClient.getDocument(document.id);
        if (freshDoc) setDocRevision(freshDoc.metadata_revision);
      }
    } catch { /* la révision sera resynchronisée par le parent */ }
    await load(true);
    await reloadAnalysis();
    preserveFormRef.current = false;
  };

  const fieldLabel = (name: string) => category?.champs.find(f => f.nom === name)?.libelle ?? name;

  const handleFieldDecision = async (field: string, action: 'accept' | 'reject') => {
    if (busyFields[field]) return;
    setBusyFields(prev => ({ ...prev, [field]: true }));
    setApiErr(null);
    try {
      const expected_run_id = currentAnalysis?.analysis_run_id ?? undefined;
      if (action === 'accept') {
        const result = await apiClient.acceptSuggestionField(document.id, field, {
          expected_run_id,
          ...(docRevision !== undefined ? { expected_metadata_revision: docRevision } : {}),
        });
        setCurrentAnalysis(result.analysis);
        if (result.document?.metadata_revision !== undefined) setDocRevision(result.document.metadata_revision);
        showToast('success', `Suggestion acceptée pour « ${fieldLabel(field)} »`);
        // Preserve unsaved correction-form edits (same intent as the 409 path):
        // load(true) refreshes verification status without resetting baseMetadata,
        // so MetadataCorrectionForm does not wipe in-progress typing.
        preserveFormRef.current = true;
        await load(true);
        preserveFormRef.current = false;
        await onRefreshed?.();
      } else {
        const result = await apiClient.rejectSuggestionField(document.id, field, { expected_run_id });
        setCurrentAnalysis(result);
        showToast('success', `Suggestion rejetée pour « ${fieldLabel(field)} »`);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        await handleConflict409();
      } else {
        const m = err instanceof ApiError ? err.message : 'Échec de la décision sur la suggestion';
        setApiErr(m); showToast('error', m);
      }
    } finally {
      setBusyFields(prev => ({ ...prev, [field]: false }));
    }
  };

  const handleVerify = async () => {
    setVerifying(true); setApiErr(null);
    try {
      const r = await apiClient.verifyDocument(document.id);
      setVerification(r);
      showToast('success', 'Vérification terminée');
      await onRefreshed?.();
    } catch (err) {
      const m = err instanceof ApiError ? err.message : 'Échec de la vérification';
      setApiErr(m); showToast('error', m);
    } finally { setVerifying(false); }
  };

  const handleCorrect = async (values: Record<string, unknown>) => {
    setSaving(true); setApiErr(null);
    try {
      let revision = docRevision;
      for (const [field_name, value] of Object.entries(values)) {
        const payload = revision !== undefined
          ? { field_name, value, expected_metadata_revision: revision }
          : { field_name, value };
        const res = await apiClient.correctDocumentField(document.id, payload);
        if (res?.metadata_revision !== null && res?.metadata_revision !== undefined) {
          revision = res.metadata_revision;
          setDocRevision(res.metadata_revision);
        }
      }
      const fresh = await apiClient.verifyDocument(document.id);
      setVerification(fresh);
      setBaseMetadata(fresh.metadata);
      showToast('success', 'Corrections enregistrées');
      await onRefreshed?.();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        await handleConflict409();
      }
      const m = err instanceof ApiError ? err.message : 'Échec de la correction';
      setApiErr(m); showToast('error', m);
      throw err;
    } finally { setSaving(false); }
  };

  const status = verification?.statut_verification ?? document.statut_verification ?? 'non_verifie';
  const statusTone = status === 'complet' ? 'active' : status === 'en_cours' ? 'pending'
    : status === 'non_verifie' ? 'neutral' : 'warning';
  const completeness = verification?.completeness_percent ?? 0;
  const labelForField = (name: string) => category?.champs.find(field => field.nom === name)?.libelle ?? name;
  const fieldGroups = verification ? [
    { title: 'Champs valides', label: 'Valide', tone: 'active', entries: verification.champs_ok },
    { title: 'Champs manquants', label: 'Manquant', tone: 'warning', entries: verification.champs_manquants },
    { title: 'Champs invalides', label: 'Invalide', tone: 'inactive', entries: verification.champs_invalides },
  ] : [];
  const suggestedEntries = currentAnalysis ? Object.entries(currentAnalysis.suggested_metadata ?? {}) : [];
  const disagreementsByField = new Map<string, Record<string, unknown>>();
  for (const d of currentAnalysis?.disagreements ?? []) {
    if (d && typeof d === 'object' && typeof d.field === 'string') disagreementsByField.set(d.field, d);
  }
  const providerLabel = !currentAnalysis ? '—'
    : currentAnalysis.provider === 'groq' ? `Groq${currentAnalysis.model_id ? ` (${currentAnalysis.model_id})` : ''}`
    : currentAnalysis.provider === 'deterministic' ? 'Analyse déterministe (locale)'
    : (currentAnalysis.provider ?? '—');
  const isValidated = document.validation_status === 'validated';

  return (
    <section className="verification-panel" aria-label="Vérification des métadonnées">
      <div className="verification-heading">
        <span className="tile-icon"><Icon name="verify" /></span>
        <h3>Vérification des métadonnées</h3>
        <span className={`status-badge ${statusTone}`}>{STATUT_LABELS[status] ?? status}</span>
      </div>
      <dl className="verification-context">
        <div><dt>Document</dt><dd>{document.titre}</dd></div>
        <div><dt>Catégorie</dt><dd>{category?.nom ?? verification?.category_nom ?? 'Sans catégorie'}</dd></div>
        {document.current_file && <div><dt>Fichier</dt><dd>{document.current_file.filename}</dd></div>}
        <div><dt>Statut global</dt><dd>{document.statut === 'actif' ? 'Actif' : 'Supprimé'}</dd></div>
      </dl>
      {loading ? <p className="loading-state" role="status"><span className="spinner-small" aria-hidden="true" /> Chargement du statut de vérification…</p> : verification ? (
        <>
          <div className="completeness">
            <div className="completeness-label"><strong>Complétude</strong><span>{completeness} %</span></div>
            <div className="completeness-bar" role="progressbar" aria-valuenow={completeness} aria-valuemin={0} aria-valuemax={100} aria-label="Complétude des métadonnées">
              <div className="completeness-fill" style={{ width: `${completeness}%` }} />
            </div>
          </div>
          {verification.champs_obligatoires.length > 0 && (
            <div className="required-fields">
              <h4>Champs obligatoires</h4>
              <ul>{verification.champs_obligatoires.map(name => <li key={name}>{labelForField(name)}</li>)}</ul>
            </div>
          )}
          <div className="verification-groups">
            {fieldGroups.map(group => (
              <div className="verification-group" key={group.title}>
                <h4>{group.title} <span>{group.entries.length}</span></h4>
                {group.entries.length ? <ul>{group.entries.map((entry, i) => (
                  <li key={i}><span className={`status-badge ${group.tone}`}>{group.label}</span> <span>{labelForField(entry)}</span></li>
                ))}</ul> : <p>Aucun</p>}
              </div>
            ))}
          </div>
          {verification.erreurs.length > 0 && <details className="verification-errors">
            <summary>Erreurs détaillées ({verification.erreurs.length})</summary>
            <ul>{verification.erreurs.map((message, i) => <li key={i}>{message}</li>)}</ul>
          </details>}
        </>
      ) : null}
      {apiErr && <div className="form-error" role="alert">{apiErr}</div>}
      {currentAnalysis && !suggestedEntries.length && currentAnalysis.provider && (
        <p className="form-hint">Source de l’analyse : {providerLabel}</p>
      )}
      {currentAnalysis && suggestedEntries.length > 0 && (
        <section className="ai-suggestions" aria-label="Suggestions de l'analyse IA">
          <h4>Métadonnées suggérées</h4>
          <dl className="verification-context">
            <div><dt>Source</dt><dd>{providerLabel}</dd></div>
            {!!currentAnalysis.analysis_outcome && <div><dt>Résultat</dt><dd>{currentAnalysis.analysis_outcome}</dd></div>}
            {showAnalysisSummary && <div><dt>Catégorie prédite</dt><dd>{currentAnalysis.predicted_category_name ?? '—'}</dd></div>}
          </dl>
          {showAnalysisSummary && !!currentAnalysis.resume && <p className="ai-resume">{currentAnalysis.resume}</p>}
          {!!currentAnalysis.fallback_reason && (
            <p className="form-hint" role="status">Mode dégradé : l'analyse IA est indisponible ({currentAnalysis.fallback_reason}) ; suggestions déterministes affichées.</p>
          )}
          {isValidated && <p className="form-hint" role="status">Document définitivement validé : les suggestions ne sont plus applicables.</p>}
          <ul className="ai-suggestion-fields">
            {suggestedEntries.map(([field, suggestedValue]) => {
              const evidenceRaw = currentAnalysis.evidence?.[field];
              const evidenceText = evidenceRaw === null || evidenceRaw === undefined ? null
                : typeof evidenceRaw === 'object' ? JSON.stringify(evidenceRaw) : String(evidenceRaw);
              const source = currentAnalysis.suggestion_sources?.[field];
              const disagreement = disagreementsByField.get(field);
              const busy = !!busyFields[field];
              return (
                <li key={field} className="ai-suggestion-field">
                  <strong>{labelForField(field)}</strong>
                   <span> Actuelle : {fmtValue(document.metadata[field])}</span>
                   <span> Suggérée : {fmtValue(suggestedValue)}</span>
                  {source && <span className="status-badge neutral">{SOURCE_LABELS[source] ?? source}</span>}
                   {!!evidenceText && <span className="ai-evidence"> Preuve textuelle : {evidenceText}</span>}
                  {disagreement && (
                    <span className="form-hint" role="alert">
                      Désaccord IA/déterministe — revue requise avant décision
                      {disagreement.groq_value !== undefined ? ` (IA : ${fmtValue(disagreement.groq_value)}` : ''}
                      {disagreement.deterministic_value !== undefined ? `, déterministe : ${fmtValue(disagreement.deterministic_value)})` : (disagreement.groq_value !== undefined ? ')' : '')}
                    </span>
                  )}
                  {canWrite && !isValidated && (
                    <span className="ai-suggestion-actions">
                      <button type="button" className="btn btn-sm btn-primary" disabled={busy}
                        onClick={() => void handleFieldDecision(field, 'accept')}>
                        {busy ? '…' : 'Accepter'}
                      </button>
                      <button type="button" className="btn btn-sm btn-secondary" disabled={busy}
                        onClick={() => void handleFieldDecision(field, 'reject')}>
                        {busy ? '…' : 'Rejeter'}
                      </button>
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      <button type="button" className="btn btn-secondary" onClick={handleVerify} disabled={verifying || loading || saving}>
        {verifying ? <span className="spinner-small" aria-hidden="true" /> : <Icon name="verify" />}
        {verifying ? 'Vérification…' : 'Démarrer / relancer la vérification'}
      </button>
      {category && category.champs.length > 0 ? (
        canWrite ? (
          <MetadataCorrectionForm champs={category.champs} metadata={baseMetadata ?? verification?.metadata ?? document.metadata}
            disabled={saving || verifying || loading} onSubmit={handleCorrect} suggestions={suggestions} />
        ) : <p>La correction nécessite la permission « documents:write ».</p>
      ) : <p>Aucun champ de catégorie à corriger.</p>}
    </section>
  );
}
