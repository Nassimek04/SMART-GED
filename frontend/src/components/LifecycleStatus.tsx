import type { GedDocument, LifecycleStatus } from '../types';

export const LIFECYCLE_LABELS: Record<LifecycleStatus, string> = {
  IMPORTE: 'Importé',
  EN_COURS_TRAITEMENT: 'Traitement en cours',
  A_VERIFIER: 'À vérifier',
  INCOMPLET: 'Incomplet',
  VALIDE: 'Validé',
  ERREUR_TRAITEMENT: 'Erreur de traitement',
};

export const LIFECYCLE_ORDER: LifecycleStatus[] = [
  'IMPORTE',
  'EN_COURS_TRAITEMENT',
  'A_VERIFIER',
  'INCOMPLET',
  'VALIDE',
  'ERREUR_TRAITEMENT',
];

const BADGE_CLASSES: Record<LifecycleStatus, string> = {
  IMPORTE: 'neutral',
  EN_COURS_TRAITEMENT: 'pending',
  A_VERIFIER: 'warning',
  INCOMPLET: 'warning',
  VALIDE: 'active',
  ERREUR_TRAITEMENT: 'inactive',
};

export function lifecycleOf(doc: Pick<GedDocument, 'lifecycle_status' | 'validation_status' | 'statut_verification'>): LifecycleStatus {
  if (doc.lifecycle_status && doc.lifecycle_status in LIFECYCLE_LABELS) {
    return doc.lifecycle_status;
  }
  if (doc.validation_status === 'validated') return 'VALIDE';
  if (doc.statut_verification === 'incomplet' || doc.statut_verification === 'corrige') return 'INCOMPLET';
  if (doc.statut_verification === 'complet' || doc.validation_status === 'rejected') return 'A_VERIFIER';
  return 'IMPORTE';
}

export function isProcessingLifecycle(status: LifecycleStatus): boolean {
  return status === 'IMPORTE' || status === 'EN_COURS_TRAITEMENT';
}

export function mergeDocumentRefresh<T extends GedDocument>(previous: T, fresh: T): T {
  const sameMetadata =
    JSON.stringify(previous.metadata ?? {}) === JSON.stringify(fresh.metadata ?? {});
  return { ...fresh, metadata: sameMetadata ? previous.metadata : fresh.metadata };
}

export function LifecycleBadge({ status }: { status: LifecycleStatus }) {
  return (
    <span className={`status-badge ${BADGE_CLASSES[status]}`}>
      {LIFECYCLE_LABELS[status]}
    </span>
  );
}
