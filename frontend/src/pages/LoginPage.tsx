/** Page de connexion avec validation, état de chargement et gestion d'erreurs */

import { useState, useContext } from 'react';
import { AuthContext } from '../context/AuthContext';

export function LoginPage() {
  const authContext = useContext(AuthContext);
  if (!authContext) {
    throw new Error('LoginPage doit être utilisé au sein d\'un AuthProvider');
  }
  const { login } = authContext;

  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const validateForm = (): boolean => {
    if (!email.trim()) {
      setError('L\'email est requis');
      return false;
    }
    if (!password) {
      setError('Le mot de passe est requis');
      return false;
    }
    if (password.length < 12) {
      setError('Le mot de passe doit contenir au moins 12 caractères');
      return false;
    }
    if (password.length > 128) {
      setError('Le mot de passe ne doit pas dépasser 128 caractères');
      return false;
    }
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(email)) {
      setError('Format d\'email invalide');
      return false;
    }
    return true;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!validateForm()) {
      return;
    }

    setIsLoading(true);

    try {
      await login(email.trim(), password);
      // La redirection est gérée par un effet dans App.tsx
    } catch (err) {
      if (err instanceof Error && 'status' in err) {
        const apiErr = err as { status: number; message: string };
        switch (apiErr.status) {
          case 401:
            setError('Identifiants invalides');
            break;
          case 422:
            setError('Données invalides (email ou mot de passe)');
            break;
          case 503:
            setError('Service temporairement indisponible. Réessayez plus tard.');
            break;
          default:
            setError(apiErr.message || 'Erreur lors de la connexion');
        }
      } else if (err instanceof TypeError && err.message.includes('NetworkError')) {
        setError('Impossible de joindre le serveur. Vérifiez votre connexion.');
      } else {
        setError('Erreur inattendue. Réessayez plus tard.');
      }
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="login-page">
      <div className="login-container">
        <div className="login-card">
          <h1 className="login-title">SmartGED AI</h1>
          <p className="login-subtitle">Connexion administrateur</p>

          {error && (
            <div className="alert alert-error" role="alert">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} noValidate>
            <div className="form-group">
              <label htmlFor="email">Email</label>
              <input
                type="email"
                id="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="admin@smartged.ai"
                autoComplete="email"
                disabled={isLoading}
                required
              />
            </div>

            <div className="form-group">
              <div className="password-wrapper">
                <label htmlFor="password">Mot de passe</label>
                <button
                  type="button"
                  className="toggle-password"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? 'Masquer le mot de passe' : 'Afficher le mot de passe'}
                >
                  {showPassword ? '🙈' : '👁️'}
                </button>
              </div>
              <input
                type={showPassword ? 'text' : 'password'}
                id="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                autoComplete="current-password"
                disabled={isLoading}
                required
                minLength={12}
                maxLength={128}
              />
              <p className="form-hint">Minimum 12 caractères</p>
            </div>

            <button
              type="submit"
              className="btn btn-primary btn-full"
              disabled={isLoading}
            >
              {isLoading ? 'Connexion en cours...' : 'Se connecter'}
            </button>
          </form>

          <p className="login-footer">
            SmartGED AI - Système intelligent de gestion électronique des documents
          </p>
        </div>
      </div>
    </div>
  );
}