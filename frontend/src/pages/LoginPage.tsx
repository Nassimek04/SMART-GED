/** Page de connexion avec validation, état de chargement et gestion d'erreurs */

import { useState, useContext } from 'react';
import { AuthContext } from '../context/AuthContext';
import { Icon } from '../components/Icon';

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
  const [invalidField, setInvalidField] = useState<'email' | 'password' | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const validateForm = (): boolean => {
    const invalid = (field: 'email' | 'password', message: string) => {
      setInvalidField(field);
      setError(message);
      document.getElementById(field)?.focus();
      return false;
    };
    if (!email.trim()) return invalid('email', "L'email est requis");
    if (!password) return invalid('password', 'Le mot de passe est requis');
    if (password.length < 12) return invalid('password', 'Le mot de passe doit contenir au moins 12 caractères');
    if (password.length > 128) return invalid('password', 'Le mot de passe ne doit pas dépasser 128 caractères');
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(email)) return invalid('email', "Format d'email invalide");
    return true;
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isLoading) return;
    setError(null);
    setInvalidField(null);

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
    <main className="login-page">
      <div className="login-container">
        <div className="login-art" aria-hidden="true">
          <div className="archive-illustration">
            <div className="archive-folder archive-folder-back" />
            <div className="archive-folder archive-folder-middle" />
            <div className="archive-sheet" />
            <div className="archive-folder archive-folder-front"><Icon name="archive" /></div>
          </div>
        </div>
        <div className="login-card">
          <span className="brand-mark"><Icon name="archive" /></span>
          <h1 className="login-title">SmartGED AI</h1>
          <p className="login-subtitle">Connexion administrateur</p>

          {error && !invalidField && (
            <div className="alert alert-error" role="alert">
              <Icon name="alert" />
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
                aria-invalid={invalidField === 'email' || undefined}
                aria-describedby={invalidField === 'email' ? 'email-error' : undefined}
                required
              />
              {invalidField === 'email' && <p className="field-error" id="email-error" role="alert">{error}</p>}
            </div>

            <div className="form-group">
              <div className="password-wrapper">
                <label htmlFor="password">Mot de passe</label>
                <button
                  type="button"
                  className="toggle-password"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? 'Masquer le mot de passe' : 'Afficher le mot de passe'}
                  aria-controls="password"
                  disabled={isLoading}
                >
                  {showPassword ? 'Masquer' : 'Afficher'}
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
                aria-invalid={invalidField === 'password' || undefined}
                aria-describedby={invalidField === 'password' ? 'password-hint password-error' : 'password-hint'}
                required
                minLength={12}
                maxLength={128}
              />
              <p className="form-hint" id="password-hint">Minimum 12 caractères</p>
              {invalidField === 'password' && <p className="field-error" id="password-error" role="alert">{error}</p>}
            </div>

            <button
              type="submit"
              className="btn btn-primary btn-full"
              disabled={isLoading}
            >
              {isLoading ? <><span className="spinner-small" aria-hidden="true" /> Connexion en cours...</> : <>Se connecter <Icon name="arrow" /></>}
            </button>
          </form>

          <p className="login-footer">
            Gestion électronique des documents
          </p>
        </div>
      </div>
    </main>
  );
}
