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
  login: (email: string, password: string) => Promise<void>;
  logout: () => void;
}