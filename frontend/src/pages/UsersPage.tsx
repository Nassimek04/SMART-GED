/** Page de gestion des utilisateurs pour les administrateurs */

import React, { useState, useEffect, useCallback } from 'react';
import { useAuth } from '../context/AuthContext';
import { apiClient, ApiError } from '../api/client';
import { useToast } from '../components/Toast';
import type { UserResponse, UserUpdateRequest, UserRole } from '../types';

interface UserFormData {
  nom: string;
  prenom: string;
  email: string;
  password: string;
  confirmPassword: string;
}

interface ResetPasswordFormData {
  newPassword: string;
  confirmPassword: string;
}

export function UsersPage() {
  const { user } = useAuth();
  const { showToast } = useToast();

  // État de la liste
  const [users, setUsers] = useState<UserResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Modal création
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [createForm, setCreateForm] = useState<UserFormData>({
    nom: '',
    prenom: '',
    email: '',
    password: '',
    confirmPassword: '',
  });
  const [createLoading, setCreateLoading] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  // Modal modification
  const [editingUser, setEditingUser] = useState<UserResponse | null>(null);
  const [editForm, setEditForm] = useState<UserUpdateRequest>({});
  const [editLoading, setEditLoading] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);

  // Modal reset password
  const [resetPasswordUser, setResetPasswordUser] = useState<UserResponse | null>(null);
  const [resetForm, setResetForm] = useState<ResetPasswordFormData>({
    newPassword: '',
    confirmPassword: '',
  });
  const [resetLoading, setResetLoading] = useState(false);
  const [resetError, setResetError] = useState<string | null>(null);

  // Modal confirmation
  const [confirmAction, setConfirmAction] = useState<{
    type: 'activate' | 'deactivate' | 'delete';
    user: UserResponse;
  } | null>(null);
  const [confirmLoading, setConfirmLoading] = useState(false);

  // Chargement des comptes pour affichage statut
  const [comptesStatus, setComptesStatus] = useState<Record<string, { actif: boolean; derniere_connexion: string | null }>>({});

  // Chargement initial
  const loadUsers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.listUsers(page, pageSize);
      setUsers(data.items);
      setTotal(data.total);
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Erreur lors du chargement';
      setError(message);
      showToast('error', message);
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, showToast]);

  // Chargement des statuts des comptes
  const loadComptesStatus = useCallback(async (userIds: string[]) => {
    try {
      const statuses: Record<string, { actif: boolean; derniere_connexion: string | null }> = {};
      for (const userId of userIds) {
        try {
          const compte = await apiClient.getCompte(userId);
          statuses[userId] = { actif: compte.actif, derniere_connexion: compte.derniere_connexion };
        } catch {
          statuses[userId] = { actif: false, derniere_connexion: null };
        }
      }
      setComptesStatus(statuses);
    } catch {
      // Échec silencieux pour les statuts
    }
  }, []);

  // Chargement initial
  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  useEffect(() => {
    if (users.length > 0) {
      loadComptesStatus(users.map(u => u.id));
    }
  }, [users, loadComptesStatus]);

  // Gestion du formulaire création
  const handleCreateChange = (field: keyof UserFormData, value: string) => {
    setCreateForm(prev => ({ ...prev, [field]: value }));
    if (field === 'password' || field === 'confirmPassword') {
      setCreateError(null);
    }
  };

  const validateCreateForm = (): boolean => {
    if (!createForm.nom.trim()) {
      setCreateError('Le nom est requis');
      return false;
    }
    if (!createForm.prenom.trim()) {
      setCreateError('Le prénom est requis');
      return false;
    }
    if (!createForm.email.trim()) {
      setCreateError('L\'email est requis');
      return false;
    }
    const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    if (!emailRegex.test(createForm.email)) {
      setCreateError('Format d\'email invalide');
      return false;
    }
    if (!createForm.password) {
      setCreateError('Le mot de passe est requis');
      return false;
    }
    if (createForm.password.length < 12 || createForm.password.length > 128) {
      setCreateError('Le mot de passe doit contenir entre 12 et 128 caractères');
      return false;
    }
    if (createForm.password !== createForm.confirmPassword) {
      setCreateError('Les mots de passe ne correspondent pas');
      return false;
    }
    return true;
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateCreateForm()) return;

    setCreateLoading(true);
    setCreateError(null);
    try {
      await apiClient.createUser({
        nom: createForm.nom.trim(),
        prenom: createForm.prenom.trim(),
        email: createForm.email.trim().toLowerCase(),
        password: createForm.password,
      });
      showToast('success', 'Utilisateur créé avec succès');
      setShowCreateModal(false);
      setCreateForm({ nom: '', prenom: '', email: '', password: '', confirmPassword: '' });
      loadUsers();
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Erreur lors de la création';
      setCreateError(message);
      showToast('error', message);
    } finally {
      setCreateLoading(false);
    }
  };

  // Gestion édition
  const handleEditClick = (user: UserResponse) => {
    setEditingUser(user);
    setEditForm({ nom: user.nom, prenom: user.prenom, email: user.email });
    setEditError(null);
  };

  const handleEditChange = (field: keyof UserUpdateRequest, value: string) => {
    setEditForm(prev => ({ ...prev, [field]: value }));
    setEditError(null);
  };

  const validateEditForm = (): boolean => {
    if (editForm.nom !== undefined && !editForm.nom.trim()) {
      setEditError('Le nom ne peut pas être vide');
      return false;
    }
    if (editForm.prenom !== undefined && !editForm.prenom.trim()) {
      setEditError('Le prénom ne peut pas être vide');
      return false;
    }
    if (editForm.email !== undefined) {
      if (!editForm.email.trim()) {
        setEditError('L\'email est requis');
        return false;
      }
      const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
      if (!emailRegex.test(editForm.email)) {
        setEditError('Format d\'email invalide');
        return false;
      }
    }
    return true;
  };

  const handleEditSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateEditForm()) return;
    if (!editingUser) return;

    setEditLoading(true);
    setEditError(null);
    try {
      const updateData: UserUpdateRequest = {};
      if (editForm.nom !== undefined && editForm.nom.trim() !== editingUser.nom) {
        updateData.nom = editForm.nom.trim();
      }
      if (editForm.prenom !== undefined && editForm.prenom.trim() !== editingUser.prenom) {
        updateData.prenom = editForm.prenom.trim();
      }
      if (editForm.email !== undefined && editForm.email.trim().toLowerCase() !== editingUser.email.toLowerCase()) {
        updateData.email = editForm.email.trim().toLowerCase();
      }

      if (Object.keys(updateData).length === 0) {
        showToast('info', 'Aucune modification détectée');
        setEditingUser(null);
        return;
      }

      await apiClient.updateUser(editingUser.id, updateData);
      showToast('success', 'Utilisateur modifié avec succès');
      setEditingUser(null);
      loadUsers();
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Erreur lors de la modification';
      setEditError(message);
      showToast('error', message);
    } finally {
      setEditLoading(false);
    }
  };

  // Gestion activation/désactivation
  const handleConfirmAction = (type: 'activate' | 'deactivate', targetUser: UserResponse) => {
    // Protection auto-désactivation (comparer avec l'utilisateur connecté, pas la cible)
    if (type === 'deactivate' && targetUser.id === user?.id) {
      showToast('error', 'Vous ne pouvez pas vous désactiver vous-même');
      return;
    }
    setConfirmAction({ type, user: targetUser });
  };

  const handleConfirmSubmit = async () => {
    if (!confirmAction) return;

    setConfirmLoading(true);
    try {
      if (confirmAction.type === 'activate') {
        await apiClient.activateUser(confirmAction.user.id);
        showToast('success', 'Utilisateur activé avec succès');
      } else {
        await apiClient.deactivateUser(confirmAction.user.id);
        showToast('success', 'Utilisateur désactivé avec succès');
      }
      setConfirmAction(null);
      loadUsers();
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Erreur lors de l\'action';
      showToast('error', message);
    } finally {
      setConfirmLoading(false);
    }
  };

  // Gestion reset password
  const handleResetPasswordClick = (user: UserResponse) => {
    setResetPasswordUser(user);
    setResetForm({ newPassword: '', confirmPassword: '' });
    setResetError(null);
  };

  const validateResetForm = (): boolean => {
    if (!resetForm.newPassword) {
      setResetError('Le mot de passe est requis');
      return false;
    }
    if (resetForm.newPassword.length < 12 || resetForm.newPassword.length > 128) {
      setResetError('Le mot de passe doit contenir entre 12 et 128 caractères');
      return false;
    }
    if (resetForm.newPassword !== resetForm.confirmPassword) {
      setResetError('Les mots de passe ne correspondent pas');
      return false;
    }
    return true;
  };

  const handleResetSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!validateResetForm() || !resetPasswordUser) return;

    setResetLoading(true);
    setResetError(null);
    try {
      await apiClient.resetUserPassword(resetPasswordUser.id, resetForm.newPassword);
      showToast('success', 'Mot de passe réinitialisé avec succès (anciens JWT révoqués)');
      setResetPasswordUser(null);
      setResetForm({ newPassword: '', confirmPassword: '' });
    } catch (err) {
      const message = err instanceof ApiError ? err.message : 'Erreur lors de la réinitialisation';
      setResetError(message);
      showToast('error', message);
    } finally {
      setResetLoading(false);
    }
  };

  // Formatage date
  const formatDate = (dateStr: string) => {
    try {
      return new Date(dateStr).toLocaleDateString('fr-FR', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      });
    } catch {
      return dateStr;
    }
  };

  const roleBadge = (role: UserRole) => (
    <span className={`role-badge role-${role === 'ADMIN' ? 'admin' : 'ged'}`}>
      {role}
    </span>
  );

  const statusBadge = (actif: boolean) => (
    <span className={`status-badge ${actif ? 'active' : 'inactive'}`}>
      {actif ? 'Actif' : 'Inactif'}
    </span>
  );

  return (
    <div className="users-page">
      <header className="page-header">
        <div className="header-content">
          <h1>Gestion des utilisateurs</h1>
          <button className="btn btn-primary" onClick={() => setShowCreateModal(true)}>
            ➕ Nouvel utilisateur
          </button>
        </div>
      </header>

      {error && (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      )}

      <div className="table-container">
        <table className="users-table" role="grid">
          <thead>
            <tr>
              <th scope="col">Nom</th>
              <th scope="col">Prénom</th>
              <th scope="col">Email</th>
              <th scope="col">Rôle</th>
              <th scope="col">Statut</th>
              <th scope="col">Dernière connexion</th>
              <th scope="col">Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr>
                <td colSpan={7} className="loading-row">
                  <div className="spinner-small"></div>
                  <span>Chargement...</span>
                </td>
              </tr>
            ) : users.length === 0 ? (
              <tr>
                <td colSpan={7} className="empty-state">
                  Aucun utilisateur trouvé
                </td>
              </tr>
            ) : (
              users.map(u => {
                const compte = comptesStatus[u.id];
                return (
                  <tr key={u.id}>
                    <td>{u.nom}</td>
                    <td>{u.prenom}</td>
                    <td>{u.email}</td>
                    <td>{roleBadge(u.role)}</td>
                    <td>{compte ? statusBadge(compte.actif) : <span className="status-unknown">—</span>}</td>
                    <td>{compte?.derniere_connexion ? formatDate(compte.derniere_connexion) : 'Jamais'}</td>
                    <td className="actions-cell">
                      <div className="action-buttons">
                        <button
                          className="btn btn-sm btn-secondary"
                          onClick={() => handleEditClick(u)}
                          title="Modifier"
                        >
                          ✏️
                        </button>
                        {compte?.actif ? (
                          <button
                            className="btn btn-sm btn-warning"
                            onClick={() => handleConfirmAction('deactivate', u)}
                            disabled={u.id === user?.id}
                            title="Désactiver"
                          >
                            🚫
                          </button>
                        ) : (
                          <button
                            className="btn btn-sm btn-success"
                            onClick={() => handleConfirmAction('activate', u)}
                            title="Activer"
                          >
                            ✅
                          </button>
                        )}
                        <button
                          className="btn btn-sm btn-info"
                          onClick={() => handleResetPasswordClick(u)}
                          title="Réinitialiser mot de passe"
                        >
                          🔑
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      <div className="pagination">
        <div className="pagination-info">
          Affichage de {((page - 1) * pageSize) + 1} à {Math.min(page * pageSize, total)} sur {total}
        </div>
        <div className="pagination-controls">
          <button
            className="btn btn-sm btn-secondary"
            onClick={() => setPage(p => Math.max(1, p - 1))}
            disabled={page === 1}
          >
            Précédent
          </button>
          <span className="page-info">
            Page {page} sur {Math.ceil(total / pageSize) || 1}
          </span>
          <button
            className="btn btn-sm btn-secondary"
            onClick={() => setPage(p => Math.min(Math.ceil(total / pageSize), p + 1))}
            disabled={page >= Math.ceil(total / pageSize)}
          >
            Suivant
          </button>
          <select
            value={pageSize}
            onChange={e => { setPageSize(Number(e.target.value)); setPage(1); }}
            className="page-size-select"
          >
            <option value={10}>10 par page</option>
            <option value={20}>20 par page</option>
            <option value={50}>50 par page</option>
            <option value={100}>100 par page</option>
          </select>
        </div>
      </div>

      {/* Modal Création */}
      {showCreateModal && (
        <Modal isOpen={showCreateModal} onClose={() => setShowCreateModal(false)} title="Créer un utilisateur">
          <form onSubmit={handleCreateSubmit}>
            <div className="form-group">
              <label htmlFor="create-nom">Nom *</label>
              <input
                type="text"
                id="create-nom"
                value={createForm.nom}
                onChange={e => handleCreateChange('nom', e.target.value)}
                placeholder="Nom"
                required
              />
            </div>
            <div className="form-group">
              <label htmlFor="create-prenom">Prénom *</label>
              <input
                type="text"
                id="create-prenom"
                value={createForm.prenom}
                onChange={e => handleCreateChange('prenom', e.target.value)}
                placeholder="Prénom"
                required
              />
            </div>
            <div className="form-group">
              <label htmlFor="create-email">Email *</label>
              <input
                type="email"
                id="create-email"
                value={createForm.email}
                onChange={e => handleCreateChange('email', e.target.value)}
                placeholder="admin@exemple.com"
                required
              />
            </div>
            <div className="form-group">
              <label htmlFor="create-password">Mot de passe *</label>
              <div className="password-wrapper">
                <input
                  type={showCreateModal && createForm.password.length > 0 ? 'password' : 'text'}
                  id="create-password"
                  value={createForm.password}
                  onChange={e => handleCreateChange('password', e.target.value)}
                  placeholder="Minimum 12 caractères"
                  required
                  minLength={12}
                  maxLength={128}
                />
              </div>
            </div>
            <div className="form-group">
              <label htmlFor="create-confirm">Confirmation mot de passe *</label>
              <input
                type="password"
                id="create-confirm"
                value={createForm.confirmPassword}
                onChange={e => handleCreateChange('confirmPassword', e.target.value)}
                placeholder="Confirmer le mot de passe"
                required
              />
            </div>
            {createError && <div className="alert alert-error">{createError}</div>}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={() => setShowCreateModal(false)}>
                Annuler
              </button>
              <button type="submit" className="btn btn-primary" disabled={createLoading}>
                {createLoading ? 'Création...' : 'Créer'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Modal Édition */}
      {editingUser && (
        <Modal isOpen={true} onClose={() => { setEditingUser(null); setEditError(null); }} title={`Modifier ${editingUser.prenom} ${editingUser.nom}`}>
          <form onSubmit={handleEditSubmit}>
            <div className="form-group">
              <label htmlFor="edit-nom">Nom</label>
              <input
                type="text"
                id="edit-nom"
                value={editForm.nom || editingUser.nom}
                onChange={e => handleEditChange('nom', e.target.value)}
              />
            </div>
            <div className="form-group">
              <label htmlFor="edit-prenom">Prénom</label>
              <input
                type="text"
                id="edit-prenom"
                value={editForm.prenom || editingUser.prenom}
                onChange={e => handleEditChange('prenom', e.target.value)}
              />
            </div>
            <div className="form-group">
              <label htmlFor="edit-email">Email</label>
              <input
                type="email"
                id="edit-email"
                value={editForm.email || editingUser.email}
                onChange={e => handleEditChange('email', e.target.value)}
              />
            </div>
            <p className="form-hint">Le rôle et l'identifiant ne peuvent pas être modifiés ici.</p>
            {editError && <div className="alert alert-error">{editError}</div>}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={() => setEditingUser(null)}>
                Annuler
              </button>
              <button type="submit" className="btn btn-primary" disabled={editLoading}>
                {editLoading ? 'Enregistrement...' : 'Enregistrer'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Modal Réinitialisation mot de passe */}
      {resetPasswordUser && (
        <Modal isOpen={true} onClose={() => { setResetPasswordUser(null); setResetError(null); }} title={`Réinitialiser mot de passe - ${resetPasswordUser.prenom} ${resetPasswordUser.nom}`}>
          <form onSubmit={handleResetSubmit}>
            <p className="form-hint">Le nouveau mot de passe révoquera tous les tokens existants.</p>
            <div className="form-group">
              <label htmlFor="reset-new">Nouveau mot de passe *</label>
              <input
                type="password"
                id="reset-new"
                value={resetForm.newPassword}
                onChange={e => setResetForm(prev => ({ ...prev, newPassword: e.target.value }))}
                placeholder="Minimum 12 caractères"
                required
                minLength={12}
                maxLength={128}
              />
            </div>
            <div className="form-group">
              <label htmlFor="reset-confirm">Confirmation *</label>
              <input
                type="password"
                id="reset-confirm"
                value={resetForm.confirmPassword}
                onChange={e => setResetForm(prev => ({ ...prev, confirmPassword: e.target.value }))}
                placeholder="Confirmer le mot de passe"
                required
              />
            </div>
            {resetError && <div className="alert alert-error">{resetError}</div>}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={() => setResetPasswordUser(null)}>
                Annuler
              </button>
              <button type="submit" className="btn btn-primary" disabled={resetLoading}>
                {resetLoading ? 'Réinitialisation...' : 'Réinitialiser'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* Modal Confirmation */}
      {confirmAction && (
        <Modal isOpen={true} onClose={() => setConfirmAction(null)} title={confirmAction.type === 'activate' ? 'Activer l\'utilisateur' : 'Désactiver l\'utilisateur'}>
          <p>Êtes-vous sûr de vouloir {confirmAction.type === 'activate' ? 'activer' : 'désactiver'} <strong>{confirmAction.user.prenom} {confirmAction.user.nom}</strong> ({confirmAction.user.email}) ?</p>
          {confirmAction.type === 'deactivate' && (
            <p className="warning">Cette action interdira l'accès à l'utilisateur.</p>
          )}
          <div className="modal-actions">
            <button type="button" className="btn btn-secondary" onClick={() => setConfirmAction(null)}>
              Annuler
            </button>
            <button
              type="button"
              className={`btn ${confirmAction.type === 'activate' ? 'btn-success' : 'btn-warning'}`}
              onClick={handleConfirmSubmit}
              disabled={confirmLoading}
            >
              {confirmLoading ? 'Traitement...' : (confirmAction.type === 'activate' ? 'Activer' : 'Désactiver')}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

// Composant Modal réutilisable
function Modal({ isOpen, onClose, title, children }: { isOpen: boolean; onClose: () => void; title: string; children: React.ReactNode }) {
  if (!isOpen) return null;

  return (
    <div className="modal-overlay" onClick={onClose} role="dialog" aria-modal="true" aria-labelledby="modal-title">
      <div className="modal-content" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <h2 id="modal-title">{title}</h2>
          <button className="modal-close" onClick={onClose} aria-label="Fermer">✕</button>
        </div>
        <div className="modal-body">
          {children}
        </div>
      </div>
    </div>
  );
}