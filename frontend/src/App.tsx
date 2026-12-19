/** Application principale avec routing et gestion d'authentification */

import { useEffect } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { ToastProvider } from './components/Toast';
import { LoginPage } from './pages/LoginPage';
import { AdminDashboard } from './pages/AdminDashboard';
import { GedUserDashboard } from './pages/GedUserDashboard';
import { UsersPage } from './pages/UsersPage';
import { CategoriesPage } from './pages/CategoriesPage';
import { DocumentsPage } from './pages/DocumentsPage';
import { ProtectedRoute } from './components/ProtectedRoute';

function AppRoutes() {
  const { isAuthenticated, user, isLoading } = useAuth();
  const location = useLocation();

  // Gestion de la redirection après login
  useEffect(() => {
    if (isAuthenticated && user && (location.pathname === '/login' || location.pathname === '/')) {
      // Rediriger selon le rôle
      if (user.role === 'ADMIN') {
        window.location.href = '/admin';
      } else if (user.role === 'GED_USER') {
        window.location.href = '/documents';
      }
    }
  }, [isAuthenticated, user, location.pathname]);

  if (isLoading) {
    return (
      <div className="loading-screen" role="status" aria-label="Chargement de l'application">
        <div className="spinner"></div>
        <p>Chargement de SmartGED AI...</p>
      </div>
    );
  }

  return (
    <Routes>
      {/* Route publique : Login */}
      <Route path="/login" element={<LoginPage />} />

      {/* Routes protégées ADMIN */}
      <Route
        path="/admin/*"
        element={
          <ProtectedRoute allowedRoles={['ADMIN']}>
            <AdminDashboard />
          </ProtectedRoute>
        }
      />

      {/* Route gestion utilisateurs ADMIN */}
      <Route
        path="/admin/users"
        element={
          <ProtectedRoute allowedRoles={['ADMIN']}>
            <UsersPage />
          </ProtectedRoute>
        }
      />

      {/* Route gestion catégories ADMIN (Sprint 2) */}
      <Route
        path="/admin/categories"
        element={
          <ProtectedRoute allowedRoles={['ADMIN']} requiredPermission="categories:write">
            <CategoriesPage />
          </ProtectedRoute>
        }
      />

      {/* Route gestion documents ADMIN (Sprint 3) */}
      <Route
        path="/admin/documents"
        element={
          <ProtectedRoute allowedRoles={['ADMIN']} requiredPermission="documents:read">
            <DocumentsPage />
          </ProtectedRoute>
        }
      />

      {/* Route documents GED_USER (Sprint 3) */}
      <Route
        path="/documents"
        element={
          <ProtectedRoute allowedRoles={['GED_USER']} requiredPermission="documents:read">
            <DocumentsPage />
          </ProtectedRoute>
        }
      />

      {/* Routes protégées GED_USER */}
      <Route
        path="/documents/*"
        element={
          <ProtectedRoute allowedRoles={['GED_USER']}>
            <GedUserDashboard />
          </ProtectedRoute>
        }
      />

      {/* Redirection racine selon authentification */}
      <Route
        path="/"
        element={
          isAuthenticated && user
            ? user.role === 'ADMIN'
              ? <Navigate to="/admin" replace />
              : user.role === 'GED_USER'
              ? <Navigate to="/documents" replace />
              : <Navigate to="/login" replace />
            : <Navigate to="/login" replace />
          }
      />

      {/* 404 */}
      <Route path="*" element={<Navigate to="/login" replace />} />
    </Routes>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <ToastProvider>
          <AppRoutes />
        </ToastProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}