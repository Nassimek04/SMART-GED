/** Panneau de statistiques du tableau de bord (Member 2).
 *
 * Présentation pure : les valeurs viennent de GET /dashboard/stats
 * (agrégations MongoDB côté backend). Aucune librairie de graphiques :
 * les barres sont de simples divs CSS proportionnelles aux comptes.
 */
import type { ReactNode } from 'react';
import type { DashboardStatsResponse } from '../types';
import { historyActionLabel } from '../utils/history';
import { EmptyState, ErrorState, LoadingState } from './ui';
import { LIFECYCLE_LABELS, LIFECYCLE_ORDER } from './LifecycleStatus';

const VALIDATION_LABELS: Array<[string, string]> = [
  ['pending', 'En attente'],
  ['validated', 'Validé'],
  ['rejected', 'Rejeté'],
];

const ANALYSIS_LABELS: Array<[string, string]> = [
  ['pending', 'En attente'],
  ['processing', 'En cours'],
  ['completed', 'Terminée'],
  ['partial', 'Partielle'],
  ['failed', 'Échec'],
  ['sans_analyse', 'Sans analyse'],
];

function formatBytes(size: number): string {
  if (size < 1024) return `${size} o`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} Ko`;
  if (size < 1024 * 1024 * 1024) {
    return `${(size / (1024 * 1024)).toFixed(1)} Mo`;
  }
  return `${(size / (1024 * 1024 * 1024)).toFixed(1)} Go`;
}

function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString('fr-FR');
}

function BarRow({
  label,
  count,
  max,
  status,
}: {
  label: string;
  count: number;
  max: number;
  status?: string;
}) {
  const percent = max > 0 ? Math.round((count / max) * 100) : 0;
  return (
    <div className="stat-bar-row" data-status={status}>
      <span className="stat-bar-label">{label}</span>
      <span
        className="stat-bar-track"
        role="progressbar"
        aria-valuenow={count}
        aria-valuemin={0}
        aria-valuemax={max}
        aria-label={`${label} : ${count}`}
      >
        <span className="stat-bar-fill" style={{ width: `${percent}%` }} />
      </span>
      <span className="stat-bar-count">{count}</span>
    </div>
  );
}

function BarPanel({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="stats-panel" aria-label={title}>
      <h3>{title}</h3>
      {children}
    </section>
  );
}

export function StatsPanel({
  stats,
  loading = false,
  error = null,
  onRetry,
}: {
  stats: DashboardStatsResponse | null;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
}) {
  if (loading) {
    return <LoadingState>Chargement des statistiques...</LoadingState>;
  }

  if (error || !stats) {
    return (
      <ErrorState message={error ?? 'Statistiques indisponibles pour le moment.'} onRetry={onRetry} />
    );
  }

  const validationMax = Math.max(
    0,
    ...VALIDATION_LABELS.map(([key]) => stats.par_statut_validation[key] ?? 0)
  );
  const analysisMax = Math.max(
    0,
    ...ANALYSIS_LABELS.map(([key]) => stats.par_statut_analyse[key] ?? 0)
  );
  const categoryMax = Math.max(
    0,
    ...stats.par_categorie.map(category => category.count)
  );
  const uploadsMax = Math.max(
    0,
    ...stats.uploads_par_mois.map(month => month.count)
  );
  const lifecycleMax = stats.par_cycle_de_vie
    ? Math.max(0, ...LIFECYCLE_ORDER.map(key => stats.par_cycle_de_vie![key] ?? 0))
    : 0;

  return (
    <div className="stats-overview">
      <dl className="stats-grid stats-summary" aria-label="Résumé">
        <div className="stat-card stat-card-compact">
          <dt>Documents actifs</dt>
          <dd className="stat-value">{stats.documents_actifs}</dd>
        </div>
        {stats.documents_supprimes !== null && (
          <div className="stat-card stat-card-compact">
            <dt>Documents supprimés</dt>
            <dd className="stat-value">{stats.documents_supprimes}</dd>
          </div>
        )}
        <div className="stat-card stat-card-compact">
          <dt>Taille totale</dt>
          <dd className="stat-value">
            {formatBytes(stats.taille_totale_octets)}
          </dd>
        </div>
        <div className="stat-card stat-card-compact">
          <dt>Sans analyse</dt>
          <dd className="stat-value">{stats.documents_sans_analyse}</dd>
        </div>
      </dl>

      <div className="stats-panels">
        <BarPanel title="Par catégorie">
          {stats.par_categorie.length === 0 ? (
              <EmptyState>Aucun document</EmptyState>
          ) : (
            stats.par_categorie.map(category => (
              <BarRow
                key={category.category_id ?? category.nom}
                label={category.nom}
                count={category.count}
                max={categoryMax}
              />
            ))
          )}
        </BarPanel>

        <BarPanel title="Statut de validation">
          {VALIDATION_LABELS.map(([key, label]) => (
            <BarRow
              key={key}
              label={label}
              count={stats.par_statut_validation[key] ?? 0}
              max={validationMax}
              status={key}
            />
          ))}
        </BarPanel>

        <BarPanel title="Statut d’analyse">
          {ANALYSIS_LABELS.map(([key, label]) => (
            <BarRow
              key={key}
              label={label}
              count={stats.par_statut_analyse[key] ?? 0}
              max={analysisMax}
              status={key}
            />
          ))}
        </BarPanel>

        {stats.par_cycle_de_vie && (
          <BarPanel title="Cycle de vie">
            {LIFECYCLE_ORDER.map(key => (
              <BarRow
                key={key}
                label={LIFECYCLE_LABELS[key]}
                count={stats.par_cycle_de_vie![key] ?? 0}
                max={lifecycleMax}
                status={key}
              />
            ))}
          </BarPanel>
        )}

        <BarPanel title="Uploads par mois">
          {stats.uploads_par_mois.length === 0 ? (
              <EmptyState>Aucun upload récent</EmptyState>
          ) : (
            stats.uploads_par_mois.map(month => (
              <BarRow
                key={month.mois}
                label={month.mois}
                count={month.count}
                max={uploadsMax}
              />
            ))
          )}
        </BarPanel>
      </div>

      <div className="stats-panels">
        <section className="stats-panel" aria-label="Documents récents">
          <h3>Documents récents</h3>
          {stats.documents_recents.length === 0 ? (
            <EmptyState>Aucun document récent</EmptyState>
          ) : (
            <ul className="stats-list">
              {stats.documents_recents.map(doc => (
                <li key={doc.id}>
                  <span className="stats-list-title">{doc.titre}</span>
                  <span className="stats-list-meta">
                    {formatDate(doc.date_creation)} ·{' '}
                    {doc.validation_status === 'validated'
                      ? 'Validé'
                      : doc.validation_status === 'rejected'
                        ? 'Rejeté'
                        : 'En attente'}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="stats-panel" aria-label="Activité récente">
          <h3>Activité récente</h3>
          {stats.activite_recente.length === 0 ? (
            <EmptyState>Aucune activité récente</EmptyState>
          ) : (
            <ul className="stats-list">
              {stats.activite_recente.map(event => (
                <li key={event.event_id}>
                  <span className="stats-list-title">
                    {historyActionLabel(event)}
                  </span>
                  <span className="stats-list-meta">
                    {formatDate(event.date_creation)}
                    {event.actor_id ? ` · ${event.actor_id}` : ''}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
