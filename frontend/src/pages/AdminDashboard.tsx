/** Tableau de bord administrateur : accès rapides + statistiques réelles. */

import { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { DashboardLink } from '../components/DashboardLink';
import { Icon } from '../components/Icon';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { apiClient } from '../api/client';

export function AdminDashboard() {
  const { user, hasPermission } = useAuth();
  const [stats, setStats] = useState<{ users: number | null; documents: number | null }>({ users: null, documents: null });

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [users, documents] = await Promise.all([
          apiClient.listUsers(1, 1),
          apiClient.listDocuments(1, 1),
        ]);
        if (!cancelled) setStats({ users: users.total, documents: documents.total });
      } catch {
        /* Statistiques indisponibles : affichage « — » conservé. */
      }
    })();
    return () => { cancelled = true; };
  }, []);

  if (!user) {
    return null;
  }

  return (
    <div className="admin-dashboard">
      <WorkspaceHeader title="Espace Administrateur" />
      <main className="dashboard-content">
        <dl className="stats-grid" aria-label="Statistiques">
          <div className="stat-card">
            <dt><span className="tile-icon"><Icon name="users" /></span> Utilisateurs</dt>
            <dd className="stat-value">{stats.users ?? '—'}</dd>
          </div>
          <div className="stat-card">
            <dt><span className="tile-icon"><Icon name="file" /></span> Documents</dt>
            <dd className="stat-value">{stats.documents ?? '—'}</dd>
          </div>
        </dl>

        <section className="workspace-section" aria-labelledby="sections-title">
          <h2 id="sections-title">Accès rapides</h2>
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
