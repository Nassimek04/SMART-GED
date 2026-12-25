/** Tableau de bord administrateur : statistiques réelles + accès rapides. */

import { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { DashboardLink } from '../components/DashboardLink';
import { Icon } from '../components/Icon';
import { StatsPanel } from '../components/StatsPanel';
import { WorkspaceHeader, WorkspacePageHeader } from '../components/WorkspaceHeader';
import { Card, PageHeader } from '../components/ui';
import { apiClient, ApiError } from '../api/client';
import type { DashboardStatsResponse } from '../types';

export function AdminDashboard() {
  const { user, hasPermission } = useAuth();
  const [userCount, setUserCount] = useState<number | null>(null);
  const [userCountUnavailable, setUserCountUnavailable] = useState(false);
  const [stats, setStats] = useState<DashboardStatsResponse | null>(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsError, setStatsError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const users = await apiClient.listUsers(1, 1);
        if (!cancelled) setUserCount(users.total);
      } catch {
        if (!cancelled) setUserCountUnavailable(true);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const loadStats = useCallback(async () => {
    setStatsLoading(true);
    setStatsError(null);
    try {
      const data = await apiClient.getDashboardStats();
      setStats(data);
    } catch (err) {
      setStatsError(
        err instanceof ApiError
          ? err.message
          : 'Statistiques indisponibles pour le moment.'
      );
    } finally {
      setStatsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadStats();
  }, [loadStats]);

  if (!user) {
    return null;
  }

  return (
    <div className="admin-dashboard">
      <WorkspaceHeader />
      <main className="dashboard-content">
        <WorkspacePageHeader title="Espace Administrateur" />
        <dl className="stats-grid" aria-label="Statistiques">
          <Card className="stat-card">
            <dt><span className="tile-icon"><Icon name="users" /></span> Utilisateurs</dt>
            <dd className="stat-value">{userCount ?? '—'}</dd>
            {userCountUnavailable && <dd className="stat-unavailable">Nombre indisponible</dd>}
          </Card>
          <Card className="stat-card">
            <dt><span className="tile-icon"><Icon name="file" /></span> Documents</dt>
            <dd className="stat-value">{!statsLoading && !statsError ? stats?.total_documents ?? '—' : '—'}</dd>
          </Card>
        </dl>

        <section className="workspace-section" aria-labelledby="stats-title">
          <PageHeader id="stats-title" title="Aperçu de l’espace" />
          <StatsPanel
            stats={stats}
            loading={statsLoading}
            error={statsError}
            onRetry={() => void loadStats()}
          />
        </section>

        <section className="workspace-section" aria-labelledby="sections-title">
          <PageHeader id="sections-title" title="Accès rapides" />
          <div className="nav-cards">
            {hasPermission('documents:read') && <DashboardLink to="/admin/documents" icon="file" title="Documents"
              description="Ajouter des fichiers, suivre leurs versions et vérifier leurs métadonnées."
              action="Ouvrir les documents" />}
            {hasPermission('categories:write') && <DashboardLink to="/admin/categories" icon="folder" title="Catégories"
              description="Organiser les documents et définir les champs de chaque catégorie."
              action="Gérer les catégories" />}
            <DashboardLink to="/admin/users" icon="users" title="Utilisateurs et comptes"
              description="Créer des comptes, gérer les accès et réinitialiser les mots de passe."
              action="Gérer les utilisateurs" />
          </div>
        </section>
      </main>
    </div>
  );
}
