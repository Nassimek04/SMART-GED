/** Types TypeScript correspondant exactement aux schémas backend */

export type UserRole = 'ADMIN' | 'GED_USER';

export interface UserResponse {
  id: string;
  nom: string;
  prenom: string;
  email: string;
  role: UserRole;
  date_creation: string; // ISO datetime string
}

export interface PaginatedUsers {
  items: UserResponse[];
  total: number;
  page: number;
  page_size: number;
}

export interface UserCreateRequest {
  nom: string;
  prenom: string;
  email: string;
  password: string; // 12-128 caractères
}

export interface UserUpdateRequest {
  nom?: string;
  prenom?: string;
  email?: string;
}

export interface ResetPasswordRequest {
  new_password: string; // 12-128 caractères
}

export interface CompteResponse {
  id: string;
  user_id: string;
  actif: boolean;
  date_creation: string;
  derniere_connexion: string | null;
}

export interface LoginRequest {
  email: string;
  password: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
}

export interface TokenPayload {
  sub: string;
  iat: number;
  exp: number;
  jti: string;
  type: 'access';
  iss: 'smartged-ai';
  aud: 'smartged-api';
  tv: number; // token_version
}

export interface AuthContextType {
  user: UserResponse | null;
  token: string | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  permissions: Permission[];
  hasPermission: (permission: Permission) => boolean;
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}

// ---------------------------------------------------------------------------
// Permissions (Sprint 2)
// ---------------------------------------------------------------------------

export type Permission =
  | 'users:read'
  | 'users:write'
  | 'comptes:read'
  | 'comptes:write'
  | 'categories:read'
  | 'categories:write'
  | 'documents:read'
  | 'documents:write'
  | 'documents:delete'
  | 'documents:validate';

export interface PermissionsResponse {
  role: UserRole;
  permissions: Permission[];
}

// ---------------------------------------------------------------------------
// Categories (Sprint 2)
// ---------------------------------------------------------------------------

export type CategoryFieldType =
  | 'texte'
  | 'nombre'
  | 'date'
  | 'booleen'
  | 'liste';

export interface CategoryField {
  nom: string;
  libelle: string;
  type: CategoryFieldType;
  requis: boolean;
  options: string[];
}

export interface Category {
  id: string;
  nom: string;
  description: string | null;
  couleur: string | null;
  icone: string | null;
  champs: CategoryField[];
  actif: boolean;
  date_creation: string;
  date_modification: string;
  created_by: string | null;
  updated_by: string | null;
}

export interface CategoryCreateRequest {
  nom: string;
  description?: string;
  couleur?: string;
  icone?: string;
  champs?: CategoryField[];
}

export interface CategoryUpdateRequest {
  nom?: string;
  description?: string | null;
  couleur?: string | null;
  icone?: string | null;
  champs?: CategoryField[];
  actif?: boolean;
}

export interface PaginatedCategories {
  items: Category[];
  total: number;
  page: number;
  page_size: number;
}

export interface ListCategoriesOptions {
  search?: string;
  includeInactive?: boolean;
}

// ---------------------------------------------------------------------------
// Documents (Sprint 3)
// ---------------------------------------------------------------------------

export interface DocumentVersion {
  id: string;
  document_id: string;
  version: number;
  file_id: string;
  filename: string;
  content_type: string;
  size: number;
  sha256: string;
  commentaire: string | null;
  uploaded_by: string | null;
  date_creation: string;
}

export type ValidationStatus = 'pending' | 'validated' | 'rejected';

export type LifecycleStatus =
  | 'IMPORTE'
  | 'EN_COURS_TRAITEMENT'
  | 'A_VERIFIER'
  | 'INCOMPLET'
  | 'VALIDE'
  | 'ERREUR_TRAITEMENT';

/** Nom choisi pour éviter la collision avec le type DOM `Document`. */
export interface GedDocument {
  id: string;
  titre: string;
  description: string | null;
  category_id: string | null;
  owner_id: string | null;
  metadata: Record<string, unknown>;
  // Révision optimiste des métadonnées (CAS anti lost-update, backend).
  metadata_revision?: number;
  statut: 'actif' | 'supprime';
  statut_verification?: string | null;
  // Validation définitive (Member 2) : les anciens documents sans champ
  // sont exposés par le backend comme « pending ».
  validation_status?: ValidationStatus | string | null;
  lifecycle_status?: LifecycleStatus;
  validated_by?: string | null;
  validated_at?: string | null;
  rejection_reason?: string | null;
  current_version: number;
  date_creation: string;
  date_modification: string;
  created_by: string | null;
  updated_by: string | null;
  deleted_at: string | null;
  deleted_by: string | null;
  current_file: DocumentVersion | null;
}

export interface PaginatedDocuments {
  items: GedDocument[];
  total: number;
  page: number;
  page_size: number;
}

export interface DocumentUpdateRequest {
  titre?: string;
  description?: string;
  category_id?: string;
  metadata?: Record<string, unknown>;
}

export type VerificationStatus =
  | 'non_verifie' | 'en_cours' | 'incomplet' | 'complet' | 'corrige';

export interface VerificationResult {
  document_id: string;
  verifie: boolean;
  statut: string;
  statut_verification: VerificationStatus | string | null;
  category_id: string | null;
  category_nom: string | null;
  champs_obligatoires: string[];
  champs_ok: string[];
  champs_manquants: string[];
  champs_invalides: string[];
  erreurs: string[];
  completeness_percent: number;
  metadata: Record<string, unknown>;
}
export type VerificationStatusResponse = VerificationResult;

export interface CorrectFieldRequest {
  field_name: string;
  value: unknown;
  expected_metadata_revision?: number;
}

export interface CorrectionResponse {
  success: boolean;
  changed: boolean;
  document_id: string;
  field: string;
  value: unknown;
  previous_value: unknown;
  message: string;
  statut_verification: string | null;
  verification: VerificationResult | null;
  metadata_revision?: number | null;
}

export interface ListDocumentsOptions {
  search?: string;
  category_id?: string;
  owner_id?: string;
  include_deleted?: boolean;
}

// ---------------------------------------------------------------------------
// Recherche avancée, historique, validation et tableau de bord (Member 2)
// ---------------------------------------------------------------------------

/** Document d'un résultat de recherche, avec un extrait court (jamais le texte complet). */
export interface SearchDocument extends GedDocument {
  extrait?: string | null;
}

export interface PaginatedSearchDocuments {
  items: SearchDocument[];
  total: number;
  page: number;
  page_size: number;
}

export interface SearchDocumentsOptions {
  q?: string;
  category_id?: string;
  statut?: string;
  statut_validation?: ValidationStatus | string;
  statut_analyse?: AnalysisStatus | string;
  date_debut?: string;
  date_fin?: string;
  owner_id?: string;
  sort?: string;
  order?: string;
}

export interface HistoryEvent {
  event_id: string;
  document_id: string;
  document_version: number | null;
  actor_id: string | null;
  action: string;
  field_name: string | null;
  previous_value: unknown;
  new_value: unknown;
  changes: Record<string, unknown> | null;
  outcome: string;
  provider: string | null;
  model_id: string | null;
  analysis_outcome: string | null;
  confidence: number | null;
  suggestion_id: string | null;
  human_decision: string | null;
  extras: Record<string, unknown>;
  date_creation: string;
}

export interface PaginatedHistory {
  items: HistoryEvent[];
  total: number;
  page: number;
  page_size: number;
}

export interface DocumentHistoryOptions {
  action?: string;
  date_debut?: string;
  date_fin?: string;
}

export interface ValidationResponse {
  document_id: string;
  validation_status: ValidationStatus | string;
  validated_by: string | null;
  validated_at: string | null;
  rejection_reason: string | null;
  /** false = état cible déjà atteint (aucune écriture, aucun événement). */
  changed: boolean;
}

export interface CategoryCount {
  category_id: string | null;
  nom: string;
  count: number;
}

export interface RecentDocument {
  id: string;
  titre: string;
  statut: string;
  validation_status: string;
  category_id: string | null;
  date_creation: string;
}

export interface MonthCount {
  mois: string;
  count: number;
}

export interface DashboardStatsResponse {
  perimetre: string;
  total_documents: number;
  documents_actifs: number;
  /** ADMIN uniquement ; null pour un GED_USER. */
  documents_supprimes: number | null;
  par_categorie: CategoryCount[];
  par_statut_validation: Record<string, number>;
  par_statut_analyse: Record<string, number>;
  par_cycle_de_vie?: Record<string, number>;
  documents_sans_analyse: number;
  taille_totale_octets: number;
  documents_recents: RecentDocument[];
  activite_recente: HistoryEvent[];
  uploads_par_mois: MonthCount[];
}

// ---------------------------------------------------------------------------
// Analyse (Sprint 4)
// ---------------------------------------------------------------------------

export type AnalysisStatus =
  | 'pending'
  | 'processing'
  | 'completed'
  | 'partial'
  | 'failed';

export interface ClassificationCandidate {
  category_id: string;
  category_name: string;
  score: number;
  confidence: number;
  matched_terms: string[];
}

export interface AnalysisEntities {
  dates: string[];
  montants: string[];
  emails: string[];
  telephones: string[];
  numeros: string[];
  pourcentages: string[];
}

export interface DocumentAnalysis {
  id: string;
  document_id: string;
  version: number;
  file_id: string;
  filename: string;
  content_type: string;
  statut: AnalysisStatus;
  extraction_method: string;
  ocr_used: boolean;
  ocr_language: string | null;
  texte_extrait: string | null;
  texte_tronque: boolean;
  text_length: number;
  langue_detectee: string;
  predicted_category_id: string | null;
  predicted_category_name: string | null;
  classification_confidence: number;
  classification_candidates: ClassificationCandidate[];
  resume: string | null;
  mots_cles: string[];
  entites: AnalysisEntities;
  suggested_metadata: Record<string, unknown>;
  // Provenance IA (source de vérité : schémas backend analysis).
  provider?: string | null;
  model_id?: string | null;
  analysis_outcome?: string | null;
  fallback_reason?: string | null;
  duration_seconds?: number | null;
  total_tokens?: number | null;
  evidence?: Record<string, unknown>;
  analysis_run_id?: string | null;
  suggestion_sources?: Record<string, string>;
  disagreements?: Array<Record<string, unknown>>;
  error_code: string | null;
  error_message: string | null;
  analyzed_by: string | null;
  date_creation: string;
  date_modification: string;
  date_analyse: string | null;
}

export interface ApplySuggestionRequest {
  apply_category?: boolean;
  apply_metadata?: boolean;
  overwrite?: boolean;
  expected_run_id?: string;
}

export interface RejectSuggestionRequest {
  expected_run_id?: string;
  reason?: string;
}

export interface FieldDecisionRequest {
  expected_run_id?: string;
  expected_metadata_revision?: number;
  reason?: string;
}

export interface ApplySuggestionResponse {
  document: GedDocument;
  analysis: DocumentAnalysis;
}