import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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
    searchDocuments: vi.fn(),
    getDocumentHistory: vi.fn(),
    validateDocument: vi.fn(),
    rejectDocument: vi.fn(),
    reopenDocument: vi.fn(),
    getDashboardStats: vi.fn(),
    getDocument: vi.fn(),
    uploadDocument: vi.fn(),
    updateDocument: vi.fn(),
    deleteDocument: vi.fn(),
    listDocumentVersions: vi.fn(),
    uploadDocumentVersion: vi.fn(),
    restoreDocumentVersion: vi.fn(),
    downloadDocument: vi.fn(),
    downloadDocumentVersion: vi.fn(),
    previewDocumentVersion: vi.fn().mockResolvedValue({ blob: new Blob(), contentType: 'text/plain' }),
    listCategories: vi.fn(),
    verifyDocument: vi.fn().mockResolvedValue({ document_id: 'doc-1', verifie: true, statut: 'actif', statut_verification: 'complet', category_id: null, category_nom: null, champs_obligatoires: [], champs_ok: [], champs_manquants: [], champs_invalides: [], erreurs: [], completeness_percent: 100, metadata: {} }),
    correctDocumentField: vi.fn(),
    getVerificationStatus: vi.fn().mockResolvedValue({ document_id: 'doc-1', verifie: false, statut: 'actif', statut_verification: 'non_verifie', category_id: null, category_nom: null, champs_obligatoires: [], champs_ok: [], champs_manquants: [], champs_invalides: [], erreurs: [], completeness_percent: 100, metadata: {} }),
    getMyPermissions: vi.fn(),
    login: vi.fn(),
    getMe: vi.fn(),
    setToken: vi.fn(),
    runDocumentAnalysis: vi.fn(),
    getDocumentAnalysis: vi.fn(),
    getDocumentVersionAnalysis: vi.fn(),
    applyDocumentAnalysisSuggestion: vi.fn(),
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
  'documents:validate',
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
    validation_status: 'pending',
    validated_by: null,
    validated_at: null,
    rejection_reason: null,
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

function makeAnalysis(overrides: Record<string, unknown> = {}) {
  return {
    id: 'ana-1',
    document_id: 'doc-1',
    version: 1,
    file_id: 'fs-1',
    filename: 'facture.pdf',
    content_type: 'application/pdf',
    statut: 'completed',
    extraction_method: 'pdf_text',
    ocr_used: false,
    ocr_language: null,
    texte_extrait:
      ('Facture N° FAC-2024-007 du 15/03/2024. Fournisseur : Atlas ' +
        'Services. Montant total TTC : 12 500,00 MAD. TVA 20 %. ').repeat(
        10
      ),
    texte_tronque: false,
    text_length: 690,
    langue_detectee: 'fr',
    predicted_category_id: 'cat-1',
    predicted_category_name: 'Facture',
    classification_confidence: 0.8261,
    classification_candidates: [
      {
        category_id: 'cat-1',
        category_name: 'Facture',
        score: 19,
        confidence: 0.8261,
        matched_terms: ['facture', 'montant'],
      },
    ],
    resume:
      'Facture N° FAC-2024-007 du 15/03/2024. Montant total TTC : ' +
      '12 500,00 MAD.',
    mots_cles: ['facture', 'fournisseur', 'montant'],
    entites: {
      dates: ['2024-03-15'],
      montants: ['12 500,00 MAD'],
      emails: ['facture@atlas.ma'],
      telephones: ['+212 612 345 678'],
      numeros: ['FAC-2024-007'],
      pourcentages: ['20%'],
    },
    suggested_metadata: { numero: 'FAC-2024-007', montant: 12500 },
    error_code: null,
    error_message: null,
    analyzed_by: 'ged-001',
    date_creation: '2024-01-02T00:00:00Z',
    date_modification: '2024-01-02T00:00:00Z',
    date_analyse: '2024-01-02T00:00:00Z',
    ...overrides,
  };
}

const EMPTY_ENTITES = {
  dates: [],
  montants: [],
  emails: [],
  telephones: [],
  numeros: [],
  pourcentages: [],
};

/** Attend l'affichage de la liste puis ouvre la modale détail. */
async function openDocumentDetail() {
  await waitFor(() => {
    expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
  });
  await userEventInstance.click(screen.getByTitle('Ouvrir'));
  return screen.getByRole('dialog', { name: /facture fournisseur/i });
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
  (apiClient.searchDocuments as ReturnType<typeof vi.fn>).mockResolvedValue(
    makePaginated(documents)
  );
  vi.mocked(apiClient.getDocument).mockImplementation(async id =>
    documents.find(doc => (doc as { id: string }).id === id) as Awaited<ReturnType<typeof apiClient.getDocument>>,
  );
  (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue(
    makePaginated(categories)
  );
  (apiClient.getDocumentHistory as ReturnType<typeof vi.fn>).mockResolvedValue(
    { items: [], total: 0, page: 1, page_size: 20 }
  );
}

describe('DocumentsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('should show loading state while loading documents', () => {
    (apiClient.searchDocuments as ReturnType<typeof vi.fn>).mockImplementation(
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
    expect(apiClient.searchDocuments).toHaveBeenCalledWith(
      1,
      20,
      expect.objectContaining({ sort: 'date_creation', order: 'desc' })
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
    (apiClient.searchDocuments as ReturnType<typeof vi.fn>).mockRejectedValue(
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
      apiClient.downloadDocumentVersion as ReturnType<typeof vi.fn>
    ).mockResolvedValue(undefined);

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.click(screen.getByTitle('Ouvrir'));

    const dialog = screen.getByRole('dialog', { name: /facture fournisseur/i });
    await userEventInstance.click(
      within(dialog).getByRole('button', { name: 'Télécharger la version v1' })
    );

    await waitFor(() => {
      expect(apiClient.downloadDocumentVersion).toHaveBeenCalledWith(
        'doc-1',
        1,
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

  test('opens the selected historical preview and downloads that version on fallback', async () => {
    mockList([makeDocument({ current_version: 2 })]);
    vi.mocked(apiClient.listDocumentVersions).mockResolvedValue([
      makeVersion({ id: 'ver-2', version: 2 }),
      makeVersion({ filename: 'original.pdf' }),
    ]);
    vi.mocked(apiClient.previewDocumentVersion).mockImplementation(
      async (_, version) => {
        if (version === 1) throw new ApiError(415, 'Format non pris en charge');
        return { blob: new Blob(), contentType: 'text/plain' };
      },
    );

    renderPage();
    await userEventInstance.click(await screen.findByTitle('Ouvrir'));
    await userEventInstance.click(screen.getByRole('button', { name: /^historique$/i }));

    const row = await screen.findByRole('row', { name: /original\.pdf/i });
    await userEventInstance.click(within(row).getByRole('button', { name: 'Aperçu' }));

    const preview = await screen.findByRole('region', { name: 'Aperçu du document' });
    expect(within(preview).getByRole('heading')).toHaveTextContent('v1 · original.pdf');
    expect(apiClient.previewDocumentVersion).toHaveBeenCalledWith(
      'doc-1', 1, expect.any(AbortSignal)
    );
    await userEventInstance.click(
      await within(preview).findByRole('button', { name: 'Télécharger le fichier' })
    );
    expect(apiClient.downloadDocumentVersion).toHaveBeenCalledWith('doc-1', 1, 'original.pdf');
    vi.mocked(apiClient.previewDocumentVersion).mockResolvedValue({ blob: new Blob(), contentType: 'text/plain' });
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
      within(dialog).getByRole('button', { name: 'Télécharger la version v1' })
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

  // -----------------------------------------------------------------------
  // Analyse (Sprint 4)
  // -----------------------------------------------------------------------

  test('opens the existing analysis from Centre IA and moves focus to human review', async () => {
    mockList([makeDocument()]);
    vi.mocked(apiClient.getDocumentAnalysis).mockResolvedValue(makeAnalysis());
    renderPage();

    await userEventInstance.click(screen.getByRole('link', { name: 'Centre IA' }));
    expect(screen.getByRole('heading', { name: 'Centre IA', level: 1 })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Centre IA' })).toHaveAttribute('aria-current', 'page');
    expect(screen.getByRole('link', { name: 'Documents' })).not.toHaveAttribute('aria-current');
    expect(await screen.findByRole('cell', { name: 'PDF' })).toBeInTheDocument();
    const trigger = screen.getByRole('button', { name: 'Voir l’analyse IA de Facture fournisseur' });
    await userEventInstance.click(trigger);

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('heading', { name: 'Analyse IA' })).toHaveFocus();
    expect(apiClient.getDocumentAnalysis).toHaveBeenCalledWith('doc-1');
    expect(apiClient.runDocumentAnalysis).not.toHaveBeenCalled();
    await userEventInstance.click(within(dialog).getByRole('button', { name: 'Revoir les suggestions' }));
    expect(within(dialog).getByRole('heading', { name: 'Revue humaine' })).toHaveFocus();
    await userEventInstance.keyboard('{Escape}');
    expect(trigger).toHaveFocus();
  });

  test('should show the non-analyzed state with an Analyser button', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockRejectedValue(new ApiError(404, 'Analyse introuvable.'));

    renderPage();

    // Le panneau d'analyse n'existe pas tant que le détail n'est pas ouvert.
    expect(
      screen.queryByRole('region', { name: /analyse du document/i })
    ).not.toBeInTheDocument();

    const dialog = await openDocumentDetail();

    await waitFor(() => {
      expect(
        within(dialog).getByText(/pas encore été analysé/i)
      ).toBeInTheDocument();
    });
    expect(
      within(dialog).getByRole('button', { name: /^analyser$/i })
    ).toBeInTheDocument();
    // Un 404 d'analyse est une simple absence : aucun toast d'erreur.
    expect(screen.queryByText('Analyse introuvable.')).not.toBeInTheDocument();
  });

  test('should run an analysis and display category, confidence and result', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockRejectedValue(new ApiError(404, 'Analyse introuvable.'));
    (
      apiClient.runDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockResolvedValue(makeAnalysis());

    renderPage();
    const dialog = await openDocumentDetail();
    await waitFor(() => {
      expect(
        within(dialog).getByRole('button', { name: /^analyser$/i })
      ).toBeInTheDocument();
    });

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^analyser$/i })
    );

    await waitFor(() => {
      expect(apiClient.runDocumentAnalysis).toHaveBeenCalledWith('doc-1', undefined, expect.any(String));
    });
    await waitFor(() => {
      expect(within(dialog).getByText('Terminée')).toBeInTheDocument();
    });
    expect(screen.getByText('Analyse terminée')).toBeInTheDocument();
    expect(
      within(dialog).getByText('Catégorie suggérée :')
    ).toBeInTheDocument();
    expect(within(dialog).getAllByText(/83\s*%/).length).toBeGreaterThanOrEqual(
      1
    );
    expect(
      within(dialog).getByText(/termes : facture, montant/)
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: /relancer l'analyse/i })
    ).toBeInTheDocument();
  });

  test('should display summary, keywords, entities and suggested metadata', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockResolvedValue(makeAnalysis());

    renderPage();
    const dialog = await openDocumentDetail();

    await waitFor(() => {
      expect(within(dialog).getByText('Résumé')).toBeInTheDocument();
    });
    expect(
      within(dialog).getAllByText(
        'Facture N° FAC-2024-007 du 15/03/2024. Montant total TTC : 12 500,00 MAD.'
      ).length
    ).toBeGreaterThanOrEqual(1);
    expect(within(dialog).getByText('facture')).toBeInTheDocument();
    expect(within(dialog).getByText('Entités détectées')).toBeInTheDocument();
    expect(within(dialog).getByText('2024-03-15')).toBeInTheDocument();
    expect(within(dialog).getByText('12 500,00 MAD')).toBeInTheDocument();
    expect(
      within(dialog).getAllByText('FAC-2024-007').length
    ).toBeGreaterThanOrEqual(1);
    expect(
      within(dialog).getByText('Métadonnées suggérées')
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Suggérée : 12500/)).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: /voir plus/i })
    ).toBeInTheDocument();
  });

  test('should show an honest OCR unavailable message', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockRejectedValue(new ApiError(404, 'Analyse introuvable.'));
    (
      apiClient.runDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockResolvedValue(
      makeAnalysis({
        statut: 'failed',
        extraction_method: 'ocr_unavailable',
        error_code: 'ocr_unavailable',
        error_message:
          "OCR indisponible : le moteur Tesseract n'est pas installé sur le serveur.",
        predicted_category_id: null,
        predicted_category_name: null,
        classification_confidence: 0,
        classification_candidates: [],
        resume: null,
        mots_cles: [],
        suggested_metadata: {},
        texte_extrait: null,
        entites: EMPTY_ENTITES,
      })
    );

    renderPage();
    const dialog = await openDocumentDetail();
    await waitFor(() => {
      expect(
        within(dialog).getByRole('button', { name: /^analyser$/i })
      ).toBeInTheDocument();
    });

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^analyser$/i })
    );

    await waitFor(() => {
      expect(within(dialog).getByText('Échec')).toBeInTheDocument();
    });
    expect(within(dialog).getByRole('alert')).toHaveTextContent(
      /OCR indisponible/
    );
    expect(
      screen.getAllByText(/OCR indisponible/).length
    ).toBeGreaterThanOrEqual(1);
    // Pas de suggestion applicable : le bouton d'application est absent.
    expect(
      within(dialog).queryByRole('button', {
        name: /appliquer la suggestion/i,
      })
    ).not.toBeInTheDocument();
  });

  test('should surface analysis API errors via toast and panel', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockRejectedValue(new ApiError(404, 'Analyse introuvable.'));
    (
      apiClient.runDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockRejectedValue(
      new ApiError(409, 'Une analyse est déjà en cours pour cette version.')
    );

    renderPage();
    const dialog = await openDocumentDetail();
    await waitFor(() => {
      expect(
        within(dialog).getByRole('button', { name: /^analyser$/i })
      ).toBeInTheDocument();
    });

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^analyser$/i })
    );

    await waitFor(() => {
      expect(
        screen.getAllByText(
          'Une analyse est déjà en cours pour cette version.'
        ).length
      ).toBeGreaterThanOrEqual(1);
    });
    expect(
      within(dialog).getByRole('alert')
    ).toHaveTextContent(
      'Une analyse est déjà en cours pour cette version.'
    );
    expect(apiClient.runDocumentAnalysis).toHaveBeenCalledWith('doc-1', undefined, expect.any(String));
  });

  test('should apply the suggestion and reload the document', async () => {
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockResolvedValue(makeAnalysis());
    (
      apiClient.applyDocumentAnalysisSuggestion as ReturnType<typeof vi.fn>
    ).mockResolvedValue({
      document: makeDocument({ category_id: 'cat-1' }),
      analysis: makeAnalysis(),
    });

    renderPage();
    const dialog = await openDocumentDetail();
    await waitFor(() => {
      expect(
        within(dialog).getByRole('button', {
          name: /appliquer la suggestion/i,
        })
      ).toBeInTheDocument();
    });

    await userEventInstance.click(
      within(dialog).getByRole('button', {
        name: /appliquer la suggestion/i,
      })
    );

    await waitFor(() => {
      expect(
        apiClient.applyDocumentAnalysisSuggestion
      ).toHaveBeenCalledWith('doc-1');
    });
    expect(screen.getByText('Suggestion appliquée')).toBeInTheDocument();
    // Le détail est chargé à l’ouverture, puis à nouveau après l’application.
    await waitFor(() => {
      expect(apiClient.getDocument).toHaveBeenCalledTimes(2);
    });
  });

  test('should hide analysis action buttons without write permission', async () => {
    const auth = createAuthContext(
      ['documents:read'],
      permission => permission === 'documents:read'
    );
    mockList([makeDocument()]);
    (apiClient.getDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeDocument()
    );
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockResolvedValue(makeAnalysis());

    renderPage(auth);
    const dialog = await openDocumentDetail();

    await waitFor(() => {
      expect(within(dialog).getByText('Résumé')).toBeInTheDocument();
    });
    // Résultats visibles en lecture...
    expect(
      within(dialog).getByText('Catégorie suggérée :')
    ).toBeInTheDocument();
    // ... mais aucune action d'écriture.
    expect(
      within(dialog).queryByRole('button', { name: /relancer l'analyse/i })
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', {
        name: /appliquer la suggestion/i,
      })
    ).not.toBeInTheDocument();

    // Sans analyse : pas de bouton « Analyser » non plus.
    (
      apiClient.getDocumentAnalysis as ReturnType<typeof vi.fn>
    ).mockRejectedValue(new ApiError(404, 'Analyse introuvable.'));
    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^fermer$/i })
    );
    await userEventInstance.click(screen.getByTitle('Ouvrir'));
    await waitFor(() => {
      expect(
        screen.getByRole('dialog', { name: /facture fournisseur/i })
      ).toBeInTheDocument();
    });
    expect(
      within(
        screen.getByRole('dialog', { name: /facture fournisseur/i })
      ).queryByRole('button', { name: /^analyser$/i })
    ).not.toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// Member 2 : recherche avancée, validation définitive, traçabilité
// ---------------------------------------------------------------------------

function makeHistoryEvent(overrides: Record<string, unknown> = {}) {
  return {
    event_id: 'evt-1',
    document_id: 'doc-1',
    document_version: 1,
    actor_id: 'ged-001',
    action: 'validated',
    field_name: null,
    previous_value: 'pending',
    new_value: 'validated',
    changes: {
      validation_status: { previous: 'pending', new: 'validated' },
    },
    outcome: 'success',
    provider: 'manual',
    model_id: null,
    analysis_outcome: null,
    confidence: null,
    suggestion_id: null,
    human_decision: null,
    extras: { resultat: 'validated' },
    date_creation: '2024-03-06T09:00:00Z',
    ...overrides,
  };
}

function makeHistoryPage(
  items: unknown[],
  page = 1,
  total = items.length
) {
  return { items, total, page, page_size: 20 };
}

function makeValidationResponse(overrides: Record<string, unknown> = {}) {
  return {
    document_id: 'doc-1',
    validation_status: 'validated',
    validated_by: 'ged-001',
    validated_at: '2024-03-06T09:00:00Z',
    rejection_reason: null,
    changed: true,
    ...overrides,
  };
}

function lastSearchOptions() {
  const calls = (apiClient.searchDocuments as ReturnType<typeof vi.fn>).mock
    .calls;
  return calls[calls.length - 1][2] as Record<string, unknown>;
}

describe('DocumentsPage Member 2 — filtres avancés', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('applies validation, analysis, dates and sort filters', async () => {
    mockList([makeDocument()], [makeCategory()]);
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.selectOptions(
      screen.getByLabelText(/statut de validation/i),
      'validated'
    );
    await userEventInstance.selectOptions(
      screen.getByLabelText(/statut d’analyse/i),
      'completed'
    );
    await userEventInstance.selectOptions(
      screen.getByLabelText(/^tri$/i),
      'titre_asc'
    );
    fireEvent.change(screen.getByLabelText(/créés à partir du/i), {
      target: { value: '2024-01-01' },
    });
    fireEvent.change(screen.getByLabelText(/créés jusqu’au/i), {
      target: { value: '2024-01-31' },
    });

    await waitFor(() => {
      expect(lastSearchOptions()).toEqual(
        expect.objectContaining({
          statut_validation: 'validated',
          statut_analyse: 'completed',
          date_debut: '2024-01-01',
          date_fin: '2024-01-31',
          sort: 'titre',
          order: 'asc',
        })
      );
    });
  });

  test('admin can filter deleted documents, then reset all filters', async () => {
    mockList([makeDocument()]);
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.selectOptions(
      screen.getByLabelText(/^statut$/i),
      'supprime'
    );
    await waitFor(() => {
      expect(lastSearchOptions()).toEqual(
        expect.objectContaining({ statut: 'supprime' })
      );
    });

    await userEventInstance.selectOptions(
      screen.getByLabelText(/statut de validation/i),
      'rejected'
    );
    await userEventInstance.click(
      screen.getByRole('button', { name: /réinitialiser les filtres/i })
    );

    await waitFor(() => {
      expect(lastSearchOptions()).toEqual(
        expect.objectContaining({
          statut: undefined,
          statut_validation: undefined,
          statut_analyse: undefined,
          date_debut: undefined,
          date_fin: undefined,
          sort: 'date_creation',
          order: 'desc',
        })
      );
    });
    expect(
      (screen.getByLabelText(/statut de validation/i) as HTMLSelectElement)
        .value
    ).toBe('');
  });

  test('submitting the search box sends q', async () => {
    mockList([makeDocument()]);
    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    await userEventInstance.type(
      screen.getByLabelText(/rechercher/i),
      '  facture fournisseur  '
    );
    await userEventInstance.click(
      screen.getByRole('button', { name: /^rechercher$/i })
    );

    await waitFor(() => {
      expect(lastSearchOptions()).toEqual(
        expect.objectContaining({ q: 'facture fournisseur' })
      );
    });
  });

  test('ged user does not see the global statut filter', async () => {
    mockList([makeDocument()]);
    const gedAuth = {
      ...createAuthContext(
        ['documents:read', 'documents:validate'],
        permission =>
          ['documents:read', 'documents:validate'].includes(permission)
      ),
      user: { ...mockAdmin, id: 'ged-001', role: 'GED_USER' as const },
    };
    renderPage(gedAuth as ReturnType<typeof createAuthContext>);

    await waitFor(() => {
      expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    });

    expect(screen.queryByLabelText(/^statut$/i)).not.toBeInTheDocument();
    expect(
      screen.getByLabelText(/statut de validation/i)
    ).toBeInTheDocument();
  });
});

describe('DocumentsPage Member 2 — validation définitive', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('validate flow updates the badge', async () => {
    mockList([makeDocument()]);
    (apiClient.validateDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeValidationResponse()
    );
    renderPage();
    const dialog = await openDocumentDetail();

    expect(within(dialog).getByText('En attente')).toBeInTheDocument();
    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^valider$/i })
    );

    const confirmDialog = screen.getByRole('dialog', {
      name: /valider le document/i,
    });
    await userEventInstance.click(
      within(confirmDialog).getByRole('button', {
        name: /valider définitivement/i,
      })
    );

    await waitFor(() => {
      expect(apiClient.validateDocument).toHaveBeenCalledWith('doc-1');
    });
    expect(screen.getByText('Document validé')).toBeInTheDocument();
    await waitFor(() => {
      expect(within(within(dialog).getByRole('region', { name: 'Validation définitive' }))
        .getByText('Validé')).toBeInTheDocument();
    });
  });

  test('reject flow requires and forwards the trimmed motif', async () => {
    mockList([makeDocument()]);
    (apiClient.rejectDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeValidationResponse({
        validation_status: 'rejected',
        rejection_reason: 'Pièce illisible',
      })
    );
    renderPage();
    const dialog = await openDocumentDetail();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^rejeter$/i })
    );
    const rejectDialog = screen.getByRole('dialog', {
      name: /rejeter le document/i,
    });
    await userEventInstance.type(
      within(rejectDialog).getByLabelText(/motif du rejet/i),
      '  Pièce illisible  '
    );
    await userEventInstance.click(
      within(rejectDialog).getByRole('button', { name: /^rejeter$/i })
    );

    await waitFor(() => {
      expect(apiClient.rejectDocument).toHaveBeenCalledWith(
        'doc-1',
        'Pièce illisible'
      );
    });
    expect(screen.getByText('Document rejeté')).toBeInTheDocument();
    await waitFor(() => {
      expect(within(dialog).getByText('Rejeté')).toBeInTheDocument();
    });
  });

  test('reject with an empty motif does not call the API', async () => {
    mockList([makeDocument()]);
    renderPage();
    const dialog = await openDocumentDetail();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^rejeter$/i })
    );
    const rejectDialog = screen.getByRole('dialog', {
      name: /rejeter le document/i,
    });
    await userEventInstance.click(
      within(rejectDialog).getByRole('button', { name: /^rejeter$/i })
    );

    expect(apiClient.rejectDocument).not.toHaveBeenCalled();
  });

  test('reopen flow returns the badge to pending', async () => {
    mockList([
      makeDocument({
        validation_status: 'validated',
        validated_by: 'admin-123',
        validated_at: '2024-03-06T09:00:00Z',
      }),
    ]);
    (apiClient.reopenDocument as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeValidationResponse({
        validation_status: 'pending',
        validated_by: null,
        validated_at: null,
      })
    );
    renderPage();
    const dialog = await openDocumentDetail();

    expect(within(dialog).getByText(/validé par admin-123/i)).toBeInTheDocument();
    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^rouvrir$/i })
    );
    const reopenDialog = screen.getByRole('dialog', {
      name: /rouvrir la validation/i,
    });
    await userEventInstance.click(
      within(reopenDialog).getByRole('button', { name: /^rouvrir$/i })
    );

    await waitFor(() => {
      expect(apiClient.reopenDocument).toHaveBeenCalledWith('doc-1');
    });
    expect(screen.getByText('Validation rouverte')).toBeInTheDocument();
    await waitFor(() => {
      expect(within(dialog).getByText('En attente')).toBeInTheDocument();
    });
  });

  test('rejected document shows its motif and offers validate/reopen', async () => {
    mockList([
      makeDocument({
        validation_status: 'rejected',
        rejection_reason: 'Montant incohérent',
      }),
    ]);
    renderPage();
    const dialog = await openDocumentDetail();

    expect(
      within(dialog).getByText(/motif du rejet : montant incohérent/i)
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: /^valider$/i })
    ).toBeInTheDocument();
    expect(
      within(dialog).getByRole('button', { name: /^rouvrir$/i })
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /^rejeter$/i })
    ).not.toBeInTheDocument();
  });

  test('validation buttons are hidden without documents:validate', async () => {
    const auth = createAuthContext(
      ['documents:read'],
      permission => permission === 'documents:read'
    );
    mockList([makeDocument()]);
    renderPage(auth);
    const dialog = await openDocumentDetail();

    expect(
      within(dialog).getByText(/validation réservée/i)
    ).toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /^valider$/i })
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /^rejeter$/i })
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByRole('button', { name: /^rouvrir$/i })
    ).not.toBeInTheDocument();
  });

  test('a 409 from the backend is shown in the validation modal', async () => {
    mockList([makeDocument()]);
    (
      apiClient.validateDocument as ReturnType<typeof vi.fn>
    ).mockRejectedValue(
      new ApiError(409, 'Vérification non terminée : validation impossible.')
    );
    renderPage();
    const dialog = await openDocumentDetail();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^valider$/i })
    );
    const confirmDialog = screen.getByRole('dialog', {
      name: /valider le document/i,
    });
    await userEventInstance.click(
      within(confirmDialog).getByRole('button', {
        name: /valider définitivement/i,
      })
    );

    await waitFor(() => {
      expect(
        within(confirmDialog).getByText(/vérification non terminée/i)
      ).toBeInTheDocument();
    });
  });
});

describe('DocumentsPage Member 2 — traçabilité', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('timeline loads page by page with « charger plus »', async () => {
    mockList([makeDocument()]);
    (
      apiClient.listDocumentVersions as ReturnType<typeof vi.fn>
    ).mockResolvedValue([makeVersion()]);
    (
      apiClient.getDocumentHistory as ReturnType<typeof vi.fn>
    ).mockImplementation((_docId: string, page: number) =>
      Promise.resolve(
        page === 1
          ? makeHistoryPage(
              [
                makeHistoryEvent(),
                makeHistoryEvent({
                  event_id: 'evt-2',
                  action: 'status_changed',
                  previous_value: 'validated',
                  new_value: 'pending',
                  changes: null,
                  extras: { domaine: 'validation', resultat: 'reopened' },
                  date_creation: '2024-03-07T09:00:00Z',
                }),
              ],
              1,
              3
            )
          : makeHistoryPage(
              [
                makeHistoryEvent({
                  event_id: 'evt-3',
                  action: 'imported',
                  previous_value: null,
                  new_value: null,
                  changes: null,
                  extras: {},
                  date_creation: '2024-01-01T00:00:00Z',
                }),
              ],
              2,
              3
            )
      )
    );
    renderPage();
    const dialog = await openDocumentDetail();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^historique$/i })
    );

    expect(await within(dialog).findByText('Document validé')).toBeInTheDocument();
    expect(
      within(dialog).getAllByText(/acteur : ged-001/i).length
    ).toBeGreaterThanOrEqual(1);
    expect(
      within(dialog).getByText(/validation_status : pending → validated/)
    ).toBeInTheDocument();
    expect(within(dialog).getByText('Validation rouverte')).toBeInTheDocument();
    // Le tableau des versions existant reste présent.
    expect(
      await screen.findByRole('grid', { name: /historique des versions/i })
    ).toBeInTheDocument();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /charger plus/i })
    );

    await waitFor(() => {
      expect(within(dialog).getByText('Document importé')).toBeInTheDocument();
    });
    expect(apiClient.getDocumentHistory).toHaveBeenCalledWith(
      'doc-1',
      1,
      20
    );
    expect(apiClient.getDocumentHistory).toHaveBeenCalledWith(
      'doc-1',
      2,
      20
    );
    expect(
      within(dialog).queryByRole('button', { name: /charger plus/i })
    ).not.toBeInTheDocument();
  });

  test('empty history shows an empty state', async () => {
    mockList([makeDocument()]);
    (
      apiClient.listDocumentVersions as ReturnType<typeof vi.fn>
    ).mockResolvedValue([]);
    renderPage();
    const dialog = await openDocumentDetail();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^historique$/i })
    );

    expect(
      await within(dialog).findByText(/aucun événement d’historique/i)
    ).toBeInTheDocument();
  });

  test('history error can be retried', async () => {
    mockList([makeDocument()]);
    (
      apiClient.listDocumentVersions as ReturnType<typeof vi.fn>
    ).mockResolvedValue([]);
    (
      apiClient.getDocumentHistory as ReturnType<typeof vi.fn>
    )
      .mockRejectedValueOnce(new ApiError(500, 'Erreur historique.'))
      .mockResolvedValue(makeHistoryPage([makeHistoryEvent()], 1, 1));
    renderPage();
    const dialog = await openDocumentDetail();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^historique$/i })
    );

    expect(
      await within(dialog).findByText(/erreur historique/i)
    ).toBeInTheDocument();

    await userEventInstance.click(
      within(dialog).getByRole('button', { name: /^réessayer$/i })
    );

    expect(await within(dialog).findByText('Document validé')).toBeInTheDocument();
  });
});
