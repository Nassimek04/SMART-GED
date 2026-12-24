import { useId, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { AppNav } from './AppNav';
import { Icon } from './Icon';
import { Button, PageHeader } from './ui';

export function WorkspaceHeader() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const mobileToggle = useRef<HTMLButtonElement>(null);
  const sidebarId = useId();
  if (!user) return null;

  const isAdmin = user.role === 'ADMIN';
  const initials = `${user.prenom?.trim().charAt(0) ?? ''}${user.nom?.trim().charAt(0) ?? ''}`;

  const collapseLabel = collapsed ? 'Étendre le menu' : 'Réduire le menu';

  return (
    <header className={`workspace-shell${collapsed ? ' workspace-collapsed' : ''}`}>
      <div className="mobile-topbar">
        <Button ref={mobileToggle} variant="secondary" className="shell-control"
          aria-label={mobileOpen ? 'Fermer le menu' : 'Ouvrir le menu'}
          aria-expanded={mobileOpen} aria-controls={sidebarId}
          onClick={() => setMobileOpen(!mobileOpen)}>
          <Icon name={mobileOpen ? 'close' : 'menu'} />
        </Button>
        <span>SmartGED <span className="brand-ai">AI</span></span>
      </div>
      <div id={sidebarId} className={`workspace-sidebar${mobileOpen ? ' workspace-sidebar-open' : ''}`}
        onKeyDown={event => {
          if (event.key === 'Escape' && mobileOpen && mobileToggle.current?.getClientRects().length) {
            setMobileOpen(false);
            mobileToggle.current.focus();
          }
        }}>
        <div className="sidebar-brand">
          <span className="brand-mark"><Icon name="archive" /></span>
          <span className="brand-text">SmartGED <span className="brand-ai">AI</span></span>
        </div>
        <Button variant="secondary" className="shell-control sidebar-toggle" aria-label={collapseLabel}
          title={collapseLabel} aria-expanded={!collapsed} aria-controls={`${sidebarId}-navigation`}
          onClick={() => setCollapsed(!collapsed)}>
          <Icon name={collapsed ? 'chevron-right' : 'chevron-left'} />
        </Button>
        <div id={`${sidebarId}-navigation`} className="sidebar-navigation">
          <span className="sidebar-caption" aria-hidden="true">Espace de travail</span>
          <AppNav onNavigate={() => {
            if (mobileOpen && mobileToggle.current?.getClientRects().length) mobileToggle.current.focus();
            setMobileOpen(false);
          }} />
        </div>
        <details className="sidebar-profile">
          <summary className="user-identity" aria-label={`Profil : ${user.prenom} ${user.nom}`}
            title="Profil et déconnexion">
            <span className="user-initials" aria-hidden="true">{initials}</span>
            <span className="user-name"><strong>{user.prenom} {user.nom}</strong><span>{user.email}</span></span>
            <Icon name="chevron-right" />
          </summary>
          <div className="profile-actions">
            <span className={`role-badge ${isAdmin ? 'role-admin' : 'role-ged'}`}>
              {isAdmin ? 'ADMIN' : 'GED USER'}
            </span>
            <Button variant="secondary" className="shell-control" aria-label="Déconnexion" title="Déconnexion"
              onClick={() => { logout(); navigate('/login'); }}>
              <Icon name="logout" /> <span className="logout-label">Déconnexion</span>
            </Button>
          </div>
        </details>
      </div>
    </header>
  );
}

export function WorkspacePageHeader({ title }: { title: string }) {
  return (
    <PageHeader title={title} level={1}>
      <nav className="workspace-breadcrumb" aria-label="Fil d’Ariane">
        <Link to="/">Accueil</Link>
        <Icon name="chevron-right" />
        <span aria-current="page">Vue d’ensemble</span>
      </nav>
    </PageHeader>
  );
}
