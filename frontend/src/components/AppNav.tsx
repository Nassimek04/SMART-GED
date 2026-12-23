/** Barre de navigation principale (rendue dans les en-têtes des pages). */
import { Link, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { Icon, type IconName } from './Icon';
import type { Permission } from '../types';

export function AppNav() {
  const { user, hasPermission, permissions } = useAuth();
  const can = (permission: Permission) =>
    typeof hasPermission === 'function'
      ? hasPermission(permission)
      : Array.isArray(permissions) && permissions.includes(permission);
  const location = useLocation();
  if (!user) return null;
  const isAdmin = user.role === 'ADMIN';
  const links: Array<{ to: string; label: string; icon: IconName }> = [
    ...(isAdmin ? [{ to: '/admin', label: 'Tableau de bord', icon: 'dashboard' as const }] : []),
  ];
  if (can('documents:read')) {
    links.push({ to: isAdmin ? '/admin/documents' : '/documents', label: 'Documents', icon: 'file' });
  }
  if (isAdmin && can('categories:write')) {
    links.push({ to: '/admin/categories', label: 'Catégories', icon: 'folder' });
  }
  if (isAdmin) {
    links.push({ to: '/admin/users', label: 'Utilisateurs', icon: 'users' });
  }
  if (links.length === 0) return null;
  const isActive = (to: string) =>
    to === '/admin'
      ? location.pathname === '/admin'
      : location.pathname === to || location.pathname.startsWith(`${to}/`);
  return (
    <nav className="app-nav" aria-label="Navigation principale">
      <ul className="app-nav-links">
        {links.map(link => (
          <li key={link.to}>
            <Link
              to={link.to}
              className={`app-nav-link${isActive(link.to) ? ' app-nav-link-active' : ''}`}
              aria-current={isActive(link.to) ? 'page' : undefined}
            >
              <Icon name={link.icon} /> {link.label}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
