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
  | 'categories:write';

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