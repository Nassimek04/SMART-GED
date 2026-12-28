/** Page Documents : liste, upload, détail, versions, téléchargement (Sprint 3) */

import {
  Fragment,
  useCallback,
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type FormEvent,
} from 'react';
import { useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../components/Toast';
import { apiClient, ApiError } from '../api/client';
import { VerificationPanel } from '../components/VerificationPanel';
import { CameraAcquisition } from '../components/CameraAcquisition';
import { ReviewOriginal } from '../components/ReviewOriginal';
import { Icon } from '../components/Icon';
import { Modal } from '../components/Modal';
import { WorkspaceHeader } from '../components/WorkspaceHeader';
import {
  LifecycleBadge,
  isProcessingLifecycle,
  lifecycleOf,
  mergeDocumentRefresh,
} from '../components/LifecycleStatus';
import { formatHistoryValue, historyActionLabel } from '../utils/history';
import type {
  AnalysisStatus,
  Category,
  CategoryField,
  DocumentAnalysis,
  DocumentVersion,
  GedDocument,
  HistoryEvent,
  SearchDocument,
  ValidationStatus,
} from '../types';

const PAGE_SIZE = 20;
const HISTORY_PAGE_SIZE = 20;
const DOCUMENT_EXTENSIONS = ['.pdf', '.png', '.jpg', '.jpeg', '.txt', '.docx', '.xlsx', '.pptx'];
const SCAN_EXTENSIONS = ['.pdf', '.png', '.jpg', '.jpeg'];
type UploadSource = 'file' | 'camera' | 'scanner-file';

const FILE_TYPE_LABELS: Record<string, string> = {
  'application/pdf': 'PDF',
  'image/png': 'Image PNG',
  'image/jpeg': 'Image JPEG',
  'text/plain': 'Texte',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'Word',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet': 'Excel',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation': 'PowerPoint',
};

function fileTypeLabel(contentType?: string | null): string {
  if (!contentType) return '—';
  return FILE_TYPE_LABELS[contentType.split(';')[0].trim().toLowerCase()] ?? 'Fichier';
}

function focusDetailHeading(heading: HTMLHeadingElement | null) {
  heading?.focus({ preventScroll: true });
  heading?.scrollIntoView?.({ block: 'start' });
}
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

const VALIDATION_LABELS: Record<string, string> = {
  validated: 'Validé',
  rejected: 'Rejeté',
  pending: 'En attente',
};

/** Statut de validation normalisé (ancien document sans champ = pending). */
function validationStatusOf(doc: GedDocument): ValidationStatus {
  return doc.validation_status === 'validated' ||
    doc.validation_status === 'rejected'
    ? doc.validation_status
    : 'pending';
}

function validationLabel(statut: string | null | undefined): string {
  return (statut && VALIDATION_LABELS[statut]) || 'En attente';
}

function validationBadgeClass(statut: string | null | undefined): string {
  if (statut === 'validated') return 'active';
  if (statut === 'rejected') return 'inactive';
  return 'pending';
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
  const location = useLocation();
  const aiView = new URLSearchParams(location.search).get('vue') === 'ia';
  const analysisHeading = useRef<HTMLHeadingElement>(null);
  const reviewHeading = useRef<HTMLHeadingElement>(null);
  const [openAtAnalysis, setOpenAtAnalysis] = useState(false);
  const { user, hasPermission } = useAuth();
  const { showToast } = useToast();
  const canRead = hasPermission('documents:read');
  const canWrite = hasPermission('documents:write');
  const canDelete = hasPermission('documents:delete');
  const canValidate = hasPermission('documents:validate');
  const isAdmin = user?.role === 'ADMIN';

  // Liste (recherche avancée Member 2)
  const [documents, setDocuments] = useState<SearchDocument[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState('');
  const [searchInput, setSearchInput] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [statutFilter, setStatutFilter] = useState('');
  const [validationFilter, setValidationFilter] = useState('');
  const [analyseFilter, setAnalyseFilter] = useState('');
  const [dateDebut, setDateDebut] = useState('');
  const [dateFin, setDateFin] = useState('');
  const [sortFilter, setSortFilter] = useState('date_creation_desc');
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
  const [historicalVersion, setHistoricalVersion] = useState<DocumentVersion | null>(null);
  const versionsRequest = useRef(0);
  const isHistorical = historicalVersion !== null &&
    historicalVersion.version !== detail?.doc.current_version;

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

  // Traçabilité (Member 2) : timeline paginée du détail
  const [historyEvents, setHistoryEvents] = useState<HistoryEvent[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyLoadingMore, setHistoryLoadingMore] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  // Validation définitive (Member 2)
  const [validationModal, setValidationModal] = useState<
    'validate' | 'reject' | 'reopen' | null
  >(null);
  const [rejectMotif, setRejectMotif] = useState('');
  const [validationError, setValidationError] = useState<string | null>(null);

  // Analyse (Sprint 4)
  const [loadedAnalysis, setAnalysis] = useState<DocumentAnalysis | null>(null);
  const analysisRequest = useRef(0);
  const analysis = loadedAnalysis?.document_id === detail?.doc.id &&
    loadedAnalysis?.version === detail?.doc.current_version ? loadedAnalysis : null;
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisRunning, setAnalysisRunning] = useState(false);
  const [analysisApplying, setAnalysisApplying] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysisTextExpanded, setAnalysisTextExpanded] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [uploadSource, setUploadSource] = useState<UploadSource>('file');

  useEffect(() => {
    setUploadOpen(false);
  }, [location.key]);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const analysisKeysRef = useRef<Map<string, string>>(new Map());
  const prevDetailLifecycleRef = useRef<string | null>(null);
  const [iaQueues, setIaQueues] = useState<{
    attente: SearchDocument[];
    enCours: SearchDocument[];
    aVerifier: SearchDocument[];
    incomplets: SearchDocument[];
    echecs: SearchDocument[];
  }>({ attente: [], enCours: [], aVerifier: [], incomplets: [], echecs: [] });

  const loadDocuments = useCallback(async (opts?: { silent?: boolean }) => {
    if (!opts?.silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const [sort, order] = sortFilter === 'titre_asc' || sortFilter === 'titre_desc'
        ? ['titre', sortFilter.endsWith('_asc') ? 'asc' : 'desc']
        : [
            'date_creation',
            sortFilter.endsWith('_asc') ? 'asc' : 'desc',
          ];
      const data = await apiClient.searchDocuments(page, PAGE_SIZE, {
        q: search || undefined,
        category_id: categoryFilter || undefined,
        // Statut (actif/supprime/tous) : ADMIN uniquement ; le backend
        // force sinon les documents actifs du GED_USER.
        statut: isAdmin ? statutFilter || undefined : undefined,
        statut_validation: validationFilter || undefined,
        statut_analyse: analyseFilter || undefined,
        date_debut: dateDebut || undefined,
        date_fin: dateFin || undefined,
        sort,
        order,
      });
      setDocuments(data.items);
      setTotal(data.total);
    } catch (err) {
      if (opts?.silent) return;
      const message = errorMessage(err, 'Erreur lors du chargement');
      setError(message);
      showToast('error', message);
    } finally {
      if (!opts?.silent) setLoading(false);
    }
  }, [
    page,
    search,
    categoryFilter,
    statutFilter,
    validationFilter,
    analyseFilter,
    dateDebut,
    dateFin,
    sortFilter,
    isAdmin,
    showToast,
  ]);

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

  const resetFilters = () => {
    setPage(1);
    setSearch('');
    setSearchInput('');
    setCategoryFilter('');
    setStatutFilter('');
    setValidationFilter('');
    setAnalyseFilter('');
    setDateDebut('');
    setDateFin('');
    setSortFilter('date_creation_desc');
  };

  // -----------------------------------------------------------------------
  // Upload
  // -----------------------------------------------------------------------
  const openUpload = () => {
    setUploadSource('file');
    setUploadForm(emptyUploadForm());
    setUploadError(null);
    setUploadOpen(true);
  };

  const closeUpload = () => {
    setUploadOpen(false);
    setUploadError(null);
  };

  const chooseUploadSource = (source: UploadSource) => {
    setUploadSource(source);
    setUploadForm(prev => ({ ...prev, file: null }));
    setUploadError(null);
  };

  const handleUploadCategoryChange = (categoryId: string) => {
    // Changement de catégorie : les champs dynamiques changent de modèle.
    setUploadForm(prev => ({ ...prev, category_id: categoryId, meta: {} }));
  };

  const handleUploadSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setUploadError(null);

    const file = uploadForm.file;
    const fileError = uploadSource === 'scanner-file' && file &&
      !SCAN_EXTENSIONS.some(extension => file.name.toLowerCase().endsWith(extension))
      ? 'Sélectionnez un PDF, PNG ou JPEG produit par le scanner.'
      : fileValidationError(file);
    if (fileError || !file) {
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
      formData.append('file', file);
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
    async (docId: string, opts?: { silent?: boolean }) => {
      const request = ++analysisRequest.current;
      if (!opts?.silent) {
        setAnalysisLoading(true);
        setAnalysis(null);
        setAnalysisError(null);
        setAnalysisTextExpanded(false);
      }
      try {
        const data = await apiClient.getDocumentAnalysis(docId);
        if (request === analysisRequest.current) setAnalysis(data ?? null);
      } catch (err) {
        if (request !== analysisRequest.current) return;
        if (err instanceof ApiError && err.status === 404) {
          // Pas d'analyse : état « non analysé », pas une erreur.
          setAnalysis(null);
        } else if (!opts?.silent) {
          const message = errorMessage(
            err,
            "Erreur lors du chargement de l'analyse"
          );
          setAnalysisError(message);
          showToast('error', message);
        }
      } finally {
        if (request === analysisRequest.current) setAnalysisLoading(false);
      }
    },
    [showToast]
  );

  // -----------------------------------------------------------------------
  // Détail + historique
  // -----------------------------------------------------------------------
  useEffect(() => {
    const heading = analysisHeading.current;
    if (openAtAnalysis && detail?.tab === 'info' && !isHistorical && heading) {
      focusDetailHeading(heading);
      setOpenAtAnalysis(false);
    }
  }, [detail?.tab, isHistorical, openAtAnalysis]);

  const openDetail = (doc: GedDocument, atAnalysis = false) => {
    setOpenAtAnalysis(atAnalysis);
    setHistoricalVersion(null);
    setDetail({ doc, tab: 'info' });
    setVersions([]);
    setHistoryEvents([]);
    setHistoryTotal(0);
    setHistoryPage(1);
    setHistoryError(null);
  };

  const closeDetail = () => {
    setHistoricalVersion(null);
    ++versionsRequest.current;
    ++analysisRequest.current;
    setDetail(null);
    setVersions([]);
    setHistoryEvents([]);
    setHistoryTotal(0);
    setHistoryPage(1);
    setHistoryError(null);
    setAnalysis(null);
    setAnalysisError(null);
    setAnalysisTextExpanded(false);
  };

  const detailId = detail?.doc.id;
  const currentVersion = detail?.doc.current_version;
  useEffect(() => {
    if (detailId) {
      setAnalysisTextExpanded(false);
      void loadAnalysis(detailId);
    }
  }, [detailId, currentVersion, loadAnalysis]);

  const refreshDetail = useCallback(async (docId: string) => {
    try {
      const fresh = await apiClient.getDocument(docId);
      if (!fresh || fresh.id !== docId) return null;
      setDetail(prev =>
        prev && prev.doc.id === docId &&
          fresh.current_version >= prev.doc.current_version &&
          (fresh.metadata_revision ?? 0) >= (prev.doc.metadata_revision ?? 0)
          ? { ...prev, doc: mergeDocumentRefresh(prev.doc, fresh) }
          : prev
      );
      return fresh;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => {
    if (detailId) void refreshDetail(detailId);
  }, [detailId, refreshDetail]);

  // Rafraîchissement borné tant qu'un traitement automatique est en cours.
  const hasProcessingInList = documents.some(doc =>
    isProcessingLifecycle(lifecycleOf(doc)),
  );
  useEffect(() => {
    if (!hasProcessingInList) return;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void loadDocuments({ silent: true });
    }, 3000);
    return () => window.clearInterval(timer);
  }, [hasProcessingInList, loadDocuments]);

  const detailLifecycle = detail ? lifecycleOf(detail.doc) : null;
  const detailNeedsPolling = Boolean(
    detail &&
      (detail.doc.lifecycle_status
        ? isProcessingLifecycle(detail.doc.lifecycle_status)
        : analysis?.statut === 'pending' || analysis?.statut === 'processing'),
  );
  useEffect(() => {
    if (!detail || !detailNeedsPolling) return;
    const docId = detail.doc.id;
    const timer = window.setInterval(() => {
      if (document.hidden) return;
      void refreshDetail(docId);
      void loadAnalysis(docId, { silent: true });
    }, 3000);
    return () => window.clearInterval(timer);
  }, [detail?.doc.id, detailNeedsPolling, refreshDetail, loadAnalysis]);

  useEffect(() => {
    const prev = prevDetailLifecycleRef.current;
    if (
      detail &&
      prev &&
      isProcessingLifecycle(prev as never) &&
      detailLifecycle &&
      !isProcessingLifecycle(detailLifecycle)
    ) {
      showToast('success', 'Analyse terminée');
      void loadDocuments({ silent: true });
    }
    prevDetailLifecycleRef.current = detailLifecycle;
  }, [detail?.doc.id, detailLifecycle, loadDocuments, showToast]);

  const loadIaQueues = useCallback(async () => {
    try {
      const [attente, enCours, terminees, partielles, echecs] =
        await Promise.all([
          apiClient.searchDocuments(1, 6, { statut_analyse: 'pending' }),
          apiClient.searchDocuments(1, 6, { statut_analyse: 'processing' }),
          apiClient.searchDocuments(1, 6, { statut_analyse: 'completed' }),
          apiClient.searchDocuments(1, 6, { statut_analyse: 'partial' }),
          apiClient.searchDocuments(1, 6, { statut_analyse: 'failed' }),
        ]);
      const aVerifier = [...terminees.items, ...partielles.items].filter(
        doc => lifecycleOf(doc) === 'A_VERIFIER',
      );
      const incomplets = [...terminees.items, ...partielles.items].filter(
        doc => lifecycleOf(doc) === 'INCOMPLET',
      );
      setIaQueues({
        attente: attente.items.filter(doc => lifecycleOf(doc) === 'IMPORTE'),
        enCours: enCours.items,
        aVerifier,
        incomplets,
        echecs: echecs.items,
      });
    } catch {
      // Aperçu non bloquant : la liste principale reste la source de vérité.
    }
  }, []);

  useEffect(() => {
    if (!aiView || !canRead) return;
    void loadIaQueues();
    const timer = window.setInterval(() => {
      if (!document.hidden) void loadIaQueues();
    }, 4000);
    return () => window.clearInterval(timer);
  }, [aiView, canRead, loadIaQueues]);

  const loadVersions = useCallback(async (docId: string) => {
    const request = ++versionsRequest.current;
    setVersionsLoading(true);
    try {
      const data = await apiClient.listDocumentVersions(docId);
      if (request === versionsRequest.current) {
        setVersions((data ?? []).filter(version => version.document_id === docId));
      }
    } catch (err) {
      if (request !== versionsRequest.current) return;
      const message = errorMessage(err, 'Erreur lors du chargement');
      showToast('error', message);
    } finally {
      if (request === versionsRequest.current) setVersionsLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    if (canRead && detailId) void loadVersions(detailId);
  }, [canRead, detailId, currentVersion, loadVersions]);

  const loadHistory = useCallback(
    async (docId: string, pageToLoad = 1, append = false) => {
      if (append) {
        setHistoryLoadingMore(true);
      } else {
        setHistoryLoading(true);
      }
      setHistoryError(null);
      try {
        const data = await apiClient.getDocumentHistory(
          docId,
          pageToLoad,
          HISTORY_PAGE_SIZE
        );
        const items = data?.items ?? [];
        setHistoryEvents(prev =>
          append ? [...prev, ...items] : items
        );
        setHistoryTotal(data?.total ?? items.length);
        setHistoryPage(pageToLoad);
      } catch (err) {
        const message = errorMessage(
          err,
          'Erreur lors du chargement de l’historique'
        );
        setHistoryError(message);
        showToast('error', message);
      } finally {
        setHistoryLoading(false);
        setHistoryLoadingMore(false);
      }
    },
    [showToast]
  );

  const showHistory = () => {
    if (!detail) return;
    setDetail({ ...detail, tab: 'history' });
    loadVersions(detail.doc.id);
    void loadHistory(detail.doc.id, 1, false);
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
    const keyId = `${detail.doc.id}:${detail.doc.current_version ?? 'current'}`;
    let idempotencyKey = analysisKeysRef.current.get(keyId);
    if (!idempotencyKey) {
      idempotencyKey = globalThis.crypto?.randomUUID
        ? globalThis.crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
      analysisKeysRef.current.set(keyId, idempotencyKey);
    }
    try {
      const result = await apiClient.runDocumentAnalysis(
        detail.doc.id,
        undefined,
        idempotencyKey,
      );
      if (result && ['completed', 'partial', 'failed'].includes(result.statut)) {
        analysisKeysRef.current.delete(keyId);
      }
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
      if (err instanceof ApiError && err.status === 409) {
        const backendMessage = err.message || '';
        const message = /déjà en cours|en cours/i.test(backendMessage)
          ? backendMessage
          : 'Un traitement est déjà en cours pour ce document. Le statut sera actualisé automatiquement.';
        setAnalysisError(message);
        showToast('error', message);
        void loadAnalysis(detail.doc.id, { silent: true });
        void refreshDetail(detail.doc.id);
      } else {
        const message = errorMessage(err, "Erreur lors de l'analyse");
        setAnalysisError(message);
        showToast('error', message);
      }
    } finally {
      setAnalysisRunning(false);
    }
  };

  const handleRetryDocument = async (doc: SearchDocument) => {
    if (retryingId) return;
    setRetryingId(doc.id);
    const idempotencyKey = globalThis.crypto?.randomUUID
      ? globalThis.crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
    try {
      await apiClient.runDocumentAnalysis(doc.id, undefined, idempotencyKey);
      showToast('success', 'Traitement relancé');
    } catch (err) {
      const message =
        err instanceof ApiError && err.status === 409
          ? 'Un traitement est déjà en cours pour ce document.'
          : errorMessage(err, 'Erreur lors du relancement du traitement');
      showToast('error', message);
    } finally {
      setRetryingId(null);
      await loadDocuments({ silent: true });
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
        await loadHistory(detail.doc.id, 1, false);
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
      await loadHistory(doc.id, 1, false);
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
  // Validation définitive (Member 2)
  // -----------------------------------------------------------------------
  const openValidation = (
    action: 'validate' | 'reject' | 'reopen'
  ) => {
    setValidationError(null);
    setRejectMotif('');
    setValidationModal(action);
  };

  const closeValidation = () => {
    setValidationModal(null);
    setValidationError(null);
  };

  const handleValidationSubmit = async () => {
    if (!detail || !validationModal) return;
    setValidationError(null);

    if (
      validationModal === 'reject' &&
      !rejectMotif.trim()
    ) {
      setValidationError('Le motif de rejet est requis.');
      return;
    }

    setSubmitting(true);
    try {
      const result =
        validationModal === 'validate'
          ? await apiClient.validateDocument(detail.doc.id)
          : validationModal === 'reject'
            ? await apiClient.rejectDocument(
                detail.doc.id,
                rejectMotif.trim()
              )
            : await apiClient.reopenDocument(detail.doc.id);

      // La réponse fait foi : mise à jour locale du détail et de la liste.
      const fields = {
        validation_status: result.validation_status,
        validated_by: result.validated_by,
        validated_at: result.validated_at,
        rejection_reason: result.rejection_reason,
      };
      const withValidation = <T extends GedDocument,>(doc: T): T => ({
        ...doc,
        ...fields,
        lifecycle_status: result.validation_status === 'validated' ? 'VALIDE'
          : doc.lifecycle_status === 'VALIDE' ? undefined : doc.lifecycle_status,
      });
      setDetail(prev =>
        prev && prev.doc.id === result.document_id
          ? { ...prev, doc: withValidation(prev.doc) }
          : prev
      );
      setDocuments(prev =>
        prev.map(doc =>
          doc.id === result.document_id ? withValidation(doc) : doc
        )
      );
      showToast(
        'success',
        validationModal === 'validate'
          ? 'Document validé'
          : validationModal === 'reject'
            ? 'Document rejeté'
            : 'Validation rouverte'
      );
      closeValidation();
    } catch (err) {
      const backendMessage = err instanceof ApiError ? err.message || '' : '';
      const message =
        err instanceof ApiError && err.status === 409 && /catégor/i.test(backendMessage)
          ? 'La définition de la catégorie est en cours de modification : réessayez dans quelques instants.'
          : errorMessage(
              err,
              'Erreur lors de la mise à jour de la validation',
            );
      setValidationError(message);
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

  const historyChangeSummary = (event: HistoryEvent): string | null => {
    if (event.changes && Object.keys(event.changes).length > 0) {
      return Object.entries(event.changes)
        .map(([field, change]) => {
          if (
            change !== null &&
            typeof change === 'object' &&
            !Array.isArray(change) &&
            ('previous' in (change as Record<string, unknown>) ||
              'new' in (change as Record<string, unknown>))
          ) {
            const c = change as { previous?: unknown; new?: unknown };
            return `${field} : ${formatHistoryValue(c.previous)} → ${formatHistoryValue(c.new)}`;
          }
          return `${field} : ${formatHistoryValue(change)}`;
        })
        .join(' · ');
    }
    if (event.previous_value != null || event.new_value != null) {
      return `${formatHistoryValue(event.previous_value)} → ${formatHistoryValue(event.new_value)}`;
    }
    return null;
  };

  // -----------------------------------------------------------------------
  // Rendu principal
  // -----------------------------------------------------------------------
  return (
    <div className="documents-page">
      <WorkspaceHeader />
      <main className="dashboard-content">
        <div className="page-header">
          <h1>{aiView ? 'Centre IA' : 'Documents'}</h1>
          <p>{aiView
            ? 'Choisissez un document pour consulter son texte extrait, sa classification et les suggestions à vérifier.'
            : isAdmin ? 'Tous les documents de l’espace' : 'Vos documents'}</p>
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
                placeholder="Titre, fichier, texte extrait, résumé..."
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

        <section className="advanced-filters" aria-label="Filtres avancés">
          <span className="advanced-filters-title">Filtres avancés</span>

          {isAdmin && (
            <div className="form-group">
              <label htmlFor="document-statut-filter">Statut</label>
              <select
                id="document-statut-filter"
                value={statutFilter}
                onChange={event => {
                  setPage(1);
                  setStatutFilter(event.target.value);
                }}
              >
                <option value="">Actifs</option>
                <option value="supprime">Supprimés</option>
                <option value="tous">Tous</option>
              </select>
            </div>
          )}

          <div className="form-group">
            <label htmlFor="document-validation-filter">
              Statut de validation
            </label>
            <select
              id="document-validation-filter"
              value={validationFilter}
              onChange={event => {
                setPage(1);
                setValidationFilter(event.target.value);
              }}
            >
              <option value="">Toutes les validations</option>
              <option value="pending">En attente</option>
              <option value="validated">Validé</option>
              <option value="rejected">Rejeté</option>
            </select>
          </div>

          <div className="form-group">
            <label htmlFor="document-analyse-filter">Statut d’analyse</label>
            <select
              id="document-analyse-filter"
              value={analyseFilter}
              onChange={event => {
                setPage(1);
                setAnalyseFilter(event.target.value);
              }}
            >
              <option value="">Toutes les analyses</option>
              <option value="pending">En attente</option>
              <option value="processing">En cours</option>
              <option value="completed">Terminée</option>
              <option value="partial">Partielle</option>
              <option value="failed">Échec</option>
            </select>
          </div>

          <div className="form-group">
            <label htmlFor="document-date-debut">Créés à partir du</label>
            <input
              id="document-date-debut"
              type="date"
              value={dateDebut}
              onChange={event => {
                setPage(1);
                setDateDebut(event.target.value);
              }}
            />
          </div>

          <div className="form-group">
            <label htmlFor="document-date-fin">Créés jusqu’au</label>
            <input
              id="document-date-fin"
              type="date"
              value={dateFin}
              onChange={event => {
                setPage(1);
                setDateFin(event.target.value);
              }}
            />
          </div>

          <div className="form-group">
            <label htmlFor="document-sort-filter">Tri</label>
            <select
              id="document-sort-filter"
              value={sortFilter}
              onChange={event => {
                setPage(1);
                setSortFilter(event.target.value);
              }}
            >
              <option value="date_creation_desc">Plus récents</option>
              <option value="date_creation_asc">Plus anciens</option>
              <option value="titre_asc">Titre A-Z</option>
              <option value="titre_desc">Titre Z-A</option>
            </select>
          </div>

          <button
            type="button"
            className="btn btn-secondary advanced-filters-reset"
            onClick={resetFilters}
          >
            Réinitialiser les filtres
          </button>
        </section>

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button className="btn btn-secondary btn-sm" onClick={() => void loadDocuments()}>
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
            {aiView && canRead && (
              <section className="centre-ia-queues" aria-label="Files de traitement IA">
                {(
                  [
                    ['En attente de traitement', iaQueues.attente, 'pending'],
                    ['Traitement en cours', iaQueues.enCours, 'processing'],
                    ['À vérifier', iaQueues.aVerifier, 'completed'],
                    ['Incomplets', iaQueues.incomplets, 'completed'],
                    ['Échecs', iaQueues.echecs, 'failed'],
                  ] as const
                ).map(([label, items, filter]) => (
                  <div className="queue-card" key={label}>
                    <h3>{label}</h3>
                    {items.length === 0 ? (
                      <p className="empty-state">Aucun document</p>
                    ) : (
                      <ul className="queue-list">
                        {items.map(item => (
                          <li key={item.id}>
                            <button
                              type="button"
                              className="queue-title"
                              onClick={() => openDetail(item, true)}
                            >
                              {item.titre}
                            </button>
                            <LifecycleBadge status={lifecycleOf(item)} />
                            {label === 'Échecs' && canWrite && (
                              <button
                                type="button"
                                className="btn btn-warning btn-sm"
                                disabled={retryingId === item.id}
                                onClick={() => void handleRetryDocument(item)}
                              >
                                Réessayer
                              </button>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setAnalyseFilter(filter)}
                    >
                      Voir tout
                    </button>
                  </div>
                ))}
              </section>
            )}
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
                    <th scope="col">Validation</th>
                    <th scope="col">Cycle de vie</th>
                    <th scope="col">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {documents.length === 0 ? (
                    <tr>
                      <td colSpan={10} className="empty-state">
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
                              <button type="button" className="record-title" onClick={() => openDetail(doc, aiView)}>
                                {doc.titre}
                              </button>
                              {doc.current_file && <small>{doc.current_file.filename}</small>}
                              {doc.extrait && (
                                <small className="search-extrait">
                                  {doc.extrait}
                                </small>
                              )}
                              {canRead && (
                                <button type="button" className="btn btn-sm btn-analysis"
                                  aria-label={`Voir l’analyse IA de ${doc.titre}`}
                                  onClick={() => openDetail(doc, true)}>
                                  <Icon name="verify" /> Analyse IA
                                </button>
                              )}
                            </span>
                          </div>
                        </th>
                        <td>{categoryLabel(doc.category_id)}</td>
                        <td><span className="version-tag">v{doc.current_version}</span></td>
                        <td>{fileTypeLabel(doc.current_file?.content_type)}</td>
                        <td className="numeric-cell">{formatSize(doc.current_file?.size)}</td>
                        <td className="date-cell"><time dateTime={doc.date_modification}>{formatDate(doc.date_modification)}</time></td>
                        <td>
                          <span className={`status-badge ${verificationBadgeClass(doc.statut_verification)}`}>
                            {verificationLabel(doc.statut_verification)}
                          </span>
                        </td>
                        <td>
                          <span className={`status-badge ${validationBadgeClass(validationStatusOf(doc))}`}>
                            {validationLabel(validationStatusOf(doc))}
                          </span>
                        </td>
                        <td>
                          <LifecycleBadge status={lifecycleOf(doc)} />
                        </td>
                        <td className="actions-cell">
                          <div className="action-buttons">
                            <button
                              className="btn btn-sm btn-secondary"
                              onClick={() => openDetail(doc, aiView)}
                              title="Ouvrir"
                            >
                              Ouvrir <Icon name="arrow" />
                            </button>
                            {lifecycleOf(doc) === 'ERREUR_TRAITEMENT' && canWrite && (
                              <button
                                type="button"
                                className="btn btn-sm btn-warning"
                                disabled={retryingId === doc.id}
                                onClick={() => void handleRetryDocument(doc)}
                              >
                                Réessayer
                              </button>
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
              <label htmlFor="doc-source">Source du document</label>
              <select id="doc-source" value={uploadSource} disabled={submitting}
                onChange={event => chooseUploadSource(event.target.value as UploadSource)}>
                <option value="file">Fichier</option>
                <option value="camera">Caméra</option>
                <option value="scanner-file">Fichier issu d’un scanner</option>
              </select>
            </div>
            {uploadSource === 'camera' ? (
              <CameraAcquisition disabled={submitting}
                onFile={file => setUploadForm(prev => ({ ...prev, file }))}
                onCancel={() => chooseUploadSource('file')} />
            ) : (
              <div className="form-group">
                <label htmlFor="doc-file">Fichier *</label>
                <input key={uploadSource} id="doc-file" type="file" disabled={submitting}
                  accept={(uploadSource === 'scanner-file' ? SCAN_EXTENSIONS : DOCUMENT_EXTENSIONS).join(',')}
                  aria-describedby="doc-file-hint"
                  onChange={event => setUploadForm(prev => ({
                    ...prev, file: event.target.files?.[0] ?? null,
                  }))}
                />
                <p className="form-hint" id="doc-file-hint">
                  {uploadSource === 'scanner-file'
                    ? 'Enregistrez le document avec le logiciel du scanner, puis choisissez le PDF, PNG ou JPEG (20 Mio maximum). SmartGED ne commande pas directement le scanner.'
                    : FILE_HINT}
                </p>
              </div>
            )}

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
                disabled={submitting || (uploadSource === 'camera' && !uploadForm.file)}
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
        <Modal onClose={closeDetail} title={detail.doc.titre} className="review-modal" view={detail.tab}>
          <div hidden={detail.tab !== 'info'}>
            <div className="review-filebar">
              <span>Version courante : v{detail.doc.current_version}</span>
              <LifecycleBadge status={lifecycleOf(detail.doc)} />
              {(canRead || canWrite) && <button type="button" className="btn btn-secondary btn-sm" onClick={showHistory}>
                Historique
              </button>}
              {!isHistorical && (
                <nav className="review-jumps" aria-label="Sections de la revue">
                  <button type="button" className="btn btn-secondary btn-sm"
                    onClick={() => focusDetailHeading(analysisHeading.current)}>
                    <Icon name="verify" /> Aller à l’analyse IA
                  </button>
                  <button type="button" className="btn btn-secondary btn-sm"
                    onClick={() => focusDetailHeading(reviewHeading.current)}>
                    Aller à la revue humaine
                  </button>
                </nav>
              )}
            </div>
            <div className="review-desk">
              {canRead && (
                <ReviewOriginal
                  document={detail.doc}
                  versions={versions}
                  selected={historicalVersion}
                  loading={versionsLoading}
                  onSelect={setHistoricalVersion}
                  onDownloadVersion={version => void handleDownloadVersion(detail.doc, version)}
                />
              )}
              {isHistorical && (
                <section className="review-readonly" aria-label="Consultation historique">
                  <h3>Consultation seule</h3>
                  <p>
                    Cette vue affiche uniquement le fichier de la version historique.
                    L’analyse, les corrections et la validation concernent la version courante.
                  </p>
                </section>
              )}
              {/* Keep the current form mounted while consulting older files or history. */}
              <div className="review-current" hidden={isHistorical}>
              <div className="review-context">
                <h3>Revue de la version v{detail.doc.current_version}</h3>
                <p>Catégorie actuelle : <strong>{categoryLabel(detail.doc.category_id)}</strong></p>
                <dl className="review-current-metadata">
                  {Object.entries(detail.doc.metadata).map(([key, value]) => (
                    <div key={key}><dt>{key}</dt><dd>{metaDisplay(value)}</dd></div>
                  ))}
                </dl>
                {!Object.keys(detail.doc.metadata).length && <p>Aucune métadonnée enregistrée.</p>}
              </div>
              <details className="review-details">
                <summary>Informations du document</summary>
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
                  {fileTypeLabel(detail.doc.current_file?.content_type)}
                </dd>
                <dt>Taille</dt>
                <dd>{formatSize(detail.doc.current_file?.size)}</dd>
                <dt>Créé le</dt>
                <dd>{formatDate(detail.doc.date_creation)}</dd>
                <dt>Modifié le</dt>
                <dd>{formatDate(detail.doc.date_modification)}</dd>
                </dl>
              </details>

              <h3 className="review-heading" tabIndex={-1} ref={reviewHeading}>Revue humaine</h3>
              <VerificationPanel
                key={`${detail.doc.id}:${detail.doc.current_version}`}
                analysis={analysis ?? null}
                document={detail.doc}
                category={detail.doc.category_id ? selectedCategory(detail.doc.category_id) ?? null : null}
                canWrite={canWrite}
                showAnalysisSummary={false}
                onRefreshed={async () => { await refreshDetail(detail.doc.id); await loadDocuments(); }}
              />

              <section
                className="verification-panel validation-panel"
                aria-label="Validation définitive"
              >
                <div className="verification-heading">
                  <span className="tile-icon"><Icon name="verify" /></span>
                  <h3>Validation définitive</h3>
                  <span className={`status-badge ${validationBadgeClass(validationStatusOf(detail.doc))}`}>
                    {validationLabel(validationStatusOf(detail.doc))}
                  </span>
                </div>

                {validationStatusOf(detail.doc) === 'validated' && (
                  <p>
                    Validé par {detail.doc.validated_by ?? '—'} le{' '}
                    {formatDate(detail.doc.validated_at ?? null)}
                  </p>
                )}
                {validationStatusOf(detail.doc) === 'rejected' &&
                  detail.doc.rejection_reason && (
                    <p className="validation-motif">
                      Motif du rejet : {detail.doc.rejection_reason}
                    </p>
                  )}

                {detail.doc.statut !== 'actif' ? (
                  <p>Document supprimé : validation impossible.</p>
                ) : canValidate ? (
                  <>
                  <div className="action-buttons">
                    {validationStatusOf(detail.doc) !== 'validated' && (
                      <button
                        type="button"
                        className="btn btn-success"
                        disabled={Boolean(
                          detail.doc.lifecycle_status &&
                            ['IMPORTE', 'EN_COURS_TRAITEMENT', 'ERREUR_TRAITEMENT'].includes(
                              detail.doc.lifecycle_status as string,
                            ),
                        )}
                        title="Terminez d’abord le traitement automatique et la revue humaine avant la validation définitive."
                        onClick={() => openValidation('validate')}
                      >
                        Valider
                      </button>
                    )}
                    {validationStatusOf(detail.doc) === 'pending' && (
                      <button
                        type="button"
                        className="btn btn-warning"
                        onClick={() => openValidation('reject')}
                      >
                        Rejeter
                      </button>
                    )}
                    {validationStatusOf(detail.doc) !== 'pending' && (
                      <button
                        type="button"
                        className="btn btn-secondary"
                        onClick={() => openValidation('reopen')}
                      >
                        Rouvrir
                      </button>
                    )}
                  </div>
                  {detail.doc.lifecycle_status &&
                    ['IMPORTE', 'EN_COURS_TRAITEMENT', 'ERREUR_TRAITEMENT'].includes(
                      detail.doc.lifecycle_status as string,
                    ) && (
                      <p>Validation disponible après la revue humaine.</p>
                    )}
                  </>
                ) : (
                  <p>
                    Validation réservée aux utilisateurs autorisés
                    (documents:validate).
                  </p>
                )}
              </section>

                {/* ------------------------------------------------------ */}
                {/* Analyse (Sprint 4)                                      */}
                {/* ------------------------------------------------------ */}
                <section
                  className="analysis-panel"
                  aria-label="Analyse du document"
                >
                  <div className="analysis-heading">
                    <h3 tabIndex={-1} ref={analysisHeading}>Analyse IA</h3>
                    <button type="button" className="btn btn-secondary btn-sm"
                      onClick={() => focusDetailHeading(reviewHeading.current)}>
                      Revoir les suggestions
                    </button>
                  </div>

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
                      {detail.doc.lifecycle_status === 'IMPORTE' && (
                        <p role="status">
                          Traitement automatique en attente…
                        </p>
                      )}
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
                            {canWrite && (
                              <button
                                type="button"
                                className="btn btn-warning btn-sm"
                                onClick={handleRunAnalysis}
                                disabled={analysisRunning}
                              >
                                Réessayer
                              </button>
                            )}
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
                  </>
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
              </div>
            </div>
          </div>
          {detail.tab === 'history' && (
            <>
              <section
                className="history-section"
                aria-label="Traçabilité du document"
              >
                <h3>Traçabilité</h3>

                {historyLoading ? (
                  <p className="loading-state" role="status">
                    <span className="spinner-small" aria-hidden="true" />{' '}
                    Chargement de l’historique...
                  </p>
                ) : historyError ? (
                  <>
                    <div className="form-error" role="alert">
                      {historyError}
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() =>
                        void loadHistory(detail.doc.id, 1, false)
                      }
                    >
                      Réessayer
                    </button>
                  </>
                ) : historyEvents.length === 0 ? (
                  <p className="empty-state">Aucun événement d’historique</p>
                ) : (
                  <>
                    <ol className="history-timeline">
                      {historyEvents.map(event => (
                        <li key={event.event_id} className="history-event">
                          <div className="history-event-head">
                            <strong>{historyActionLabel(event)}</strong>
                            <time dateTime={event.date_creation}>
                              {formatDate(event.date_creation)}
                            </time>
                          </div>
                          <p className="history-event-meta">
                            Acteur : {event.actor_id ?? '—'}
                            {event.field_name
                              ? ` · Champ : ${event.field_name}`
                              : ''}
                            {event.document_version
                              ? ` · Version v${event.document_version}`
                              : ''}
                            {event.outcome === 'failed' ? ' · Échec' : ''}
                          </p>
                          {historyChangeSummary(event) && (
                            <p className="history-event-change">
                              {historyChangeSummary(event)}
                            </p>
                          )}
                          {typeof event.extras?.motif === 'string' && (
                            <p className="history-event-motif">
                              Motif : {event.extras.motif}
                            </p>
                          )}
                        </li>
                      ))}
                    </ol>
                    {historyEvents.length < historyTotal && (
                      <button
                        type="button"
                        className="btn btn-secondary history-load-more"
                        onClick={() =>
                          void loadHistory(
                            detail.doc.id,
                            historyPage + 1,
                            true
                          )
                        }
                        disabled={historyLoadingMore}
                      >
                        {historyLoadingMore
                          ? 'Chargement…'
                          : 'Charger plus'}
                      </button>
                    )}
                  </>
                )}
              </section>

              <h3>Versions</h3>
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
                              {canRead && detail.doc.statut === 'actif' && (
                                  <button
                                    className="btn btn-sm btn-secondary"
                                    onClick={() => {
                                      setHistoricalVersion(version.version === detail.doc.current_version ? null : version);
                                      showInfo();
                                    }}
                                  >
                                    Aperçu
                                  </button>
                                )}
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
      {/* Modale validation définitive (Member 2)                            */}
      {/* ----------------------------------------------------------------- */}
      {validationModal && detail && (
        <Modal
          onClose={closeValidation}
          title={
            validationModal === 'validate'
              ? 'Valider le document'
              : validationModal === 'reject'
                ? 'Rejeter le document'
                : 'Rouvrir la validation'
          }
        >
          <form
            onSubmit={event => {
              event.preventDefault();
              void handleValidationSubmit();
            }}
          >
            {validationError && (
              <div className="form-error" role="alert">
                {validationError}
              </div>
            )}

            {validationModal === 'validate' && (
              <p>
                Valider définitivement <strong>{detail.doc.titre}</strong> ?
                La vérification doit être terminée et les champs
                obligatoires valides.
              </p>
            )}

            {validationModal === 'reject' && (
              <div className="form-group">
                <label htmlFor="reject-motif">Motif du rejet *</label>
                <textarea
                  id="reject-motif"
                  rows={3}
                  value={rejectMotif}
                  onChange={event => setRejectMotif(event.target.value)}
                  maxLength={1000}
                  required
                />
              </div>
            )}

            {validationModal === 'reopen' && (
              <p>
                Rouvrir la validation de{' '}
                <strong>{detail.doc.titre}</strong> ? Le document repassera
                en attente de validation.
              </p>
            )}

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={closeValidation}
              >
                Annuler
              </button>
              <button
                type="submit"
                className={
                  validationModal === 'reject'
                    ? 'btn btn-warning'
                    : validationModal === 'validate'
                      ? 'btn btn-success'
                      : 'btn btn-primary'
                }
                disabled={submitting}
              >
                {submitting
                  ? 'Enregistrement…'
                  : validationModal === 'validate'
                    ? 'Valider définitivement'
                    : validationModal === 'reject'
                      ? 'Rejeter'
                      : 'Rouvrir'}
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
