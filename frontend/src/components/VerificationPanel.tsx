/** Panneau de vérification/correction des metadata d'un document (Member 1). */
import { useCallback, useEffect, useState } from 'react';
import { apiClient, ApiError } from '../api/client';
import { useToast } from './Toast';
import { MetadataCorrectionForm } from './MetadataCorrectionForm';
import { Icon } from './Icon';
import type { Category, GedDocument, VerificationResult } from '../types';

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
}

export function VerificationPanel({ document, category, canWrite, onRefreshed, suggestions }: Props) {
  const { showToast } = useToast();
  const [verification, setVerification] = useState<VerificationResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [verifying, setVerifying] = useState(false);
  const [saving, setSaving] = useState(false);
  const [apiErr, setApiErr] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setApiErr(null);
    try { setVerification(await apiClient.getVerificationStatus(document.id)); }
    catch (err) {
      const m = err instanceof ApiError ? err.message : 'Erreur lors du chargement du statut de vérification';
      setApiErr(m);
    } finally { setLoading(false); }
  }, [document.id]);

  useEffect(() => { load(); }, [load]);

  const handleVerify = async () => {
    setVerifying(true); setApiErr(null);
    try {
      const r = await apiClient.verifyDocument(document.id);
      setVerification(r);
      showToast('success', 'Vérification terminée');
    } catch (err) {
      const m = err instanceof ApiError ? err.message : 'Échec de la vérification';
      setApiErr(m); showToast('error', m);
    } finally { setVerifying(false); }
  };

  const handleCorrect = async (values: Record<string, unknown>) => {
    setSaving(true); setApiErr(null);
    try {
      for (const [field_name, value] of Object.entries(values)) {
        await apiClient.correctDocumentField(document.id, { field_name, value });
      }
      const fresh = await apiClient.verifyDocument(document.id);
      setVerification(fresh);
      showToast('success', 'Corrections enregistrées');
      await onRefreshed?.();
    } catch (err) {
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
      <button type="button" className="btn btn-secondary" onClick={handleVerify} disabled={verifying || loading || saving}>
        {verifying ? <span className="spinner-small" aria-hidden="true" /> : <Icon name="verify" />}
        {verifying ? 'Vérification…' : 'Démarrer / relancer la vérification'}
      </button>
      {category && category.champs.length > 0 ? (
        canWrite ? (
          <MetadataCorrectionForm champs={category.champs} metadata={verification?.metadata ?? document.metadata}
            disabled={saving || verifying || loading} onSubmit={handleCorrect} suggestions={suggestions} />
        ) : <p>La correction nécessite la permission « documents:write ».</p>
      ) : <p>Aucun champ de catégorie à corriger.</p>}
    </section>
  );
}
