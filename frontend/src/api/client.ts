/** Client API centralisé pour communiquer avec le backend FastAPI */

import type {
  LoginRequest,
  LoginResponse,
  UserResponse,
  PaginatedUsers,
  UserCreateRequest,
  UserUpdateRequest,
  CompteResponse,
  PermissionsResponse,
  Category,
  CategoryCreateRequest,
  CategoryUpdateRequest,
  PaginatedCategories,
  ListCategoriesOptions,
  GedDocument,
  PaginatedDocuments,
  PaginatedSearchDocuments,
  SearchDocumentsOptions,
  PaginatedHistory,
  DocumentHistoryOptions,
  ValidationResponse,
  DashboardStatsResponse,
  DocumentUpdateRequest,
  ListDocumentsOptions,
  DocumentVersion,
  VerificationResult,
  VerificationStatusResponse,
  CorrectFieldRequest,
  CorrectionResponse,
  DocumentAnalysis,
  ApplySuggestionRequest,
  ApplySuggestionResponse,
  FieldDecisionRequest,
  RejectSuggestionRequest,
} from '../types';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

class ApiClient {
  private token: string | null = null;

  setToken(token: string | null) {
    this.token = token;
  }

  private async request<T>(
    endpoint: string,
    options: RequestInit = {}
  ): Promise<T> {
    const headers: HeadersInit = {
      'Content-Type': 'application/json',
      ...options.headers,
    };

    if (this.token) {
      (headers as Record<string, string>)['Authorization'] = `Bearer ${this.token}`;
    }

    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      ...options,
      headers,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const message = errorData.detail || `Erreur HTTP ${response.status}`;
      throw new ApiError(response.status, message);
    }

    if (response.status === 204) {
      return undefined as T;
    }

    return response.json();
  }

  // Auth
  async login(credentials: LoginRequest): Promise<LoginResponse> {
    const response = await this.request<LoginResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(credentials),
    });
    return response;
  }

  async getMe(): Promise<UserResponse> {
    return this.request<UserResponse>('/auth/me');
  }

  // Users
  async createUser(userData: UserCreateRequest): Promise<UserResponse> {
    return this.request<UserResponse>('/users', {
      method: 'POST',
      body: JSON.stringify(userData),
    });
  }

  async listUsers(page = 1, pageSize = 20): Promise<PaginatedUsers> {
    return this.request<PaginatedUsers>(`/users?page=${page}&page_size=${pageSize}`);
  }

  async getUser(userId: string): Promise<UserResponse> {
    return this.request<UserResponse>(`/users/${userId}`);
  }

  async updateUser(userId: string, userData: UserUpdateRequest): Promise<UserResponse> {
    return this.request<UserResponse>(`/users/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify(userData),
    });
  }

  async activateUser(userId: string): Promise<void> {
    return this.request<void>(`/users/${userId}/activate`, {
      method: 'PATCH',
    });
  }

  async deactivateUser(userId: string): Promise<void> {
    return this.request<void>(`/users/${userId}/deactivate`, {
      method: 'PATCH',
    });
  }

  async resetUserPassword(userId: string, newPassword: string): Promise<void> {
    return this.request<void>(`/users/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: newPassword }),
    });
  }

  // Comptes
  async getCompte(userId: string): Promise<CompteResponse> {
    return this.request<CompteResponse>(`/comptes/${userId}`);
  }

  async activateCompte(userId: string): Promise<void> {
    return this.request<void>(`/comptes/${userId}/activate`, {
      method: 'PATCH',
    });
  }

  async deactivateCompte(userId: string): Promise<void> {
    return this.request<void>(`/comptes/${userId}/deactivate`, {
      method: 'PATCH',
    });
  }

  async resetComptePassword(userId: string, newPasswordHash: string): Promise<void> {
    return this.request<void>(`/comptes/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password_hash: newPasswordHash }),
    });
  }

  // Permissions (Sprint 2)
  async getMyPermissions(): Promise<PermissionsResponse> {
    return this.request<PermissionsResponse>('/permissions/me');
  }

  // Categories (Sprint 2)
  async listCategories(
    page = 1,
    pageSize = 20,
    options: ListCategoriesOptions = {}
  ): Promise<PaginatedCategories> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (options.search) {
      params.set('search', options.search);
    }
    if (options.includeInactive) {
      params.set('include_inactive', 'true');
    }
    return this.request<PaginatedCategories>(`/categories?${params.toString()}`);
  }

  async getCategory(categoryId: string): Promise<Category> {
    return this.request<Category>(`/categories/${categoryId}`);
  }

  async createCategory(categoryData: CategoryCreateRequest): Promise<Category> {
    return this.request<Category>('/categories', {
      method: 'POST',
      body: JSON.stringify(categoryData),
    });
  }

  async updateCategory(
    categoryId: string,
    categoryData: CategoryUpdateRequest
  ): Promise<Category> {
    return this.request<Category>(`/categories/${categoryId}`, {
      method: 'PATCH',
      body: JSON.stringify(categoryData),
    });
  }

  async deleteCategory(categoryId: string): Promise<void> {
    return this.request<void>(`/categories/${categoryId}`, {
      method: 'DELETE',
    });
  }

  // Documents (Sprint 3)

  /**
   * Multipart sans Content-Type forcé : le navigateur génère lui-même
   * la boundary (sinon la validation côté serveur échoue).
   */
  private async requestMultipart<T>(
    endpoint: string,
    formData: FormData,
    method: 'POST' = 'POST'
  ): Promise<T> {
    const headers: Record<string, string> = {};
    if (this.token) {
      headers['Authorization'] = `Bearer ${this.token}`;
    }

    const response = await fetch(`${API_BASE_URL}${endpoint}`, {
      method,
      headers,
      body: formData,
    });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const message = errorData.detail || `Erreur HTTP ${response.status}`;
      throw new ApiError(response.status, message);
    }

    if (response.status === 204) {
      return undefined as T;
    }
    return response.json();
  }

  /** Télécharge un fichier en Blob puis déclenche le téléchargement. */
  private async downloadFile(
    endpoint: string,
    fallbackName: string
  ): Promise<void> {
    const headers: Record<string, string> = {};
    if (this.token) {
      headers['Authorization'] = `Bearer ${this.token}`;
    }

    const response = await fetch(`${API_BASE_URL}${endpoint}`, { headers });

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const message = errorData.detail || `Erreur HTTP ${response.status}`;
      throw new ApiError(response.status, message);
    }

    const blob = await response.blob();
    const filename =
      extractFilename(response.headers.get('Content-Disposition')) ||
      fallbackName;

    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  async listDocuments(
    page = 1,
    pageSize = 20,
    options: ListDocumentsOptions = {}
  ): Promise<PaginatedDocuments> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (options.search) params.set('search', options.search);
    if (options.category_id) params.set('category_id', options.category_id);
    if (options.owner_id) params.set('owner_id', options.owner_id);
    if (options.include_deleted) params.set('include_deleted', 'true');
    return this.request<PaginatedDocuments>(`/documents?${params.toString()}`);
  }

  /** Recherche avancée paginée (Member 2) : q + filtres + tri déterministe. */
  async searchDocuments(
    page = 1,
    pageSize = 20,
    options: SearchDocumentsOptions = {}
  ): Promise<PaginatedSearchDocuments> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (options.q) params.set('q', options.q);
    if (options.category_id) params.set('category_id', options.category_id);
    if (options.statut) params.set('statut', options.statut);
    if (options.statut_validation) {
      params.set('statut_validation', options.statut_validation);
    }
    if (options.statut_analyse) {
      params.set('statut_analyse', options.statut_analyse);
    }
    if (options.date_debut) params.set('date_debut', options.date_debut);
    if (options.date_fin) params.set('date_fin', options.date_fin);
    if (options.owner_id) params.set('owner_id', options.owner_id);
    if (options.sort) params.set('sort', options.sort);
    if (options.order) params.set('order', options.order);
    return this.request<PaginatedSearchDocuments>(
      `/documents/search?${params.toString()}`
    );
  }

  /** Historique de traçabilité paginé d'un document (lecture seule). */
  async getDocumentHistory(
    documentId: string,
    page = 1,
    pageSize = 20,
    options: DocumentHistoryOptions = {}
  ): Promise<PaginatedHistory> {
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
    });
    if (options.action) params.set('action', options.action);
    if (options.date_debut) params.set('date_debut', options.date_debut);
    if (options.date_fin) params.set('date_fin', options.date_fin);
    return this.request<PaginatedHistory>(
      `/documents/${documentId}/history?${params.toString()}`
    );
  }

  /** Validation définitive (permission documents:validate). */
  async validateDocument(documentId: string): Promise<ValidationResponse> {
    return this.request<ValidationResponse>(
      `/documents/${documentId}/validate`,
      { method: 'POST' }
    );
  }

  /** Rejet avec motif obligatoire (permission documents:validate). */
  async rejectDocument(
    documentId: string,
    motif: string
  ): Promise<ValidationResponse> {
    return this.request<ValidationResponse>(
      `/documents/${documentId}/reject`,
      { method: 'POST', body: JSON.stringify({ motif }) }
    );
  }

  /** Réouverture d'une validation (retour à « pending »). */
  async reopenDocument(documentId: string): Promise<ValidationResponse> {
    return this.request<ValidationResponse>(
      `/documents/${documentId}/reopen`,
      { method: 'POST' }
    );
  }

  /** Statistiques du tableau de bord, calculées en base (Member 2). */
  async getDashboardStats(): Promise<DashboardStatsResponse> {
    return this.request<DashboardStatsResponse>('/dashboard/stats');
  }

  async getDocument(documentId: string): Promise<GedDocument> {
    return this.request<GedDocument>(`/documents/${documentId}`);
  }

  async uploadDocument(formData: FormData): Promise<GedDocument> {
    return this.requestMultipart<GedDocument>('/documents/upload', formData);
  }

  async updateDocument(
    documentId: string,
    data: DocumentUpdateRequest
  ): Promise<GedDocument> {
    return this.request<GedDocument>(`/documents/${documentId}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  }

  async deleteDocument(documentId: string): Promise<void> {
    return this.request<void>(`/documents/${documentId}`, {
      method: 'DELETE',
    });
  }

  async listDocumentVersions(
    documentId: string
  ): Promise<DocumentVersion[]> {
    return this.request<DocumentVersion[]>(
      `/documents/${documentId}/versions`
    );
  }

  async uploadDocumentVersion(
    documentId: string,
    formData: FormData
  ): Promise<DocumentVersion> {
    return this.requestMultipart<DocumentVersion>(
      `/documents/${documentId}/versions`,
      formData
    );
  }

  async restoreDocumentVersion(
    documentId: string,
    version: number
  ): Promise<DocumentVersion> {
    return this.request<DocumentVersion>(
      `/documents/${documentId}/restore/${version}`,
      { method: 'POST' }
    );
  }

  async downloadDocument(
    documentId: string,
    fallbackName = 'document'
  ): Promise<void> {
    return this.downloadFile(
      `/documents/${documentId}/download`,
      fallbackName
    );
  }

  async verifyDocument(documentId: string): Promise<VerificationResult> {
    return this.request<VerificationResult>(`/documents/${documentId}/verify`, { method: 'POST' });
  }

  async correctDocumentField(documentId: string, data: CorrectFieldRequest): Promise<CorrectionResponse> {
    return this.request<CorrectionResponse>(`/documents/${documentId}/correct`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  }

  async getVerificationStatus(documentId: string): Promise<VerificationStatusResponse> {
    return this.request<VerificationStatusResponse>(`/documents/${documentId}/verification-status`);
  }

  async downloadDocumentVersion(
    documentId: string,
    version: number,
    fallbackName = 'document'
  ): Promise<void> {
    return this.downloadFile(
      `/documents/${documentId}/versions/${version}/download`,
      fallbackName
    );
  }

  /**
   * Récupère les octets d'aperçu d'une version (PDF/PNG/JPEG validés
   * côté serveur). Le jeton reste dans l'en-tête Authorization : jamais
   * en query string. Retourne le Blob et le type canonique renvoyé.
   */
  async previewDocumentVersion(
    documentId: string,
    version: number,
    signal?: AbortSignal
  ): Promise<{ blob: Blob; contentType: string }> {
    const headers: Record<string, string> = {};
    if (this.token) {
      headers['Authorization'] = `Bearer ${this.token}`;
    }
    const response = await fetch(
      `${API_BASE_URL}/documents/${documentId}/versions/${version}/preview`,
      { headers, signal }
    );
    if (!response.ok) {
      const errorData = await response.json().catch(() => ({}));
      const message = errorData.detail || `Erreur HTTP ${response.status}`;
      throw new ApiError(response.status, message);
    }
    const blob = await response.blob();
    const contentType = (
      response.headers.get('Content-Type') || blob.type || ''
    )
      .split(';', 1)[0]
      .trim()
      .toLowerCase();
    return { blob, contentType };
  }

  // Analyse (Sprint 4)

  /** Lance ou relance l'analyse (OCR + NLP) de la version courante. */
  async runDocumentAnalysis(
    documentId: string,
    version?: number,
    idempotencyKey?: string
  ): Promise<DocumentAnalysis> {
    return this.request<DocumentAnalysis>(
      `/documents/${documentId}/analysis`,
      {
        method: 'POST',
        headers: idempotencyKey
          ? { 'Idempotency-Key': idempotencyKey }
          : undefined,
        body: JSON.stringify(
          version !== undefined ? { version } : {}
        ),
      }
    );
  }

  /** Analyse de la version courante ; 404 si le document n'a pas d'analyse. */
  async getDocumentAnalysis(
    documentId: string
  ): Promise<DocumentAnalysis> {
    return this.request<DocumentAnalysis>(
      `/documents/${documentId}/analysis`
    );
  }

  /** Analyse d'une version précise ; 404 si absente. */
  async getDocumentVersionAnalysis(
    documentId: string,
    version: number
  ): Promise<DocumentAnalysis> {
    return this.request<DocumentAnalysis>(
      `/documents/${documentId}/versions/${version}/analysis`
    );
  }

  /** Applique la suggestion d'analyse (catégorie et/ou métadonnées). */
  async applyDocumentAnalysisSuggestion(
    documentId: string,
    options: ApplySuggestionRequest = {}
  ): Promise<ApplySuggestionResponse> {
    return this.request<ApplySuggestionResponse>(
      `/documents/${documentId}/analysis/apply-suggestion`,
      {
        method: 'POST',
        body: JSON.stringify(options),
      }
    );
  }

  /** Rejette explicitement la suggestion d'analyse courante (aucune écriture document). */
  async rejectDocumentAnalysisSuggestion(
    documentId: string,
    options: RejectSuggestionRequest = {}
  ): Promise<DocumentAnalysis> {
    return this.request<DocumentAnalysis>(
      `/documents/${documentId}/analysis/reject-suggestion`,
      { method: 'POST', body: JSON.stringify(options) }
    );
  }

  /** Accepte un seul champ suggéré (CAS run + révision métadonnées côté backend). */
  async acceptSuggestionField(
    documentId: string,
    field: string,
    options: FieldDecisionRequest = {}
  ): Promise<ApplySuggestionResponse> {
    return this.request<ApplySuggestionResponse>(
      `/documents/${documentId}/analysis/fields/${encodeURIComponent(field)}/accept`,
      { method: 'POST', body: JSON.stringify(options) }
    );
  }

  /** Rejette un seul champ suggéré (aucune écriture document). */
  async rejectSuggestionField(
    documentId: string,
    field: string,
    options: FieldDecisionRequest = {}
  ): Promise<DocumentAnalysis> {
    return this.request<DocumentAnalysis>(
      `/documents/${documentId}/analysis/fields/${encodeURIComponent(field)}/reject`,
      { method: 'POST', body: JSON.stringify(options) }
    );
  }
}

/** Extrait le nom de fichier d'un en-tête Content-Disposition. */
function extractFilename(header: string | null): string | null {
  if (!header) return null;
  const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utf8) {
    try {
      return decodeURIComponent(utf8[1]);
    } catch {
      return utf8[1];
    }
  }
  const plain = /filename="?([^";]+)"?/i.exec(header);
  return plain ? plain[1] : null;
}

export class ApiError extends Error {
  constructor(
    public status: number,
    public message: string
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

export const apiClient = new ApiClient();