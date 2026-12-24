/** Page de connexion avec validation, état de chargement et gestion d'erreurs */

import { useState, useContext } from 'react';
import { AuthContext } from '../context/AuthContext';
import { Icon } from '../components/Icon';
import { Button, Input } from '../components/ui';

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
        <div className="login-card">
          <div className="login-brand"><span className="brand-mark"><Icon name="archive" /></span>SmartGED AI</div>
          <h1 className="login-title">Connexion à votre espace</h1>
          <p className="login-subtitle">Utilisez les identifiants de votre compte SmartGED.</p>

          {error && !invalidField && (
            <div className="alert alert-error" role="alert">
              <Icon name="alert" />
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} noValidate>
            <Input id="email" label="Email" type="email" value={email}
              onChange={event => setEmail(event.target.value)} autoComplete="email"
              disabled={isLoading} error={invalidField === 'email' ? error : null} required />
            <Input id="password" label="Mot de passe" type={showPassword ? 'text' : 'password'}
              value={password} onChange={event => setPassword(event.target.value)}
              autoComplete="current-password" disabled={isLoading}
              hint="Minimum 12 caractères" error={invalidField === 'password' ? error : null}
              required minLength={12} maxLength={128}
              labelAction={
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
              }
            />
            <Button type="submit" className="btn-full" loading={isLoading}>
              {isLoading ? 'Connexion en cours...' : <>Se connecter <Icon name="arrow" /></>}
            </Button>
          </form>

          <p className="login-footer">
            Gestion électronique des documents
          </p>
        </div>
        <div className="login-art">
          <p className="login-kicker">Gestion documentaire</p>
          <h2>Du dépôt à la validation.</h2>
          <p>Un espace pour classer vos documents, vérifier leurs métadonnées et retrouver l’historique des décisions.</p>
          <ol className="login-workflow">
            <li><Icon name="upload" /><span>Importer un document</span></li>
            <li><Icon name="search" /><span>Examiner les suggestions de l’IA</span></li>
            <li><Icon name="verify" /><span>Valider les métadonnées</span></li>
          </ol>
        </div>
      </div>
    </main>
  );
}
