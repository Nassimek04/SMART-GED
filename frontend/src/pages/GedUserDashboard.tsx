import { useAuth } from '../context/AuthContext';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { DashboardLink } from '../components/DashboardLink';

export function GedUserDashboard() {
  const { user, hasPermission } = useAuth();

  if (!user) {
    return null;
  }

  return (
    <div className="ged-dashboard">
      <WorkspaceHeader title="Espace Documents" />
      <main className="dashboard-content">
        {hasPermission('documents:read') && <div className="nav-cards nav-cards-single">
          <DashboardLink to="/documents" icon="file" title="Mes documents"
            description="Consulter vos fichiers, suivre leurs versions et vérifier leurs métadonnées."
            action="Ouvrir mes documents" />
        </div>}
      </main>
    </div>
  );
}
