import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { DocumentsPage } from './DocumentsPage';
import { AuthContext } from '../context/AuthContext';
import { ToastProvider } from '../components/Toast';
import { apiClient, ApiError } from '../api/client';

// Mock the API client
vi.mock('../api/client', () => ({
  apiClient: {
    listDocuments: vi.fn(),
    getDocument: vi.fn(),
    uploadDocument: vi.fn(),
    updateDocument: vi.fn(),
    deleteDocument: vi.fn(),
    listDocumentVersions: vi.fn(),
    uploadDocumentVersion: vi.fn(),
    restoreDocumentVersion: vi.fn(),
    downloadDocument: vi.fn(),
    downloadDocumentVersion: vi.fn(),
    listCategories: vi.fn(),
    verifyDocument: vi.fn().mockResolvedValue({ document_id: 'doc-1', verifie: true, statut: 'actif', statut_verification: 'complet', category_id: null, category_nom: null, champs_obligatoires: [], champs_ok: [], champs_manquants: [], champs_invalides: [], erreurs: [], completeness_percent: 100, metadata: {} }),
    correctDocumentField: vi.fn(),
    getVerificationStatus: vi.fn().mockResolvedValue({ document_id: 'doc-1', verifie: false, statut: 'actif', statut_verification: 'non_verifie', category_id: null, category_nom: null, champs_obligatoires: [], champs_ok: [], champs_manquants: [], champs_invalides: [], erreurs: [], completeness_percent: 100, metadata: {} }),
    getMyPermissions: vi.fn(),
    login: vi.fn(),
    getMe: vi.fn(),
    setToken: vi.fn(),
  },
  ApiError: class extends Error {
    constructor(public status: number, public message: string) {
      super(message);
      this.name = 'ApiError';
    }
  },
}));

const userEventInstance = userEvent.setup();

const mockAdmin = {
  id: 'admin-123',
  nom: 'Admin',
  prenom: 'Test',
  email: 'admin@example.com',
  role: 'ADMIN' as const,
  date_creation: '2024-01-01T00:00:00Z',
};

const ALL_PERMISSIONS = [
  'users:read',
  'users:write',
  'comptes:read',
  'comptes:write',
  'categories:read',
  'categories:write',
  'documents:read',
  'documents:write',
  'documents:delete',
];

const createAuthContext = (
  permissions: string[] = ALL_PERMISSIONS,
  hasPermission: (permission: string) => boolean = () => true
) => ({
  isAuthenticated: true,
  isLoading: false,
  user: mockAdmin,
  permissions,
  hasPermission,
  login: vi.fn(),
  logout: vi.fn(),
});

function makeVersion(overrides: Record<string, unknown> = {}) {
  return {
    id: 'ver-1',
    document_id: 'doc-1',
    version: 1,
    file_id: 'fs-1',
    filename: 'facture.pdf',
    content_type: 'application/pdf',
    size: 2048,
    sha256: 'a'.repeat(64),
    commentaire: null,
    uploaded_by: 'ged-001',
    date_creation: '2024-01-01T00:00:00Z',
    ...overrides,
  };
}

function makeDocument(overrides: Record<string, unknown> = {}) {
  return {
    id: 'doc-1',
    titre: 'Facture fournisseur',
    description: null,
    category_id: null,
    owner_id: 'ged-001',
    metadata: {},
    statut: 'actif',
    current_version: 1,
    date_creation: '2024-01-01T00:00:00Z',
    date_modification: '2024-01-02T00:00:00Z',
    created_by: 'ged-001',
    updated_by: null,
    deleted_at: null,
    deleted_by: null,
    current_file: makeVersion(),
    ...overrides,
  };
}

function makePaginated(items: unknown[]) {
  return {
    items,
    total: items.length,
    page: 1,
    page_size: 20,
  };
}

function makeCategory(overrides: Record<string, unknown> = {}) {
  return {
    id: 'cat-1',
    nom: 'Facture',
    description: null,
    couleur: null,
    icone: null,
    champs: [
      {
        nom: 'numero',
        libelle: 'Numéro',
        type: 'texte',
        requis: true,
        options: [],
      },
      {
        nom: 'montant',
        libelle: 'Montant',
        type: 'nombre',
        requis: false,
        options: [],
      },
    ],
    actif: true,
    date_creation: '2024-01-01T00:00:00Z',
    date_modification: '2024-01-01T00:00:00Z',
    created_by: 'admin-123',
    updated_by: null,
    ...overrides,
  };
}

function renderPage(
  auth: ReturnType<typeof createAuthContext> = createAuthContext()
) {
  return render(
    <AuthContext.Provider value={auth}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/admin/documents']}>
          <Routes>
            <Route path="/admin/documents" element={<DocumentsPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </AuthContext.Provider>
  );
}

function mockList(
  documents: unknown[],
  categories: unknown[] = []
) {
  (apiClient.listDocuments as ReturnType<typeof vi.fn>).mockResolvedValue(
    makePaginated(documents)
  );
  (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue(
    makePaginated(categories)
  );
}

describe('DocumentsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('should show loading state while loading documents', () => {
    (apiClient.listDocuments as ReturnType<typeof vi.fn>).mockImplementation(
      () => new Promise(() => {})
    );
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue(
      makePaginated([])
    );

    renderPage();

    expect(screen.getByText('Chargement...')).toBeInTheDocument();
  });

  test('should load and display documents', async () => {
    mockList([makeDocument()]);

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });
    expect(screen.queryByText('Chargement...')).not.toBeInTheDocument();
    expect(apiClient.listDocuments).toHaveBeenCalledWith(
      1,
      20,
      expect.objectContaining({})
    );
    expect(screen.getByText('v1')).toBeInTheDocument();
    expect(screen.getByText('2.0 Ko')).toBeInTheDocument();
  });

  test('should show empty state when no documents', async () => {
    mockList([]);

    renderPage();

    await waitFor(() => {
      expect(screen.getByText(/Aucun document trouvé/)).toBeInTheDocument();
    });
  });

  test('should display API error banner on load failure', async () => {
    (apiClient.listDocuments as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError(500, 'Erreur interne.')
    );
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue(
      makePaginated([])
    );

    renderPage();

    await waitFor(() => {
      // Le message apparaît dans le bandeau d'erreur + le toast.
      expect(
        screen.getAllByText('Erreur interne.').length
      ).toBeGreaterThanOrEqual(1);
    });
  });

  test('should upload a document with category and dynamic metadata', async () => {
    mockList([], [makeCategory()]);
    (apiClient.uploadDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );

    renderPage();

    await userEventInstance.click(
      screen.getByRole('button', { name: /uploader un document/i })
    );

    const dialog = screen.getByRole('dialog', {
      name: /uploader un document/i,
    });

    const file = new File(['%PDF-1.4 test'], 'facture.pdf', {
      type: 'application/pdf',
    });
    const fileInput = within(dialog).getByLabelText(/fichier/i);
    await userEventInstance.upload(fileInput, file);

    const categorySelect = within(dialog).getByLabelText(/^catégorie$/i);
    await userEventInstance.selectOptions(categorySelect, 'cat-1');

    // Le champ dynamique « Numéro » (requis) apparaît
    const numeroInput = within(dialog).getByLabelText(/numéro/i);
    await userEventInstance.type(numeroInput, 'F-42');

    const montantInput = within(dialog).getByLabelText(/montant/i);
    await userEventInstance.type(montantInput, '12.5');

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^uploader$/i })
    );

    await waitFor(() => {
      expect(apiClient.uploadDocument).toHaveBeenCalledTimes(1);
    });

    const formData = (apiClient.uploadDocument as ReturnType<typeof vi.fn>)
      .mock.calls[0][0] as FormData;
    expect(formData.get('file')).toBe(file);
    expect(formData.get('category_id')).toBe('cat-1');
    expect(JSON.parse(formData.get('metadata') as string)).toEqual({
      numero: 'F-42',
      montant: 12.5,
    });
  });

  test('should refuse upload when a required metadata field is missing', async () => {
    mockList([], [makeCategory()]);
    (apiClient.uploadDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );

    renderPage();

    await userEventInstance.click(
      screen.getByRole('button', { name: /uploader un document/i })
    );

    const dialog = screen.getByRole('dialog', {
      name: /uploader un document/i,
    });

    const file = new File(['x'], 'note.txt', { type: 'text/plain' });
    await userEventInstance.upload(
      within(dialog).getByLabelText(/fichier/i),
      file
    );
    await userEventInstance.selectOptions(
      within(dialog).getByLabelText(/^catégorie$/i),
      'cat-1'
    );

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^uploader$/i })
    );

    // Erreur visible dans la modale, aucun appel API
    await waitFor(() => {
      expect(
        within(dialog).getByText(/est requis/i)
      ).toBeInTheDocument();
    });
    expect(apiClient.uploadDocument).not.toHaveBeenCalled();
  });

  test('should show API error in upload modal on failure', async () => {
    mockList([]);
    (apiClient.uploadDocument as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError(415, 'Type de fichier non autorisé.')
    );

    renderPage();

    await userEventInstance.click(
      screen.getByRole('button', { name: /uploader un document/i })
    );

    const dialog = screen.getByRole('dialog', {
      name: /uploader un document/i,
    });
    // Fichier accepté par l'input mais rejeté par le serveur (415)
    const file = new File(['MZ'], 'incoherent.pdf', {
      type: 'text/plain',
    });
    await userEventInstance.upload(
      within(dialog).getByLabelText(/fichier/i),
      file
    );
    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^uploader$/i })
    );

    await waitFor(() => {
      expect(
        within(dialog).getByText(/non autorisé/i)
      ).toBeInTheDocument();
    });
    // La modale reste ouverte
    expect(
      screen.getByRole('dialog', { name: /uploader un document/i })
    ).toBeInTheDocument();
  });

  test('should download the current version from the detail modal', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.downloadDocument as ReturnType<typeof vi.fn>
    ).mockResolvedValue(undefined);

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.click(screen.getByTitle('Ouvrir'));

    const dialog = screen.getByRole('dialog', { name: /facture fournisseur/i });
    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^télécharger$/i })
    );

    await waitFor(() => {
      expect(apiClient.downloadDocument).toHaveBeenCalledWith(
        'doc-1',
        'facture.pdf'
      );
    });
    expect(screen.getByText('Téléchargement démarré')).toBeInTheDocument();
  });

  test('should upload a new version with commentaire', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument({ current_version: 2 })
    );
    (
      apiClient.uploadDocumentVersion as ReturnType<typeof vi.fn>
    ).mockResolvedValue(makeVersion({ version: 2 }));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.click(screen.getByTitle('Ouvrir'));
    await userEventInstance.click(
      screen.getByRole('button', { name: /nouvelle version/i })
    );

    const dialog = screen.getByRole('dialog', {
      name: /nouvelle version de/i,
    });
    const file = new File(['v2'], 'facture-v2.pdf', {
      type: 'application/pdf',
    });
    await userEventInstance.upload(
      within(dialog).getByLabelText(/fichier/i),
      file
    );
    await userEventInstance.type(
      within(dialog).getByLabelText(/commentaire/i),
      'v2 corrigée'
    );

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /enregistrer la version/i })
    );

    await waitFor(() => {
      expect(apiClient.uploadDocumentVersion).toHaveBeenCalledTimes(1);
    });
    const formData = (
      apiClient.uploadDocumentVersion as ReturnType<typeof vi.fn>
    ).mock.calls[0][1] as FormData;
    expect(formData.get('file')).toBe(file);
    expect(formData.get('commentaire')).toBe('v2 corrigée');
    expect(screen.getByText('Nouvelle version enregistrée')).toBeInTheDocument();
  });

  test('should show version history and restore an old version', async () => {
    mockList([makeDocument({ current_version: 2 })]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument({ current_version: 3 })
    );
    (
      apiClient.listDocumentVersions as ReturnType<typeof vi.fn>
    ).mockResolvedValue([
      makeVersion({ version: 2, commentaire: 'deuxième version' }),
      makeVersion({ version: 1, commentaire: null }),
    ]);
    (
      apiClient.restoreDocumentVersion as ReturnType<typeof vi.fn>
    ).mockResolvedValue(makeVersion({ version: 3 }));

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.click(screen.getByTitle('Ouvrir'));
    await userEventInstance.click(
      screen.getByRole('button', { name: /^historique$/i })
    );

    const historyTable = await screen.findByRole('grid', {
      name: /historique des versions/i,
    });
    expect(within(historyTable).getByText('v2')).toBeInTheDocument();
    expect(within(historyTable).getByText('v1')).toBeInTheDocument();
    expect(apiClient.listDocumentVersions).toHaveBeenCalledWith('doc-1');

    // Restaurer la version 1 (dernière ligne)
    const restoreButtons = screen.getAllByRole('button', {
      name: /^restaurer$/i,
    });
    await userEventInstance.click(restoreButtons[restoreButtons.length - 1]);

    await waitFor(() => {
      expect(apiClient.restoreDocumentVersion).toHaveBeenCalledWith(
        'doc-1',
        1
      );
    });
    expect(screen.getByText('Version 1 restaurée')).toBeInTheDocument();
  });

  test('should delete a document with confirmation', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (apiClient.deleteDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      undefined
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.click(screen.getByTitle('Ouvrir'));
    await userEventInstance.click(
      screen.getByRole('button', { name: /^supprimer$/i })
    );

    const confirmDialog = screen.getByRole('dialog', {
      name: /supprimer le document/i,
    });
    expect(within(confirmDialog).getByText(/facture fournisseur/i)).toBeInTheDocument();

    await userEventInstance.click(
      within(confirmDialog).getByRole('button', { name: /^supprimer$/i })
    );

    await waitFor(() => {
      expect(apiClient.deleteDocument).toHaveBeenCalledWith('doc-1');
    });
    expect(screen.getByText('Document supprimé')).toBeInTheDocument();
  });

  test('should hide write and delete buttons without permission', async () => {
    const auth = createAuthContext(
      ['documents:read'],
      permission => permission === 'documents:read'
    );
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );

    renderPage(auth);

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    // Pas d'upload sans documents:write
    expect(
      screen.queryByRole('button', { name: /uploader un document/i })
    ).not.toBeInTheDocument();

    await userEventInstance.click(screen.getByTitle('Ouvrir'));
    const dialog = screen.getByRole('dialog', { name: /facture fournisseur/i });

    // Lecture autorisée
    expect(
      within(dialog).getByRole('button', { name: /^télécharger$/i })
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: /^historique$/i })
    ).toBeInTheDocument();

    // Écriture / suppression cachées
    expect(
      within(dialog).queryByRole('button', { name: /^modifier$/i })
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /nouvelle version/i })
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /^supprimer$/i })
    ).not.toBeInTheDocument();
  });
});
