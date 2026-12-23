import type { HistoryEvent } from '../types';

/** Libellés français des actions de traçabilité (contrat Member 1 + Member 2). */
export const HISTORY_ACTION_LABELS: Record<string, string> = {
  imported: 'Document importé',
  metadata_updated: 'Métadonnées mises à jour',
  category_changed: 'Catégorie modifiée',
  version_added: 'Version ajoutée',
  version_restored: 'Version restaurée',
  analysis_completed: 'Analyse terminée',
  analysis_failed: 'Analyse échouée',
  verification_started: 'Vérification démarrée',
  verification_completed: 'Vérification terminée',
  field_corrected: 'Champ corrigé',
  status_changed: 'Statut modifié',
  deleted: 'Document supprimé',
  suggestion_applied: 'Suggestion appliquée',
  validated: 'Document validé',
};

export function historyActionLabel(
  event: Pick<HistoryEvent, 'action' | 'extras'>
): string {
  const extras = event.extras ?? {};
  if (event.action === 'status_changed' && extras.domaine === 'validation') {
    if (extras.resultat === 'rejected') return 'Validation rejetée';
    if (extras.resultat === 'reopened') return 'Validation rouverte';
    if (extras.resultat === 'validated') return 'Document validé';
  }
  return HISTORY_ACTION_LABELS[event.action] ?? event.action;
}

/** Valeur d'événement lisible (les valeurs sont déjà sanitisées côté backend). */
export function formatHistoryValue(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'boolean') return value ? 'Oui' : 'Non';
  if (Array.isArray(value)) return value.map(formatHistoryValue).join(', ');
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value);
    } catch {
      return '—';
    }
  }
  return String(value);
}
