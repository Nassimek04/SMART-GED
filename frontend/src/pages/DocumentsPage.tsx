/** Page Documents : liste, upload, détail, versions, téléchargement (Sprint 3) */

import {
  Fragment,
  useCallback,
  useEffect,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../components/Toast';
import { apiClient, ApiError } from '../api/client';
import { VerificationPanel } from '../components/VerificationPanel';
import { Icon } from '../components/Icon';
import { Modal } from '../components/Modal';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import type {
  AnalysisStatus,
  Category,
  CategoryField,
  DocumentAnalysis,
  DocumentVersion,
  GedDocument,
} from '../types';

const PAGE_SIZE = 20;
const DOCUMENT_EXTENSIONS = ['.pdf', '.png', '.jpg', '.jpeg', '.txt', '.docx', '.xlsx', '.pptx'];
const MAX_FILE_SIZE = 20 * 1024 * 1024;
const FILE_HINT = 'PDF, PNG, JPG, JPEG, TXT, DOCX, XLSX ou PPTX · 20 Mo maximum';

type DetailState = { doc: GedDocument; tab: 'info' | 'history' } | null;

interface UploadFormState {
  file: File | null;
  titre: string;
  description: string;
  category_id: string;
  commentaire: string;
  meta: Record<string, string>;
}

interface EditFormState {
  titre: string;
  description: string;
  category_id: string;
  meta: Record<string, string>;
}

interface VersionFormState {
  file: File | null;
  commentaire: string;
}

const emptyUploadForm = (): UploadFormState => ({
  file: null,
  titre: '',
  description: '',
  category_id: '',
  commentaire: '',
  meta: {},
});

const emptyVersionForm = (): VersionFormState => ({
  file: null,
  commentaire: '',
});

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

function fileValidationError(file: File | null) {
  if (!file) return 'Veuillez sélectionner un fichier.';
  if (file.size > MAX_FILE_SIZE) return 'Le fichier ne doit pas dépasser 20 Mo.';
  if (!DOCUMENT_EXTENSIONS.some(extension => file.name.toLowerCase().endsWith(extension))) {
    return 'Le format du fichier n’est pas pris en charge.';
  }
  return null;
}

function formatDate(value: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('fr-FR');
}

const VERIFICATION_LABELS: Record<string, string> = {
  complet: 'Complet',
  corrige: 'À corriger',
  incomplet: 'Incomplet',
  en_cours: 'En cours',
  non_verifie: 'Non vérifié',
};

function verificationLabel(statut: string | null | undefined): string {
  return (statut && VERIFICATION_LABELS[statut]) || 'Non vérifié';
}

function verificationBadgeClass(statut: string | null | undefined): string {
  if (statut === 'complet') return 'active';
  if (statut === 'corrige' || statut === 'incomplet') return 'warning';
  return statut === 'en_cours' ? 'pending' : 'neutral';
}

function formatSize(size: number | null | undefined): string {
  if (size === null || size === undefined) return '—';
  if (size < 1024) return `${size} o`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} Ko`;
  return `${(size / (1024 * 1024)).toFixed(1)} Mo`;
}

/** Valeur d'affichage d'une metadata pour pré-remplir un formulaire. */
function metaToInput(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (Array.isArray(value)) return value.join(', ');
  return String(value);
}

/** Valeur d'affichage d'une métadonnée suggérée. */
function metaDisplay(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'boolean') return value ? 'Oui' : 'Non';
  if (Array.isArray(value)) return value.join(', ');
  return String(value);
}

function analysisStatusLabel(statut: AnalysisStatus): string {
  switch (statut) {
    case 'pending':
    case 'processing':
      return 'En cours';
    case 'completed':
      return 'Terminée';
    case 'partial':
      return 'Partielle';
    case 'failed':
      return 'Échec';
    default:
      return statut;
  }
}

const EXTRACTION_METHOD_LABELS: Record<string, string> = {
  native_text: 'Texte natif',
  pdf_text: 'Texte PDF',
  docx_text: 'Texte Word',
  xlsx_text: 'Tableur Excel',
  pptx_text: 'Présentation PowerPoint',
  ocr_image: 'OCR (image)',
  ocr_unavailable: 'OCR indisponible',
  unsupported: 'Non pris en charge',
  mixed: 'Texte natif + OCR',
};

const LANGUAGE_LABELS: Record<string, string> = {
  fr: 'Français',
  en: 'Anglais',
  unknown: 'Non détectée',
};

const ENTITY_LABELS: Array<[string, keyof DocumentAnalysis['entites']]> = [
  ['Dates', 'dates'],
  ['Montants', 'montants'],
  ['Emails', 'emails'],
  ['Téléphones', 'telephones'],
  ['Numéros', 'numeros'],
  ['Pourcentages', 'pourcentages'],
];

const TEXT_PREVIEW_LENGTH = 600;

/**
 * Construit l'objet metadata à partir des champs dynamiques.
 * Lève une erreur si un champ requis est vide ou invalide.
 */
function buildMetadata(
  champs: CategoryField[],
  values: Record<string, string>
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const field of champs) {
    const raw = (values[field.nom] ?? '').trim();
    if (!raw) {
      if (field.requis) {
        throw new Error(`Le champ « ${field.libelle} » est requis.`);
      }
      continue;
    }
    if (field.type === 'nombre') {
      const parsed = Number(raw);
      if (Number.isNaN(parsed)) {
        throw new Error(
          `Le champ « ${field.libelle} » doit être un nombre.`
        );
      }
      result[field.nom] = parsed;
    } else if (field.type === 'booleen') {
      result[field.nom] = raw === 'true';
    } else {
      result[field.nom] = raw;
    }
  }
  return result;
}

export function DocumentsPage() {
  const { user, hasPermission } = useAuth();
  const { showToast } = useToast();
  const canRead = hasPermission('documents:read');
  const canWrite = hasPermission('documents:write');
  const canDelete = hasPermission('documents:delete');
  const isAdmin = user?.role === 'ADMIN';

  // Liste
  const [documents, setDocuments] = useState<GedDocument[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Catégories (filtre + formulaires dynamiques)
  const [categories, setCategories] = useState<Category[]>([]);

  // Modales
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadForm, setUploadForm] = useState<UploadFormState>(
    emptyUploadForm
  );
  const [uploadError, setUploadError] = useState<string | null>(null);

  const [detail, setDetail] = useState<DetailState>(null);
  const [versions, setVersions] = useState<DocumentVersion[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);

  const [editOpen, setEditOpen] = useState(false);
  const [editForm, setEditForm] = useState<EditFormState>({
    titre: '',
    description: '',
    category_id: '',
    meta: {},
  });
  const [editError, setEditError] = useState<string | null>(null);

  const [versionOpen, setVersionOpen] = useState(false);
  const [versionForm, setVersionForm] = useState<VersionFormState>(
    emptyVersionForm
  );
  const [versionError, setVersionError] = useState<string | null>(null);

  const [deleteTarget, setDeleteTarget] = useState<GedDocument | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // Analyse (Sprint 4)
  const [analysis, setAnalysis] = useState<DocumentAnalysis | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisRunning, setAnalysisRunning] = useState(false);
  const [analysisApplying, setAnalysisApplying] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysisTextExpanded, setAnalysisTextExpanded] = useState(false);

  const [submitting, setSubmitting] = useState(false);

  const loadDocuments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiClient.listDocuments(page, PAGE_SIZE, {
        search: search || undefined,
        category_id: categoryFilter || undefined,
      });
      setDocuments(data.items);
      setTotal(data.total);
    } catch (err) {
      const message = errorMessage(err, 'Erreur lors du chargement');
      setError(message);
      showToast('error', message);
    } finally {
      setLoading(false);
    }
  }, [page, search, categoryFilter, showToast]);

  useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  const loadCategories = useCallback(async () => {
    try {
      const data = await apiClient.listCategories(1, 100);
      setCategories(data.items);
    } catch {
      // Le filtre et les formulaires restent utilisables sans catégories.
      setCategories([]);
    }
  }, []);

  useEffect(() => {
    loadCategories();
  }, [loadCategories]);

  const selectedCategory = (categoryId: string): Category | undefined =>
    categories.find(category => category.id === categoryId);

  // -----------------------------------------------------------------------
  // Recherche / pagination / filtre
  // -----------------------------------------------------------------------
  const handleSearchSubmit = (event: FormEvent) => {
    event.preventDefault();
    setPage(1);
    setSearch(searchInput.trim());
  };

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  // -----------------------------------------------------------------------
  // Upload
  // -----------------------------------------------------------------------
  const openUpload = () => {
    setUploadForm(emptyUploadForm());
    setUploadError(null);
    setUploadOpen(true);
  };

  const closeUpload = () => {
    setUploadOpen(false);
    setUploadError(null);
  };

  const handleUploadCategoryChange = (categoryId: string) => {
    // Changement de catégorie : les champs dynamiques changent de modèle.
    setUploadForm(prev => ({ ...prev, category_id: categoryId, meta: {} }));
  };

  const handleUploadSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setUploadError(null);

    const fileError = fileValidationError(uploadForm.file);
    if (fileError || !uploadForm.file) {
      setUploadError(fileError);
      return;
    }

    const category = uploadForm.category_id
      ? selectedCategory(uploadForm.category_id)
      : undefined;

    let metadata: Record<string, unknown> = {};
    if (category) {
      try {
        metadata = buildMetadata(category.champs, uploadForm.meta);
      } catch (err) {
        setUploadError(
          err instanceof Error ? err.message : 'Metadata invalide.'
        );
        return;
      }
    }

    setSubmitting(true);
    try {
      const formData = new FormData();
      formData.append('file', uploadForm.file);
      if (uploadForm.titre.trim()) {
        formData.append('titre', uploadForm.titre.trim());
      }
      if (uploadForm.description.trim()) {
        formData.append('description', uploadForm.description.trim());
      }
      if (uploadForm.category_id) {
        formData.append('category_id', uploadForm.category_id);
        formData.append('metadata', JSON.stringify(metadata));
      }
      if (uploadForm.commentaire.trim()) {
        formData.append('commentaire', uploadForm.commentaire.trim());
      }
      await apiClient.uploadDocument(formData);
      showToast('success', 'Document uploadé avec succès');
      closeUpload();
      await loadDocuments();
    } catch (err) {
      const message = errorMessage(err, "Erreur lors de l'upload");
      setUploadError(message);
      showToast('error', message);
    } finally {
      setSubmitting(false);
    }
  };

  // -----------------------------------------------------------------------
  // Analyse (Sprint 4)
  // -----------------------------------------------------------------------
  const loadAnalysis = useCallback(
    async (docId: string) => {
      setAnalysisLoading(true);
      setAnalysis(null);
      setAnalysisError(null);
      setAnalysisTextExpanded(false);
      try {
        const data = await apiClient.getDocumentAnalysis(docId);
        setAnalysis(data ?? null);
      } catch (err) {
        if (err instanceof ApiError && err.status === 404) {
          // Pas d'analyse : état « non analysé », pas une erreur.
          setAnalysis(null);
        } else {
          const message = errorMessage(
            err,
            "Erreur lors du chargement de l'analyse"
          );
          setAnalysisError(message);
          showToast('error', message);
        }
      } finally {
        setAnalysisLoading(false);
      }
    },
    [showToast]
  );

  // -----------------------------------------------------------------------
  // Détail + historique
  // -----------------------------------------------------------------------
  const openDetail = (doc: GedDocument) => {
    setDetail({ doc, tab: 'info' });
    setVersions([]);
    void loadAnalysis(doc.id);
  };

  const closeDetail = () => {
    setDetail(null);
    setVersions([]);
    setAnalysis(null);
    setAnalysisError(null);
    setAnalysisTextExpanded(false);
  };

  const refreshDetail = useCallback(async (docId: string) => {
    try {
      const fresh = await apiClient.getDocument(docId);
      setDetail(prev =>
        prev && prev.doc.id === docId ? { ...prev, doc: fresh } : prev
      );
      return fresh;
    } catch {
      return null;
    }
  }, []);

  const loadVersions = useCallback(async (docId: string) => {
    setVersionsLoading(true);
    try {
      const data = await apiClient.listDocumentVersions(docId);
      setVersions(data);
    } catch (err) {
      const message = errorMessage(err, 'Erreur lors du chargement');
      showToast('error', message);
    } finally {
      setVersionsLoading(false);
    }
  }, [showToast]);

  const showHistory = () => {
    if (!detail) return;
    setDetail({ ...detail, tab: 'history' });
    loadVersions(detail.doc.id);
  };

  const showInfo = () => {
    if (!detail) return;
    setDetail({ ...detail, tab: 'info' });
  };

  // -----------------------------------------------------------------------
  // Lancement / application d'une analyse
  // -----------------------------------------------------------------------
  const handleRunAnalysis = async () => {
    if (!detail) return;
    setAnalysisRunning(true);
    setAnalysisError(null);
    try {
      const result = await apiClient.runDocumentAnalysis(detail.doc.id);
      setAnalysis(result ?? null);
      if (!result) return;
      if (result.statut === 'failed') {
        showToast(
          'error',
          result.error_message || 'Analyse impossible pour ce document'
        );
      } else if (result.statut === 'partial') {
        showToast('success', 'Analyse terminée (résultat partiel)');
      } else {
        showToast('success', 'Analyse terminée');
      }
    } catch (err) {
      const message = errorMessage(err, "Erreur lors de l'analyse");
      setAnalysisError(message);
      showToast('error', message);
    } finally {
      setAnalysisRunning(false);
    }
  };

  const handleApplySuggestion = async () => {
    if (!detail) return;
    setAnalysisApplying(true);
    try {
      await apiClient.applyDocumentAnalysisSuggestion(detail.doc.id);
      showToast('success', 'Suggestion appliquée');
      await refreshDetail(detail.doc.id);
      await loadDocuments();
    } catch (err) {
      showToast(
        'error',
        errorMessage(err, "Erreur lors de l'application de la suggestion")
      );
    } finally {
      setAnalysisApplying(false);
    }
  };

  // -----------------------------------------------------------------------
  // Téléchargement
  // -----------------------------------------------------------------------
  const handleDownload = async (doc: GedDocument) => {
    try {
      await apiClient.downloadDocument(
        doc.id,
        doc.current_file?.filename || `${doc.titre}`
      );
      showToast('success', 'Téléchargement démarré');
    } catch (err) {
      showToast(
        'error',
        errorMessage(err, 'Erreur lors du téléchargement')
      );
    }
  };

  const handleDownloadVersion = async (
    doc: GedDocument,
    version: DocumentVersion
  ) => {
    try {
      await apiClient.downloadDocumentVersion(
        doc.id,
        version.version,
        version.filename || doc.titre
      );
      showToast('success', 'Téléchargement démarré');
    } catch (err) {
      showToast(
        'error',
        errorMessage(err, 'Erreur lors du téléchargement')
      );
    }
  };

  // -----------------------------------------------------------------------
  // Édition des métadonnées
  // -----------------------------------------------------------------------
  const openEdit = (doc: GedDocument) => {
    const category = doc.category_id
      ? selectedCategory(doc.category_id)
      : undefined;
    const meta: Record<string, string> = {};
    if (category) {
      for (const field of category.champs) {
        meta[field.nom] = metaToInput(doc.metadata[field.nom]);
      }
    }
    setEditForm({
      titre: doc.titre,
      description: doc.description ?? '',
      category_id: doc.category_id ?? '',
      meta,
    });
    setEditError(null);
    setEditOpen(true);
  };

  const closeEdit = () => {
    setEditOpen(false);
    setEditError(null);
  };

  const handleEditCategoryChange = (categoryId: string) => {
    // Changement de catégorie : metadata revalidée selon les nouveaux champs.
    const category = categoryId ? selectedCategory(categoryId) : undefined;
    const meta: Record<string, string> = {};
    if (category) {
      for (const field of category.champs) {
        meta[field.nom] = '';
      }
    }
    setEditForm(prev => ({ ...prev, category_id: categoryId, meta }));
  };

  const handleEditSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!detail) return;
    setEditError(null);

    const category = editForm.category_id
      ? selectedCategory(editForm.category_id)
      : undefined;

    let metadata: Record<string, unknown> | undefined;
    if (category) {
      try {
        metadata = buildMetadata(category.champs, editForm.meta);
      } catch (err) {
        setEditError(
          err instanceof Error ? err.message : 'Metadata invalide.'
        );
        return;
      }
    }

    setSubmitting(true);
    try {
      await apiClient.updateDocument(detail.doc.id, {
        titre: editForm.titre.trim(),
        description: editForm.description.trim(),
        category_id: editForm.category_id || undefined,
        ...(metadata !== undefined ? { metadata } : {}),
      });
      showToast('success', 'Document mis à jour');
      closeEdit();
      await refreshDetail(detail.doc.id);
      await loadDocuments();
    } catch (err) {
      const message = errorMessage(err, 'Erreur lors de la mise à jour');
      setEditError(message);
      showToast('error', message);
    } finally {
      setSubmitting(false);
    }
  };

  // -----------------------------------------------------------------------
  // Nouvelle version
  // -----------------------------------------------------------------------
  const openVersion = () => {
    setVersionForm(emptyVersionForm());
    setVersionError(null);
    setVersionOpen(true);
  };

  const closeVersion = () => {
    setVersionOpen(false);
    setVersionError(null);
  };

  const handleVersionSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!detail) return;
    setVersionError(null);

    const fileError = fileValidationError(versionForm.file);
    if (fileError || !versionForm.file) {
      setVersionError(fileError);
      return;
    }

    setSubmitting(true);
    try {
      const formData = new FormData();
      formData.append('file', versionForm.file);
      if (versionForm.commentaire.trim()) {
        formData.append('commentaire', versionForm.commentaire.trim());
      }
      await apiClient.uploadDocumentVersion(detail.doc.id, formData);
      showToast('success', 'Nouvelle version enregistrée');
      closeVersion();
      await refreshDetail(detail.doc.id);
      if (detail.tab === 'history') {
        await loadVersions(detail.doc.id);
      }
      await loadDocuments();
    } catch (err) {
      const message = errorMessage(err, "Erreur lors de l'upload");
      setVersionError(message);
      showToast('error', message);
    } finally {
      setSubmitting(false);
    }
  };

  // -----------------------------------------------------------------------
  // Restauration
  // -----------------------------------------------------------------------
  const handleRestore = async (doc: GedDocument, version: number) => {
    try {
      await apiClient.restoreDocumentVersion(doc.id, version);
      showToast('success', `Version ${version} restaurée`);
      await loadVersions(doc.id);
      await refreshDetail(doc.id);
      await loadDocuments();
    } catch (err) {
      showToast(
        'error',
        errorMessage(err, 'Erreur lors de la restauration')
      );
    }
  };

  // -----------------------------------------------------------------------
  // Suppression (logique)
  // -----------------------------------------------------------------------
  const openDelete = (doc: GedDocument) => {
    setDeleteError(null);
    setDeleteTarget(doc);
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
      await apiClient.deleteDocument(deleteTarget.id);
      showToast('success', 'Document supprimé');
      closeDelete();
      closeDetail();
      await loadDocuments();
    } catch (err) {
      const message = errorMessage(err, 'Erreur lors de la suppression');
      setDeleteError(message);
      showToast('error', message);
    } finally {
      setSubmitting(false);
    }
  };

  // -----------------------------------------------------------------------
  // Rendu des champs dynamiques
  // -----------------------------------------------------------------------
  const renderMetadataInputs = (
    champs: CategoryField[],
    values: Record<string, string>,
    onChange: (nom: string, value: string) => void,
    idPrefix: string
  ) =>
    champs.map(field => {
      const inputId = `${idPrefix}-${field.nom}`;
      const label = (
        <label htmlFor={inputId}>
          {field.libelle}
          {field.requis ? ' *' : ''}
        </label>
      );
      const common = {
        id: inputId,
        value: values[field.nom] ?? '',
        onChange: (
          event: ChangeEvent<
            HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
          >
        ) => onChange(field.nom, event.target.value),
      };

      if (field.type === 'liste') {
        return (
          <div className="form-group" key={field.nom}>
            {label}
            <select {...common}>
              <option value="">— Choisir —</option>
              {field.options.map(option => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </div>
        );
      }
      if (field.type === 'booleen') {
        return (
          <div className="form-group" key={field.nom}>
            {label}
            <select {...common}>
              <option value="">— Choisir —</option>
              <option value="true">Oui</option>
              <option value="false">Non</option>
            </select>
          </div>
        );
      }
      if (field.type === 'date') {
        return (
          <div className="form-group" key={field.nom}>
            {label}
            <input type="date" {...common} />
          </div>
        );
      }
      if (field.type === 'nombre') {
        return (
          <div className="form-group" key={field.nom}>
            {label}
            <input type="number" step="any" {...common} />
          </div>
        );
      }
      return (
        <div className="form-group" key={field.nom}>
          {label}
          <input type="text" {...common} />
        </div>
      );
    });

  const uploadCategory = uploadForm.category_id
    ? selectedCategory(uploadForm.category_id)
    : undefined;
  const editCategory = editForm.category_id
    ? selectedCategory(editForm.category_id)
    : undefined;

  const categoryLabel = (categoryId: string | null): string => {
    if (!categoryId) return '—';
    return selectedCategory(categoryId)?.nom ?? '—';
  };

  // -----------------------------------------------------------------------
  // Rendu principal
  // -----------------------------------------------------------------------
  return (
    <div className="documents-page">
      <WorkspaceHeader />
      <main className="dashboard-content">
        <div className="page-header">
          <h1>Documents</h1>
          <p>{isAdmin ? 'Tous les documents de l’espace' : 'Vos documents'}</p>
        </div>
        <div className="documents-toolbar">
          <form className="search-form" onSubmit={handleSearchSubmit} role="search">
            <label htmlFor="document-search">Rechercher</label>
            <div className="search-input">
              <Icon name="search" />
              <input
                id="document-search"
                type="search"
                value={searchInput}
                onChange={event => setSearchInput(event.target.value)}
                placeholder="Titre ou nom de fichier..."
              />
            </div>
            <button type="submit" className="btn btn-secondary">
              Rechercher
            </button>
          </form>

          <div className="form-group">
            <label htmlFor="document-category-filter">Catégorie</label>
            <select
              id="document-category-filter"
              value={categoryFilter}
              onChange={event => {
                setPage(1);
                setCategoryFilter(event.target.value);
              }}
            >
              <option value="">Toutes les catégories</option>
              {categories.map(category => (
                <option key={category.id} value={category.id}>
                  {category.nom}
                </option>
              ))}
            </select>
          </div>

          {canWrite && (
            <button className="btn btn-primary toolbar-action" onClick={openUpload}>
              <Icon name="upload" /> Uploader un document
            </button>
          )}
        </div>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button className="btn btn-secondary btn-sm" onClick={loadDocuments}>
              Réessayer
            </button>
          </div>
        )}

        {loading ? (
          <>
            <p className="loading-state" role="status">
              <span className="spinner-small" aria-hidden="true" /> Chargement...
            </p>
            <div className="skeleton-rows" aria-hidden="true">
              {[0, 1, 2].map(i => <div key={i} className="skeleton-row" />)}
            </div>
          </>
        ) : !error ? (
          <>
            <div className="table-container" role="region" aria-label="Liste des documents" tabIndex={0}>
              <table className="documents-table">
                <thead>
                  <tr>
                    <th scope="col">Titre</th>
                    <th scope="col">Catégorie</th>
                    <th scope="col">Version</th>
                    <th scope="col">Type</th>
                    <th scope="col">Taille</th>
                    <th scope="col">Modification</th>
                    <th scope="col">Vérification</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {documents.length === 0 ? (
                    <tr>
                      <td colSpan={8} className="empty-state">
                        <div className="empty-content">
                          <span className="tile-icon"><Icon name="file" /></span>
                          <strong>Aucun document trouvé</strong>
                          {canWrite && <button type="button" className="btn btn-primary btn-sm" onClick={openUpload}>
                            <Icon name="upload" /> Uploader un document
                          </button>}
                        </div>
                      </td>
                    </tr>
                  ) : (
                    documents.map(doc => (
                      <tr key={doc.id}>
                        <th scope="row">
                          <div className="record-cell">
                            <span className="file-mark"><Icon name="file" /></span>
                            <span className="record-label">
                              <button type="button" className="record-title" onClick={() => openDetail(doc)}>
                                {doc.titre}
                              </button>
                              {doc.current_file && <small>{doc.current_file.filename}</small>}
                            </span>
                          </div>
                        </th>
                        <td>{categoryLabel(doc.category_id)}</td>
                        <td><span className="version-tag">v{doc.current_version}</span></td>
                        <td><span className="mime-type">{doc.current_file?.content_type ?? '—'}</span></td>
                        <td className="numeric-cell">{formatSize(doc.current_file?.size)}</td>
                        <td className="date-cell"><time dateTime={doc.date_modification}>{formatDate(doc.date_modification)}</time></td>
                        <td>
                          <span className={`status-badge ${verificationBadgeClass(doc.statut_verification)}`}>
                            {verificationLabel(doc.statut_verification)}
                          </span>
                        </td>
                        <td className="actions-cell">
                          <div className="action-buttons">
                            <button
                              className="btn btn-sm btn-secondary"
                              onClick={() => openDetail(doc)}
                              title="Ouvrir"
                            >
                              Ouvrir <Icon name="arrow" />
                            </button>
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
                Page {page} sur {totalPages} — {total} document(s)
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
      {/* Modale upload                                                      */}
      {/* ----------------------------------------------------------------- */}
      {uploadOpen && (
        <Modal onClose={closeUpload} title="Uploader un document">
          <form onSubmit={handleUploadSubmit}>
            {uploadError && (
              <div className="form-error" role="alert">
                {uploadError}
              </div>
            )}

            <div className="form-group">
              <label htmlFor="doc-file">Fichier *</label>
              <input
                id="doc-file"
                type="file"
                  accept={DOCUMENT_EXTENSIONS.join(',')}
                  aria-describedby="doc-file-hint"
                onChange={event =>
                  setUploadForm(prev => ({
                    ...prev,
                    file: event.target.files?.[0] ?? null,
                  }))
                }
                />
                <p className="form-hint" id="doc-file-hint">{FILE_HINT}</p>
            </div>

            <div className="form-group">
              <label htmlFor="doc-titre">Titre</label>
              <input
                id="doc-titre"
                type="text"
                value={uploadForm.titre}
                onChange={event =>
                  setUploadForm(prev => ({
                    ...prev,
                    titre: event.target.value,
                  }))
                }
                placeholder="Nom du fichier par défaut"
              />
            </div>

            <div className="form-group">
              <label htmlFor="doc-description">Description</label>
              <textarea
                id="doc-description"
                rows={2}
                value={uploadForm.description}
                onChange={event =>
                  setUploadForm(prev => ({
                    ...prev,
                    description: event.target.value,
                  }))
                }
              />
            </div>

            <div className="form-group">
              <label htmlFor="doc-category">Catégorie</label>
              <select
                id="doc-category"
                value={uploadForm.category_id}
                onChange={event =>
                  handleUploadCategoryChange(event.target.value)
                }
              >
                <option value="">— Sans catégorie —</option>
                {categories.map(category => (
                  <option key={category.id} value={category.id}>
                    {category.nom}
                  </option>
                ))}
              </select>
            </div>

            {uploadCategory && uploadCategory.champs.length > 0 && (
              <fieldset className="metadata-editor">
                <legend>Informations de la catégorie</legend>
                {renderMetadataInputs(
                  uploadCategory.champs,
                  uploadForm.meta,
                  (nom, value) =>
                    setUploadForm(prev => ({
                      ...prev,
                      meta: { ...prev.meta, [nom]: value },
                    })),
                  'upload-meta'
                )}
              </fieldset>
            )}

            <div className="form-group">
              <label htmlFor="doc-commentaire">Commentaire de version</label>
              <input
                id="doc-commentaire"
                type="text"
                value={uploadForm.commentaire}
                onChange={event =>
                  setUploadForm(prev => ({
                    ...prev,
                    commentaire: event.target.value,
                  }))
                }
              />
            </div>

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={closeUpload}
              >
                Annuler
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting}
              >
                {submitting ? <><span className="spinner-small" aria-hidden="true" /> Upload en cours…</> : 'Uploader'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ----------------------------------------------------------------- */}
      {/* Modale détail                                                      */}
      {/* ----------------------------------------------------------------- */}
      {detail && (
        <Modal onClose={closeDetail} title={detail.doc.titre} wide view={detail.tab}>
          {detail.tab === 'info' ? (
            <>
              <dl className="document-metadata">
                <dt>Description</dt>
                <dd>{detail.doc.description || '—'}</dd>
                <dt>Catégorie</dt>
                <dd>{categoryLabel(detail.doc.category_id)}</dd>
                {isAdmin && (
                  <>
                    <dt>Propriétaire</dt>
                    <dd>{detail.doc.owner_id || '—'}</dd>
                  </>
                )}
                <dt>Version courante</dt>
                <dd>v{detail.doc.current_version}</dd>
                <dt>Fichier</dt>
                <dd>{detail.doc.current_file?.filename ?? '—'}</dd>
                <dt>Type</dt>
                <dd>
                  {detail.doc.current_file?.content_type ?? '—'}
                </dd>
                <dt>Taille</dt>
                <dd>{formatSize(detail.doc.current_file?.size)}</dd>
                <dt>Créé le</dt>
                <dd>{formatDate(detail.doc.date_creation)}</dd>
                <dt>Modifié le</dt>
                <dd>{formatDate(detail.doc.date_modification)}</dd>
                <dt>Métadonnées</dt>
                <dd>
                  {Object.keys(detail.doc.metadata).length === 0
                    ? '—'
                    : Object.entries(detail.doc.metadata)
                        .map(([key, value]) => `${key} : ${String(value)}`)
                        .join(' | ')}
                </dd>
              </dl>

              <VerificationPanel
                key={`${detail.doc.id}-${JSON.stringify(detail.doc.metadata)}-${detail.doc.statut_verification ?? ''}`}
                document={detail.doc}
                category={detail.doc.category_id ? selectedCategory(detail.doc.category_id) ?? null : null}
                canWrite={canWrite}
                onRefreshed={async () => { await refreshDetail(detail.doc.id); await loadDocuments(); }}
              />

                {/* ------------------------------------------------------ */}
                {/* Analyse (Sprint 4)                                      */}
                {/* ------------------------------------------------------ */}
                <section
                  className="analysis-panel"
                  aria-label="Analyse du document"
                >
                  <h3>Analyse</h3>

                  {analysisLoading ? (
                    <p className="loading-state" role="status">
                      Chargement de l'analyse...
                    </p>
                  ) : analysisError ? (
                    <div className="form-error" role="alert">
                      {analysisError}
                    </div>
                  ) : !analysis ? (
                    <>
                      <p className="empty-state">
                        Ce document n'a pas encore été analysé.
                      </p>
                      {canWrite && (
                        <button
                          className="btn btn-secondary"
                          onClick={handleRunAnalysis}
                          disabled={analysisRunning}
                        >
                          {analysisRunning
                            ? 'Analyse en cours...'
                            : 'Analyser'}
                        </button>
                      )}
                    </>
                  ) : (
                    <>
                      <dl className="analysis-summary">
                        <dt>Statut</dt>
                        <dd>{analysisStatusLabel(analysis.statut)}</dd>
                        <dt>Extraction</dt>
                        <dd>
                          {EXTRACTION_METHOD_LABELS[
                            analysis.extraction_method
                          ] ?? analysis.extraction_method}
                        </dd>
                        <dt>Langue détectée</dt>
                        <dd>
                          {LANGUAGE_LABELS[analysis.langue_detectee] ??
                            analysis.langue_detectee}
                        </dd>
                        <dt>Analyse du</dt>
                        <dd>{formatDate(analysis.date_analyse)}</dd>
                      </dl>

                      {analysis.statut === 'failed' &&
                        analysis.error_message && (
                          <div className="form-error" role="alert">
                            {analysis.error_message}
                          </div>
                        )}
                      {analysis.statut !== 'failed' &&
                        analysis.error_code === 'ocr_unavailable' &&
                        analysis.error_message && (
                          <p className="analysis-warning" role="status">
                            {analysis.error_message}
                          </p>
                        )}

                      <div className="analysis-suggestion">
                        {analysis.predicted_category_name ? (
                          <>
                            <strong>Catégorie suggérée :</strong>{' '}
                            {analysis.predicted_category_name} (
                            {Math.round(
                              analysis.classification_confidence * 100
                            )}{' '}
                            % de confiance)
                          </>
                        ) : (
                          <strong>
                            Aucune catégorie suggérée (texte trop court ou
                            non significatif).
                          </strong>
                        )}
                        {analysis.classification_candidates.length > 0 && (
                          <ul className="analysis-candidates">
                            {analysis.classification_candidates.map(
                              candidate => (
                                <li key={candidate.category_id}>
                                  {candidate.category_name} —{' '}
                                  {Math.round(candidate.confidence * 100)} %
                                  {candidate.matched_terms.length > 0 && (
                                    <>
                                      {' '}
                                      (termes :{' '}
                                      {candidate.matched_terms.join(', ')})
                                    </>
                                  )}
                                </li>
                              )
                            )}
                          </ul>
                        )}
                      </div>

                      {analysis.resume && (
                        <>
                          <h4>Résumé</h4>
                          <p className="analysis-resume">
                            {analysis.resume}
                          </p>
                        </>
                      )}

                      {analysis.mots_cles.length > 0 && (
                        <>
                          <h4>Mots-clés</h4>
                          <p className="analysis-keywords">
                            {analysis.mots_cles.map(keyword => (
                              <span className="chip" key={keyword}>
                                {keyword}
                              </span>
                            ))}
                          </p>
                        </>
                      )}

                      {ENTITY_LABELS.filter(
                        ([, key]) => analysis.entites[key].length > 0
                      ).length > 0 && (
                        <>
                          <h4>Entités détectées</h4>
                          <dl className="analysis-entities">
                            {ENTITY_LABELS.filter(
                              ([, key]) => analysis.entites[key].length > 0
                            ).map(([label, key]) => (
                              <Fragment key={key}>
                                <dt>{label}</dt>
                                <dd>{analysis.entites[key].join(' | ')}</dd>
                              </Fragment>
                            ))}
                          </dl>
                        </>
                      )}

                      {Object.keys(analysis.suggested_metadata).length >
                        0 && (
                        <>
                          <h4>Métadonnées suggérées</h4>
                          <dl className="analysis-metadata">
                            {Object.entries(
                              analysis.suggested_metadata
                            ).map(([key, value]) => (
                              <Fragment key={key}>
                                <dt>{key}</dt>
                                <dd>{metaDisplay(value)}</dd>
                              </Fragment>
                            ))}
                          </dl>
                        </>
                      )}

                      {analysis.texte_extrait && (
                        <>
                          <h4>Texte extrait</h4>
                          <p className="analysis-text">
                            {analysisTextExpanded ||
                            analysis.texte_extrait.length <=
                              TEXT_PREVIEW_LENGTH
                              ? analysis.texte_extrait
                              : `${analysis.texte_extrait.slice(
                                  0,
                                  TEXT_PREVIEW_LENGTH
                                )}...`}
                          </p>
                          {analysis.texte_extrait.length >
                            TEXT_PREVIEW_LENGTH && (
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() =>
                                setAnalysisTextExpanded(prev => !prev)
                              }
                            >
                              {analysisTextExpanded
                                ? 'Voir moins'
                                : 'Voir plus'}
                            </button>
                          )}
                          {analysis.texte_tronque && (
                            <p className="analysis-hint">
                              Texte tronqué ({analysis.text_length}{' '}
                              caractères au total).
                            </p>
                          )}
                        </>
                      )}

                      <div className="action-buttons">
                        {canWrite && (
                          <button
                            className="btn btn-secondary"
                            onClick={handleRunAnalysis}
                            disabled={analysisRunning}
                          >
                            {analysisRunning
                              ? 'Analyse en cours...'
                              : "Relancer l'analyse"}
                          </button>
                        )}
                        {canWrite &&
                          (analysis.statut === 'completed' ||
                            analysis.statut === 'partial') &&
                          (analysis.predicted_category_id !== null ||
                            Object.keys(analysis.suggested_metadata)
                              .length > 0) && (
                            <button
                              className="btn btn-primary"
                              onClick={handleApplySuggestion}
                              disabled={analysisApplying}
                            >
                              {analysisApplying
                                ? 'Application...'
                                : 'Appliquer la suggestion'}
                            </button>
                          )}
                      </div>
                    </>
                  )}
                </section>

              <div className="action-buttons document-actions">
                {canRead && detail.doc.current_file && (
                  <button
                    className="btn btn-secondary"
                    onClick={() => handleDownload(detail.doc)}
                  >
                    Télécharger
                  </button>
                )}
                {canWrite && (
                  <>
                    <button
                      className="btn btn-secondary"
                      onClick={() => openEdit(detail.doc)}
                    >
                      Modifier
                    </button>
                    <button
                      className="btn btn-secondary"
                      onClick={openVersion}
                    >
                      Nouvelle version
                    </button>
                    <button className="btn btn-secondary" onClick={showHistory}>
                      Historique
                    </button>
                  </>
                )}
                {canRead && !canWrite && (
                  <button className="btn btn-secondary" onClick={showHistory}>
                    Historique
                  </button>
                )}
                {canDelete && (
                  <button
                    className="btn btn-warning"
                    onClick={() => openDelete(detail.doc)}
                  >
                    Supprimer
                  </button>
                )}
              </div>

              <div className="modal-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={closeDetail}
                >
                  Fermer
                </button>
              </div>
            </>
          ) : (
            <>
              {versionsLoading ? (
                <p className="loading-state" role="status">
                  Chargement...
                </p>
              ) : versions.length === 0 ? (
                <p className="empty-state">Aucune version</p>
              ) : (
                <div className="table-container" tabIndex={0} role="region" aria-label="Tableau des versions">
                  <table
                    className="versions-table"
                    role="grid"
                    aria-label="Historique des versions"
                  >
                    <thead>
                      <tr>
                        <th scope="col">Version</th>
                        <th scope="col">Fichier</th>
                        <th scope="col">Taille</th>
                        <th scope="col">Date</th>
                        <th scope="col">Commentaire</th>
                        <th scope="col">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {versions.map(version => (
                        <tr key={version.id}>
                          <td>v{version.version}</td>
                          <td>{version.filename}</td>
                          <td>{formatSize(version.size)}</td>
                          <td>{formatDate(version.date_creation)}</td>
                          <td>{version.commentaire || '—'}</td>
                          <td className="actions-cell">
                            <div className="action-buttons">
                              <button
                                className="btn btn-sm btn-secondary"
                                onClick={() =>
                                  handleDownloadVersion(
                                    detail.doc,
                                    version
                                  )
                                }
                              >
                                Télécharger
                              </button>
                              {canWrite && (
                                <button
                                  className="btn btn-sm btn-warning"
                                  onClick={() =>
                                    handleRestore(
                                      detail.doc,
                                      version.version
                                    )
                                  }
                                >
                                  Restaurer
                                </button>
                              )}
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              <div className="modal-actions">
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={showInfo}
                >
                  Retour
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={closeDetail}
                >
                  Fermer
                </button>
              </div>
            </>
          )}
        </Modal>
      )}

      {/* ----------------------------------------------------------------- */}
      {/* Modale édition                                                     */}
      {/* ----------------------------------------------------------------- */}
      {editOpen && detail && (
        <Modal onClose={closeEdit} title="Modifier le document">
          <form onSubmit={handleEditSubmit}>
            {editError && (
              <div className="form-error" role="alert">
                {editError}
              </div>
            )}

            <div className="form-group">
              <label htmlFor="edit-titre">Titre *</label>
              <input
                id="edit-titre"
                type="text"
                value={editForm.titre}
                onChange={event =>
                  setEditForm(prev => ({
                    ...prev,
                    titre: event.target.value,
                  }))
                }
                required
              />
            </div>

            <div className="form-group">
              <label htmlFor="edit-description">Description</label>
              <textarea
                id="edit-description"
                rows={2}
                value={editForm.description}
                onChange={event =>
                  setEditForm(prev => ({
                    ...prev,
                    description: event.target.value,
                  }))
                }
              />
            </div>

            <div className="form-group">
              <label htmlFor="edit-category">Catégorie</label>
              <select
                id="edit-category"
                value={editForm.category_id}
                onChange={event =>
                  handleEditCategoryChange(event.target.value)
                }
              >
                <option value="">— Sans catégorie —</option>
                {categories.map(category => (
                  <option key={category.id} value={category.id}>
                    {category.nom}
                  </option>
                ))}
              </select>
            </div>

            {editCategory && editCategory.champs.length > 0 && (
              <fieldset className="metadata-editor">
                <legend>Informations de la catégorie</legend>
                {renderMetadataInputs(
                  editCategory.champs,
                  editForm.meta,
                  (nom, value) =>
                    setEditForm(prev => ({
                      ...prev,
                      meta: { ...prev.meta, [nom]: value },
                    })),
                  'edit-meta'
                )}
              </fieldset>
            )}

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={closeEdit}
              >
                Annuler
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting}
              >
                {submitting ? 'Enregistrement…' : 'Enregistrer'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ----------------------------------------------------------------- */}
      {/* Modale nouvelle version                                            */}
      {/* ----------------------------------------------------------------- */}
      {versionOpen && detail && (
        <Modal onClose={closeVersion} title={`Nouvelle version de « ${detail.doc.titre} »`}>
          <form onSubmit={handleVersionSubmit}>
            {versionError && (
              <div className="form-error" role="alert">
                {versionError}
              </div>
            )}

            <div className="form-group">
              <label htmlFor="version-file">Fichier *</label>
              <input
                id="version-file"
                type="file"
                  accept={DOCUMENT_EXTENSIONS.join(',')}
                  aria-describedby="version-file-hint"
                onChange={event =>
                  setVersionForm(prev => ({
                    ...prev,
                    file: event.target.files?.[0] ?? null,
                  }))
                }
                />
                <p className="form-hint" id="version-file-hint">{FILE_HINT}</p>
            </div>

            <div className="form-group">
              <label htmlFor="version-commentaire">Commentaire</label>
              <input
                id="version-commentaire"
                type="text"
                value={versionForm.commentaire}
                onChange={event =>
                  setVersionForm(prev => ({
                    ...prev,
                    commentaire: event.target.value,
                  }))
                }
              />
            </div>

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={closeVersion}
              >
                Annuler
              </button>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={submitting}
              >
                {submitting ? 'Enregistrement…' : 'Enregistrer la version'}
              </button>
            </div>
          </form>
        </Modal>
      )}

      {/* ----------------------------------------------------------------- */}
      {/* Modale confirmation de suppression                                 */}
      {/* ----------------------------------------------------------------- */}
      {deleteTarget && (
        <Modal onClose={closeDelete} title="Supprimer le document">
          {deleteError && (
            <div className="form-error" role="alert">
              {deleteError}
            </div>
          )}

          <p>
            Voulez-vous vraiment supprimer{' '}
            <strong>{deleteTarget.titre}</strong> ? Le document sera marqué
            comme supprimé (suppression logique).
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
              {submitting ? 'Suppression…' : 'Supprimer'}
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}
