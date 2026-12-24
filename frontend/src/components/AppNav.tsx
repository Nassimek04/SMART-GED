/** Barre de navigation principale (rendue dans les en-têtes des pages). */
import { Link, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Icon, type IconName } from './Icon';
import type { Permission } from '../types';

export function AppNav({ onNavigate }: { onNavigate?: () => void }) {
  const { user, hasPermission, permissions } = useAuth();
  const can = (permission: Permission) =>
    typeof hasPermission === 'function'
      ? hasPermission(permission)
      : Array.isArray(permissions) && permissions.includes(permission);
  const location = useLocation();
  const aiView = new URLSearchParams(location.search).get('vue') === 'ia';
  if (!user) return null;
  const isAdmin = user.role === 'ADMIN';
  const links: Array<{ to: string; label: string; icon: IconName }> = [
    ...(isAdmin ? [{ to: '/admin', label: 'Tableau de bord', icon: 'dashboard' as const }] : []),
  ];
  if (can('documents:read')) {
    const documentsPath = isAdmin ? '/admin/documents' : '/documents';
    links.push(
      { to: documentsPath, label: 'Documents', icon: 'file' },
      { to: `${documentsPath}?vue=ia`, label: 'Centre IA', icon: 'verify' },
    );
  }
  if (isAdmin && can('categories:write')) {
    links.push({ to: '/admin/categories', label: 'Catégories', icon: 'folder' });
  }
  if (isAdmin) {
    links.push({ to: '/admin/users', label: 'Utilisateurs', icon: 'users' });
  }
  if (links.length === 0) return null;
  const isActive = (to: string) => {
    const [path, query] = to.split('?');
    if (path === '/admin') return location.pathname === path;
    if (path.endsWith('/documents')) {
      return (location.pathname === path || location.pathname.startsWith(`${path}/`))
        && aiView === Boolean(query);
    }
    return location.pathname === path || location.pathname.startsWith(`${path}/`);
  };
  return (
    <nav className="app-nav" aria-label="Navigation principale">
      <ul className="app-nav-links">
        {links.map(link => (
          <li key={link.to}>
            <Link
              to={link.to}
              className={`app-nav-link${isActive(link.to) ? ' app-nav-link-active' : ''}`}
              aria-current={isActive(link.to) ? 'page' : undefined}
              onClick={onNavigate}
              aria-label={link.label}
              title={link.label}
            >
              <Icon name={link.icon} /> <span className="nav-label">{link.label}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
