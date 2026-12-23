import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { AppNav } from './AppNav';
import { Icon } from './Icon';

export function WorkspaceHeader({ title }: { title?: string }) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  if (!user) return null;

  const isAdmin = user.role === 'ADMIN';
  const initials = `${user.prenom?.trim().charAt(0) ?? ''}${user.nom?.trim().charAt(0) ?? ''}`;

  return (
    <header className="dashboard-header">
      <div className="header-content">
        <div className="workspace-brand">
          <span className="brand-mark"><Icon name="archive" /></span>
          <span>SmartGED <span className="brand-ai">AI</span></span>
        </div>
        <div className="user-info">
          <div className="user-identity">
            <span className="user-initials" aria-hidden="true">{initials}</span>
            <div className="user-name">
              <strong>{user.prenom} {user.nom}</strong>
              <span>{user.email}</span>
            </div>
          </div>
          <span className={`role-badge ${isAdmin ? 'role-admin' : 'role-ged'}`}>
            {isAdmin ? 'ADMIN' : 'GED USER'}
          </span>
          <button type="button" className="btn btn-header" onClick={() => { logout(); navigate('/login'); }}>
            <Icon name="logout" /> Déconnexion
          </button>
        </div>
      </div>
      {title && <div className="workspace-heading"><h1>{title}</h1></div>}
      <AppNav />
    </header>
  );
}
