/** Contexte d'authentification global pour l'application */

import { createContext, useContext, useState, useEffect, type ReactNode } from 'react';
import { apiClient } from '../api/client';
import type { UserResponse, AuthContextType, Permission } from '../types';

const AuthContext = createContext<AuthContextType | undefined>(undefined);

export const TOKEN_KEY = 'smartged_token';

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserResponse | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [permissions, setPermissions] = useState<Permission[]>([]);

  // Le token est conservé dans sessionStorage (portée de l'onglet) afin
  // qu'un rechargement ne déconnecte pas l'utilisateur. La session est
  // revalidée auprès du backend (getMe) à chaque restauration.
  useEffect(() => {
    let stored: string | null = null;
    try { stored = sessionStorage.getItem(TOKEN_KEY); } catch { stored = null; }
    if (!stored) {
      setIsLoading(false);
      return;
    }
    void (async () => {
      try {
        apiClient.setToken(stored);
        const me = await apiClient.getMe();
        if (!me) throw new Error('Session invalide');
        setToken(stored);
        setUser(me);
        setIsAuthenticated(true);
        try {
          const permissionsResponse = await apiClient.getMyPermissions();
          setPermissions(permissionsResponse?.permissions ?? []);
        } catch {
          setPermissions([]);
        }
      } catch {
        setToken(null);
        setUser(null);
        setIsAuthenticated(false);
        setPermissions([]);
        apiClient.setToken(null);
        try { sessionStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  // Efface la session en mémoire (logout ou erreur d'authentification)
  const clearSession = () => {
    setToken(null);
    setUser(null);
    setIsAuthenticated(false);
    setPermissions([]);
    apiClient.setToken(null);
    try { sessionStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
  };

  const login = async (email: string, password: string) => {
    setIsLoading(true);
    try {
      const response = await apiClient.login({ email, password });
      const { access_token } = response;

      setToken(access_token);
      apiClient.setToken(access_token);
      try { sessionStorage.setItem(TOKEN_KEY, access_token); } catch { /* ignore */ }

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