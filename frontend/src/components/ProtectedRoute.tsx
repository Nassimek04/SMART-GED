/** Composant pour protéger les routes nécessitant une authentification et un rôle spécifique */

import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import type { UserRole, Permission } from '../types';

interface ProtectedRouteProps {
  children: React.ReactNode;
  allowedRoles?: UserRole[];
  /** Permission requise en plus du rôle (Sprint 2) */
  requiredPermission?: Permission;
  fallback?: React.ReactNode;
}

export function ProtectedRoute({
  children,
  allowedRoles,
  requiredPermission,
  fallback,
}: ProtectedRouteProps) {
  const { isAuthenticated, isLoading, user, hasPermission } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="loading-screen" role="status" aria-label="Chargement en cours">
        <div className="spinner"></div>
        <p>Vérification de l'authentification...</p>
      </div>
    );
  }

  if (!isAuthenticated) {
    return fallback || <Navigate to="/login" replace state={{ from: location }} />;
  }

  if (allowedRoles && user && !allowedRoles.includes(user.role)) {
    return fallback || <Navigate to="/unauthorized" replace />;
  }

  if (
    requiredPermission &&
    user &&
    !(hasPermission ? hasPermission(requiredPermission) : false)
  ) {
    // Permission absente : refus (403 côté API, redirection côté UI)
    return fallback || <Navigate to="/unauthorized" replace />;
  }

  return <>{children}</>;
}

export function AdminRoute({ children }: { children: React.ReactNode }) {
  return <ProtectedRoute allowedRoles={['ADMIN']}>{children}</ProtectedRoute>;
}

export function GedUserRoute({ children }: { children: React.ReactNode }) {
  return <ProtectedRoute allowedRoles={['GED_USER']}>{children}</ProtectedRoute>;
}