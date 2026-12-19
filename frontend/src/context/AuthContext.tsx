/** Contexte d'authentification global pour l'application */

import { createContext, useContext, useState, useEffect, type ReactNode } from 'react';
import { apiClient } from '../api/client';
import type { UserResponse, AuthContextType, Permission } from '../types';

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [permissions, setPermissions] = useState<Permission[]>([]);

  // Vérifier si un token existe en mémoire au chargement
  useEffect(() => {
    // Pour cette première version, on ne persiste pas le token
    // Après rechargement, l'utilisateur doit se reconnecter
    // TODO: Implémenter une stratégie de persistance sécurisée (httpOnly cookie, etc.)
    setIsLoading(false);
  }, []);

  // Efface la session en mémoire (logout ou erreur d'authentification)
  const clearSession = () => {
    setToken(null);
    setUser(null);
    setIsAuthenticated(false);
    setPermissions([]);
    apiClient.setToken(null);
  };

  const login = async (email: string, password: string) => {
    setIsLoading(true);
    try {
      const response = await apiClient.login({ email, password });
      const { access_token } = response;

      setToken(access_token);
      apiClient.setToken(access_token);

      // Récupérer les infos utilisateur
      const userData = await apiClient.getMe();
      setUser(userData);
      setIsAuthenticated(true);

      // Récupérer les permissions de l'utilisateur connecté (Sprint 2).
      // Un échec de chargement des permissions ne doit pas bloquer le login :
      // l'utilisateur est alors simplement sans permission (hasPermission=false).
      try {
        const permissionsResponse = await apiClient.getMyPermissions();
        setPermissions(permissionsResponse?.permissions ?? []);
      } catch {
        setPermissions([]);
      }
    } catch (error) {
      clearSession();
      throw error;
    } finally {
      setIsLoading(false);
    }
  };

  const logout = () => {
    clearSession();
  };

  const hasPermission = (permission: Permission): boolean =>
    permissions.includes(permission);

  const value: AuthContextType = {
    user,
    token,
    isAuthenticated,
    isLoading,
    permissions,
    hasPermission,
    login,
    logout,
  };

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextType {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth doit être utilisé au sein d\'un AuthProvider');
  }
  return context;
}

// Export AuthContext pour LoginPage
export { AuthContext };