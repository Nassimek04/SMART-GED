/** Page de gestion des catégories de documents (ADMIN, Sprint 2) */

import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { useAuth } from '../context/AuthContext';
import { Icon } from '../components/Icon';
import { Modal } from '../components/Modal';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import { useToast } from '../components/Toast';
import { apiClient, ApiError } from '../api/client';
import type {
  Category,
  CategoryCreateRequest,
  CategoryFieldType,
  CategoryField,
  CategoryUpdateRequest,
} from '../types';

const PAGE_SIZE = 20;

const FIELD_TYPES: CategoryFieldType[] = [
  'texte',
  'nombre',
  'date',
  'booleen',
  'liste',
];

const FIELD_TYPE_LABELS: Record<CategoryFieldType, string> = {
  texte: 'Texte',
  nombre: 'Nombre',
  date: 'Date',
  booleen: 'Booléen',
  liste: 'Liste',
};

let fieldKeyCounter = 0;
const nextFieldKey = () => `field-${++fieldKeyCounter}`;

interface FieldDraft {
  key: string;
  nom: string;
  libelle: string;
  type: CategoryFieldType;
  requis: boolean;
  options: string; // saisie libre séparée par des virgules
}

interface FormState {
  nom: string;
  description: string;
  couleur: string;
  icone: string;
  champs: FieldDraft[];
}

type ModalState =
  | { mode: 'create' }
  | { mode: 'edit'; category: Category }
  | null;

const emptyForm = (): FormState => ({
  nom: '',
  description: '',
  couleur: '',
  icone: '',
  champs: [],
});

const emptyFieldDraft = (): FieldDraft => ({
  key: nextFieldKey(),
  nom: '',
  libelle: '',
  type: 'texte',
  requis: false,
  options: '',
});

/** Convertit les brouillons de champs en payload API validé. */
function buildChamps(drafts: FieldDraft[]): CategoryField[] {
  return drafts.map(draft => ({
    nom: draft.nom.trim(),
    libelle: draft.libelle.trim(),
    type: draft.type,
    requis: draft.requis,
    options:
      draft.type === 'liste'
        ? draft.options
            .split(',')
            .map(option => option.trim())
            .filter(Boolean)
        : [],
  }));
}

function toFormState(category: Category): FormState {
  return {
    nom: category.nom,
    description: category.description ?? '',
    couleur: category.couleur ?? '',
    icone: category.icone ?? '',
    champs: category.champs.map(field => ({
      key: nextFieldKey(),
      nom: field.nom,
      libelle: field.libelle,
      type: field.type,
      requis: field.requis,
      options: field.options.join(', '),
    })),
  };
}

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export function CategoriesPage() {
  const { hasPermission } = useAuth();
  const { showToast } = useToast();
  const canWrite = hasPermission('categories:write');

  // Liste
  const [categories, setCategories] = useState<Category[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [includeInactive, setIncludeInactive] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Formulaires
  const [modal, setModal] = useState<ModalState>(null);
  const [form, setForm] = useState<FormState>(emptyForm);
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<Category | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const loadCategories = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.listCategories(page, PAGE_SIZE, {
        search: search || undefined,
        includeInactive,
      });
      setCategories(data.items);
      setTotal(data.total);
    } catch (err) {
      const message = errorMessage(err, 'Erreur lors du chargement');
      setError(message);
      showToast('error', message);
    } finally {
      setLoading(false);
    }
  }, [page, search, includeInactive, showToast]);

  useEffect(() => {
    loadCategories();
  }, [loadCategories]);

  // -----------------------------------------------------------------------
  // Création
  // -----------------------------------------------------------------------
  const openCreate = () => {
    setForm(emptyForm());
    setFormError(null);
    setModal({ mode: 'create' });
  };

  const openEdit = (category: Category) => {
    setForm(toFormState(category));
    setFormError(null);
    setModal({ mode: 'edit', category });
  };

  const closeModal = () => {
    setModal(null);
    setFormError(null);
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!modal) return;
    setFormError(null);
    setSubmitting(true);
    try {
      const champs = buildChamps(form.champs);
      if (modal.mode === 'create') {
        const payload: CategoryCreateRequest = {
          nom: form.nom,
          champs,
        };
        if (form.description.trim()) payload.description = form.description.trim();
        if (form.couleur.trim()) payload.couleur = form.couleur.trim();
        if (form.icone.trim()) payload.icone = form.icone.trim();
        await apiClient.createCategory(payload);
        showToast('success', 'Catégorie créée avec succès');
      } else {
        const payload: CategoryUpdateRequest = {
          nom: form.nom,
          description: form.description.trim() || null,
          couleur: form.couleur.trim() || null,
          icone: form.icone.trim() || null,
          champs,
        };
        await apiClient.updateCategory(modal.category.id, payload);
        showToast('success', 'Catégorie mise à jour');
      }
      closeModal();
      await loadCategories();
    } catch (err) {
      const message = errorMessage(
        err,
        modal.mode === 'create'
          ? 'Erreur lors de la création'
          : 'Erreur lors de la mise à jour'
      );
      // Message visible dans la modale + toast existant
      setFormError(message);
      showToast('error', message);
    } finally {
      setSubmitting(false);
    }
  };

  // -----------------------------------------------------------------------
  // Désactivation (suppression douce)
  // -----------------------------------------------------------------------
  const openDelete = (category: Category) => {
    setDeleteError(null);
    setDeleteTarget(category);
  };

  const closeDelete = () => {
    setDeleteTarget(null);
    setDeleteError(null);
  };

  const handleDelete = async () => {
    if (!deleteTarget) return;
    setDeleteError(null);
    setSubmitting(true);
    try {
      await apiClient.deleteCategory(deleteTarget.id);
      showToast('success', 'Catégorie désactivée');
      closeDelete();
      await loadCategories();
    } catch (err) {
      const message = errorMessage(err, 'Erreur lors de la désactivation');
      setDeleteError(message);
      showToast('error', message);
    } finally {
      setSubmitting(false);
    }
  };

  const handleActivate = async (category: Category) => {
    setSubmitting(true);
    try {
      await apiClient.updateCategory(category.id, { actif: true });
      showToast('success', 'Catégorie activée');
      await loadCategories();
    } catch (err) {
      showToast('error', errorMessage(err, 'Erreur lors de l’activation'));
    } finally {
      setSubmitting(false);
    }
  };

  // -----------------------------------------------------------------------
  // Recherche / pagination
  // -----------------------------------------------------------------------
  const handleSearchSubmit = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    setSearch(searchInput.trim());
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const updateField = (key: string, patch: Partial<FieldDraft>) => {
    setForm(prev => ({
      ...prev,
      champs: prev.champs.map(field =>
        field.key === key ? { ...field, ...patch } : field
      ),
    }));
  };

  const removeField = (key: string) => {
    setForm(prev => ({
      ...prev,
      champs: prev.champs.filter(field => field.key !== key),
    }));
  };

  const addField = () => {
    setForm(prev => ({ ...prev, champs: [...prev.champs, emptyFieldDraft()] }));
  };

  // -----------------------------------------------------------------------
  // Rendu
  // -----------------------------------------------------------------------
  return (
    <div className="categories-page">
      <WorkspaceHeader />
      <main className="dashboard-content">
        <div className="page-header">
          <h1>Catégories de documents</h1>
        </div>
        <div className="categories-toolbar">
          <form className="search-form" onSubmit={handleSearchSubmit} role="search">
            <label htmlFor="category-search">Rechercher</label>
            <div className="search-input">
              <Icon name="search" />
              <input
                id="category-search"
                type="search"
                value={searchInput}
                onChange={event => setSearchInput(event.target.value)}
                placeholder="Nom de la catégorie..."
              />
            </div>
            <button type="submit" className="btn btn-secondary">
              Rechercher
            </button>
          </form>

          <label className="checkbox-label">
            <input
              type="checkbox"
              checked={includeInactive}
              onChange={event => {
                setPage(1);
                setIncludeInactive(event.target.checked);
              }}
            />
            Inclure les catégories inactives
          </label>

          {canWrite && (
            <button className="btn btn-primary toolbar-action" onClick={openCreate}>
              <Icon name="plus" /> Nouvelle catégorie
            </button>
          )}
        </div>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button className="btn btn-secondary btn-sm" onClick={loadCategories}>
              Réessayer
            </button>
          </div>
        )}

        {loading ? (
          <p className="loading-state" role="status">
            <span className="spinner-small" aria-hidden="true" /> Chargement...
          </p>
        ) : !error ? (
          <>
            <div className="table-container" role="region" aria-label="Liste des catégories" tabIndex={0}>
              <table className="categories-table">
                <thead>
                  <tr>
                    <th scope="col">Nom</th>
                    <th scope="col">Description</th>
                    <th scope="col">Champs</th>
                    <th scope="col">Statut</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {categories.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="empty-state">
                        <div className="empty-content">
                          <span className="tile-icon"><Icon name="folder" /></span>
                          <strong>Aucune catégorie trouvée</strong>
                          {canWrite && <button type="button" className="btn btn-primary btn-sm" onClick={openCreate}>
                            <Icon name="plus" /> Nouvelle catégorie
                          </button>}
                        </div>
                      </td>
                    </tr>
                  ) : (
                    categories.map(category => (
                      <tr key={category.id}>
                        <th scope="row">
                          <div className="record-cell">
                            <span className="file-mark"><Icon name="folder" /></span>
                            <strong>{category.nom}</strong>
                          </div>
                        </th>
                        <td>{category.description || '—'}</td>
                        <td>{category.champs.length}</td>
                        <td>
                          <span
                            className={`status-badge ${
                              category.actif ? 'active' : 'inactive'
                            }`}
                          >
                            {category.actif ? 'Active' : 'Inactive'}
                          </span>
                        </td>
                        <td className="actions-cell">
                          <div className="action-buttons">
                            {canWrite && (
                              <>
                                <button
                                  className="btn btn-sm btn-secondary"
                                  onClick={() => openEdit(category)}
                                  title="Modifier"
                                >
                                  Modifier
                                </button>
                                {category.actif ? (
                                  <button
                                    className="btn btn-sm btn-warning"
                                    onClick={() => openDelete(category)}
                                    title="Désactiver"
                                  >
                                    Désactiver
                                  </button>
                                ) : (
                                  <button
                                    className="btn btn-sm btn-secondary"
                                    onClick={() => handleActivate(category)}
                                    disabled={submitting}
                                    title="Activer"
                                  >
                                    Activer
                                  </button>
                                )}
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <div className="pagination">
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => setPage(p => Math.max(1, p - 1))}
                disabled={page <= 1}
              >
                Précédent
              </button>
              <span className="pagination-info">
                Page {page} sur {totalPages} — {total} catégorie(s)
              </span>
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => setPage(p => Math.min(totalPages, p + 1))}
                disabled={page >= totalPages}
              >
                Suivante
              </button>
            </div>
          </>
        ) : null}
      </main>

      {/* ----------------------------------------------------------------- */}
      {/* Modale création / modification                                     */}
      {/* ----------------------------------------------------------------- */}
      {modal && (
        <Modal onClose={closeModal} title={modal.mode === 'create'
                ? 'Créer une catégorie'
                : `Modifier ${modal.category.nom}`} wide>
          <form onSubmit={handleSubmit}>
            {formError && (
              <div className="form-error" role="alert">
                {formError}
              </div>
            )}

            <div className="form-group">
              <label htmlFor="category-nom">Nom de la catégorie</label>
              <input
                id="category-nom"
                type="text"
                value={form.nom}
                onChange={event =>
                  setForm(prev => ({ ...prev, nom: event.target.value }))
                }
                required
              />
            </div>

            <div className="form-group">
              <label htmlFor="category-description">Description</label>
              <textarea
                id="category-description"
                value={form.description}
                onChange={event =>
                  setForm(prev => ({
                    ...prev,
                    description: event.target.value,
                  }))
                }
                rows={2}
              />
            </div>

            <div className="form-row">
              <div className="form-group">
                <label htmlFor="category-couleur">Couleur (hex)</label>
                <input
                  id="category-couleur"
                  type="text"
                  value={form.couleur}
                  placeholder="#3b82f6"
                  onChange={event =>
                    setForm(prev => ({ ...prev, couleur: event.target.value }))
                  }
                />
              </div>
              <div className="form-group">
                <label htmlFor="category-icone">Icône</label>
                <input
                  id="category-icone"
                  type="text"
                  value={form.icone}
                  placeholder="receipt"
                  onChange={event =>
                    setForm(prev => ({ ...prev, icone: event.target.value }))
                  }
                />
              </div>
            </div>

            <fieldset className="fields-editor">
              <legend>Champs dynamiques</legend>

              {form.champs.length === 0 && (
                <p className="fields-empty">Aucun champ pour l'instant.</p>
              )}

              {form.champs.map(field => (
                <div className="field-row" key={field.key}>
                  <div className="form-group">
                    <label htmlFor={`${field.key}-nom`}>Nom du champ</label>
                    <input
                      id={`${field.key}-nom`}
                      type="text"
                      value={field.nom}
                      onChange={event =>
                        updateField(field.key, { nom: event.target.value })
                      }
                    />
                  </div>
                  <div className="form-group">
                    <label htmlFor={`${field.key}-libelle`}>Libellé</label>
                    <input
                      id={`${field.key}-libelle`}
                      type="text"
                      value={field.libelle}
                      onChange={event =>
                        updateField(field.key, { libelle: event.target.value })
                      }
                    />
                  </div>
                  <div className="form-group">
                    <label htmlFor={`${field.key}-type`}>Type</label>
                    <select
                      id={`${field.key}-type`}
                      value={field.type}
                      onChange={event =>
                        updateField(field.key, {
                          type: event.target
                            .value as CategoryFieldType,
                        })
                      }
                    >
                      {FIELD_TYPES.map(type => (
                        <option key={type} value={type}>
                          {FIELD_TYPE_LABELS[type]}
                        </option>
                      ))}
                    </select>
                  </div>
                  <label className="checkbox-label">
                    <input
                      id={`${field.key}-requis`}
                      type="checkbox"
                      checked={field.requis}
                      onChange={event =>
                        updateField(field.key, {
                          requis: event.target.checked,
                        })
                      }
                    />
                    Requis
                  </label>
                  {field.type === 'liste' && (
                    <div className="form-group field-options">
                      <label htmlFor={`${field.key}-options`}>
                        Options (séparées par des virgules)
                      </label>
                      <input
                        id={`${field.key}-options`}
                        type="text"
                        value={field.options}
                        onChange={event =>
                          updateField(field.key, {
                            options: event.target.value,
                          })
                        }
                      />
                    </div>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm btn-remove-field"
                    onClick={() => removeField(field.key)}
                    title="Supprimer le champ"
                  >
                    <Icon name="close" /> Supprimer le champ
                  </button>
                </div>
              ))}

              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={addField}
              >
                <Icon name="plus" /> Ajouter un champ
              </button>
            </fieldset>

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={closeModal}
              >
                Annuler
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting}
              >
                {submitting ? <><span className="spinner-small" aria-hidden="true" /> Enregistrement…</> : modal.mode === 'create' ? 'Créer' : 'Enregistrer'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ----------------------------------------------------------------- */}
      {/* Modale de confirmation de désactivation                            */}
      {/* ----------------------------------------------------------------- */}
      {deleteTarget && (
        <Modal onClose={closeDelete} title="Désactiver la catégorie">
          {deleteError && (
            <div className="form-error" role="alert">
              {deleteError}
            </div>
          )}

          <p>
            Voulez-vous vraiment désactiver la catégorie{' '}
            <strong>{deleteTarget.nom}</strong> ? Elle ne sera plus proposée
            pour les nouveaux documents.
          </p>

          <div className="modal-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={closeDelete}
            >
              Annuler
            </button>
            <button
              type="button"
              className="btn btn-warning"
              onClick={handleDelete}
              disabled={submitting}
            >
              {submitting ? 'Désactivation…' : 'Désactiver'}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
