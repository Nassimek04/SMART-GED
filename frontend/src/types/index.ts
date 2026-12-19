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
  | 'documents:delete';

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

/** Nom choisi pour éviter la collision avec le type DOM `Document`. */
export interface GedDocument {
  id: string;
  titre: string;
  description: string | null;
  category_id: string | null;
  owner_id: string | null;
  metadata: Record<string, unknown>;
  statut: 'actif' | 'supprime';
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

export interface ListDocumentsOptions {
  search?: string;
  category_id?: string;
  owner_id?: string;
  include_deleted?: boolean;
}