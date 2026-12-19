/** Page GED User temporaire pour les utilisateurs GED_USER */

import { useAuth } from '../context/AuthContext';
import { useNavigate } from 'react-router-dom';

export function GedUserDashboard() {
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
    <div className="ged-dashboard">
      <header className="dashboard-header">
        <div className="header-content">
          <h1>Espace Documents</h1>
          <div className="user-info">
            <span>{user.prenom} {user.nom} ({user.email})</span>
            <span className="role-badge role-ged">GED USER</span>
            <button onClick={handleLogout} className="btn btn-secondary">
              Déconnexion
            </button>
          </div>
        </div>
      </header>

      <main className="dashboard-content">
        <section className="dashboard-section">
          <h2>Mes documents</h2>
          <p className="coming-soon">Interface de consultation des documents à venir</p>
          <div className="action-buttons">
            <button className="btn btn-primary" disabled>Nouveau document</button>
            <button className="btn btn-secondary" disabled>Importer</button>
          </div>
        </section>

        <section className="dashboard-section">
          <h2>Recherche</h2>
          <p className="coming-soon">Recherche plein texte et filtres à venir</p>
          <div className="search-placeholder">
            <input
              type="search"
              placeholder="Rechercher un document..."
              disabled
              className="search-input"
            />
          </div>
        </section>

        <section className="dashboard-section">
          <h2>Mes favoris</h2>
          <p className="coming-soon">Documents favoris à venir</p>
        </section>
      </main>
    </div>
  );
}