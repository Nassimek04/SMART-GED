/** Espace GED_USER : statistiques de ses documents + accès rapides. */

import { useCallback, useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { DashboardLink } from '../components/DashboardLink';
import { StatsPanel } from '../components/StatsPanel';
import { apiClient, ApiError } from '../api/client';
import type { DashboardStatsResponse } from '../types';

export function GedUserDashboard() {
  const { user, hasPermission } = useAuth();
  const [stats, setStats] = useState<DashboardStatsResponse | null>(null);
  const [statsLoading, setStatsLoading] = useState(true);
  const [statsError, setStatsError] = useState<string | null>(null);

  const loadStats = useCallback(async () => {
    if (!hasPermission('documents:read')) {
      setStatsLoading(false);
      return;
    }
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
  }, [hasPermission]);

  useEffect(() => {
    void loadStats();
  }, [loadStats]);

  if (!user) {
    return null;
  }

  return (
    <div className="ged-dashboard">
      <WorkspaceHeader title="Espace Documents" />
      <main className="dashboard-content">
        {hasPermission('documents:read') && (
          <section className="workspace-section" aria-labelledby="stats-title">
            <h2 id="stats-title">Mes documents en chiffres</h2>
            <StatsPanel
              stats={stats}
              loading={statsLoading}
              error={statsError}
              onRetry={() => void loadStats()}
            />
          </section>
        )}
        {hasPermission('documents:read') && <div className="nav-cards nav-cards-single">
          <DashboardLink to="/documents" icon="file" title="Mes documents"
            description="Consulter vos fichiers, suivre leurs versions et vérifier leurs métadonnées."
            action="Ouvrir mes documents" />
        </div>}
      </main>
    </div>
  );
}
