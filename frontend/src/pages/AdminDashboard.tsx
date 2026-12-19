/** Page d'administration temporaire pour les ADMIN */

import { useAuth } from '../context/AuthContext';
import { useNavigate } from 'react-router-dom';

export function AdminDashboard() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate('/login');
  };

  if (!user) {
    return null;
  }

  return (
    <div className="admin-dashboard">
      <header className="dashboard-header">
        <div className="header-content">
          <h1>Espace Administrateur</h1>
          <div className="user-info">
            <span>{user.prenom} {user.nom} ({user.email})</span>
            <span className="role-badge role-admin">ADMIN</span>
            <button onClick={handleLogout} className="btn btn-secondary">
              Déconnexion
            </button>
          </div>
        </div>
      </header>

      <main className="dashboard-content">
        <section className="dashboard-section">
          <h2>Gestion des utilisateurs</h2>
          <p className="coming-soon">Interface de gestion des utilisateurs à venir</p>
          <div className="action-buttons">
            <button className="btn btn-primary" disabled>Créer un utilisateur</button>
            <button
              className="btn btn-secondary"
              onClick={() => navigate('/admin/users')}
            >
              Lister les utilisateurs
            </button>
          </div>
        </section>

        <section className="dashboard-section">
          <h2>Gestion des catégories</h2>
          <p className="coming-soon">
            Catégories de documents et leurs champs dynamiques
          </p>
          <div className="action-buttons">
            <button
              className="btn btn-primary"
              onClick={() => navigate('/admin/categories')}
            >
              Gérer les catégories
            </button>
          </div>
        </section>

        <section className="dashboard-section">
          <h2>Gestion des documents</h2>
          <p className="coming-soon">
            Documents de la GED : upload, versions et téléchargements
          </p>
          <div className="action-buttons">
            <button
              className="btn btn-primary"
              onClick={() => navigate('/admin/documents')}
            >
              Gérer les documents
            </button>
          </div>
        </section>

        <section className="dashboard-section">
          <h2>Gestion des comptes</h2>
          <p className="coming-soon">Interface de gestion des comptes à venir</p>
          <div className="action-buttons">
            <button className="btn btn-primary" disabled>Activer un compte</button>
            <button className="btn btn-secondary" disabled>Désactiver un compte</button>
            <button className="btn btn-warning" disabled>Réinitialiser mot de passe</button>
          </div>
        </section>

        <section className="dashboard-section">
          <h2>Statistiques système</h2>
          <div className="stats-grid">
            <div className="stat-card">
              <h3>Utilisateurs totaux</h3>
              <p className="stat-value">—</p>
            </div>
            <div className="stat-card">
              <h3>Administrateurs actifs</h3>
              <p className="stat-value">—</p>
            </div>
            <div className="stat-card">
              <h3>Comptes actifs</h3>
              <p className="stat-value">—</p>
            </div>
          </div>
        </section>
      </main>
    </div>
  );
}