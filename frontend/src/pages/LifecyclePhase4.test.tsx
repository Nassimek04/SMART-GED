import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { DocumentsPage } from './DocumentsPage';
import { AuthContext } from '../context/AuthContext';
import { ToastProvider } from '../components/Toast';
import { LifecycleBadge, LIFECYCLE_LABELS } from '../components/LifecycleStatus';
import { apiClient, ApiError } from '../api/client';
import type { LifecycleStatus } from '../types';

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
    verifyDocument: vi.fn().mockResolvedValue({ document_id: 'doc-1', verifie: true, statut: 'actif', statut_verification: 'complet', category_id: 'cat-1', category_nom: 'Facture', champs_obligatoires: ['numero'], champs_ok: ['numero'], champs_manquants: [], champs_invalides: [], erreurs: [], completeness_percent: 100, metadata: { numero: 'F-1' } }),
    correctDocumentField: vi.fn(),
    getVerificationStatus: vi.fn().mockResolvedValue({ document_id: 'doc-1', verifie: false, statut: 'actif', statut_verification: 'incomplet', category_id: 'cat-1', category_nom: 'Facture', champs_obligatoires: ['numero'], champs_ok: [], champs_manquants: ["Champ obligatoire 'Numéro' (numero) manquant."], champs_invalides: [], erreurs: [], completeness_percent: 0, metadata: { numero: 'F-1' } }),
    getMyPermissions: vi.fn(),
    login: vi.fn(),
    getMe: vi.fn(),
    setToken: vi.fn(),
    runDocumentAnalysis: vi.fn(),
    getDocumentAnalysis: vi.fn(),
    getDocumentVersionAnalysis: vi.fn(),
    applyDocumentAnalysisSuggestion: vi.fn(),
    acceptSuggestionField: vi.fn(),
    rejectSuggestionField: vi.fn(),
    rejectDocumentAnalysisSuggestion: vi.fn(),
  },
  ApiError: class extends Error {
    constructor(public status: number, public message: string) {
      super(message);
      this.name = 'ApiError';
    }
  },
}));

const user = userEvent.setup();

const ALL_PERMISSIONS = [
  'documents:read', 'documents:write', 'documents:delete', 'documents:validate',
  'categories:read', 'categories:write', 'users:read', 'users:write',
];

function makeAuth(overrides: Record<string, unknown> = {}) {
  return {
    isAuthenticated: true,
    isLoading: false,
    user: {
      id: 'admin-123', nom: 'Admin', prenom: 'Test',
      email: 'admin@example.com', role: 'ADMIN' as const,
      date_creation: '2024-01-01T00:00:00Z',
    },
    permissions: ALL_PERMISSIONS,
    hasPermission: () => true,
    login: vi.fn(),
    logout: vi.fn(),
    ...overrides,
  };
}

function makeVersion() {
  return {
    id: 'ver-1', document_id: 'doc-1', version: 1, file_id: 'fs-1',
    filename: 'facture.pdf', content_type: 'application/pdf', size: 2048,
    sha256: 'a'.repeat(64), commentaire: null, uploaded_by: 'ged-001',
    date_creation: '2024-01-01T00:00:00Z',
  };
}

function makeDocument(overrides: Record<string, unknown> = {}) {
  return {
    id: 'doc-1',
    titre: 'Facture fournisseur',
    description: null,
    category_id: 'cat-1',
    owner_id: 'ged-001',
    metadata: { numero: 'F-1' },
    metadata_revision: 0,
    statut: 'actif',
    statut_verification: 'non_verifie',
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

function makeCategory() {
  return {
    id: 'cat-1', nom: 'Facture', description: null, couleur: null, icone: null,
    actif: true,
    champs: [
      { nom: 'numero', libelle: 'Numéro', type: 'texte', requis: true, options: [] },
      { nom: 'montant', libelle: 'Montant', type: 'nombre', requis: false, options: [] },
    ],
    date_creation: '2024-01-01T00:00:00Z',
    date_modification: '2024-01-01T00:00:00Z',
    created_by: 'admin-123', updated_by: null,
  };
}

function makeAnalysis(overrides: Record<string, unknown> = {}) {
  return {
    id: 'ana-1', document_id: 'doc-1', version: 1, file_id: 'fs-1',
    filename: 'facture.pdf', content_type: 'application/pdf',
    statut: 'completed', extraction_method: 'pdf_text', ocr_used: false,
    ocr_language: null, texte_extrait: 'Facture F-1', texte_tronque: false,
    text_length: 10, langue_detectee: 'fr',
    predicted_category_id: 'cat-1', predicted_category_name: 'Facture',
    classification_confidence: 0.9, classification_candidates: [],
    resume: null, mots_cles: [],
    entites: { dates: [], montants: [], emails: [], telephones: [], numeros: [], pourcentages: [] },
    suggested_metadata: { numero: 'F-2' },
    error_code: null, error_message: null,
    analyzed_by: 'ged-001', provider: 'deterministic', model_id: null,
    analysis_run_id: 'run-1',
    date_creation: '2024-01-02T00:00:00Z', date_modification: '2024-01-02T00:00:00Z',
    date_analyse: '2024-01-02T00:00:00Z',
    ...overrides,
  };
}

const paginated = (items: unknown[]) => ({ items, total: items.length, page: 1, page_size: 20 });

function mockList(documents: unknown[]) {
  vi.mocked(apiClient.searchDocuments).mockResolvedValue(paginated(documents) as never);
  vi.mocked(apiClient.listCategories).mockResolvedValue(paginated([makeCategory()]) as never);
  vi.mocked(apiClient.getDocumentHistory).mockResolvedValue(
    { items: [], total: 0, page: 1, page_size: 20 } as never,
  );
}

function renderPage(auth: ReturnType<typeof makeAuth> = makeAuth()) {
  return render(
    <AuthContext.Provider value={auth as never}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/admin/documents']}>
          <Routes>
            <Route path="/admin/documents" element={<DocumentsPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </AuthContext.Provider>,
  );
}

async function openDetail(doc: ReturnType<typeof makeDocument>, analysis: Record<string, unknown>) {
  vi.mocked(apiClient.getDocument).mockResolvedValue(doc as never);
  vi.mocked(apiClient.getDocumentAnalysis).mockResolvedValue(analysis as never);
  renderPage();
  await waitFor(() => expect(screen.getByText('Facture fournisseur')).toBeInTheDocument());
  await user.click(screen.getByTitle('Ouvrir'));
  return screen.getByRole('dialog', { name: /facture fournisseur/i });
}

describe('LifecyclePhase4', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.listDocumentVersions).mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('masque la revue courante pendant la consultation historique et conserve le brouillon', async () => {
    const historical = makeVersion();
    const current = { ...makeVersion(), id: 'ver-2', version: 2, filename: 'courante.pdf' };
    const doc = makeDocument({ current_version: 2, current_file: current });
    mockList([doc]);
    vi.mocked(apiClient.listDocumentVersions).mockResolvedValue([current, historical]);

    const view = within(await openDetail(doc, makeAnalysis({ version: 2 })));
    const field = await view.findByLabelText('Montant');
    await user.type(field, '1300');
    await user.selectOptions(view.getByLabelText('Version affichée'), '1');

    expect(view.getByRole('region', { name: 'Consultation historique' })).toBeVisible();
    expect(view.queryByRole('button', { name: 'Valider' })).not.toBeInTheDocument();
    expect(view.queryByRole('region', { name: "Suggestions de l'analyse IA" })).not.toBeInTheDocument();
    expect(field).not.toBeVisible();
    expect(apiClient.previewDocumentVersion).toHaveBeenLastCalledWith('doc-1', 1, expect.any(AbortSignal));

    await user.click(view.getByRole('button', { name: 'Revenir à la version courante' }));
    expect(field).toBeVisible();
    expect(field).toHaveValue(1300);
    expect(view.getByLabelText('Version affichée')).toHaveFocus();
    expect(apiClient.restoreDocumentVersion).not.toHaveBeenCalled();
  });

  it('ne présente pas les résultats d’une autre version comme analyse courante', async () => {
    const doc = makeDocument({ current_version: 2, current_file: { ...makeVersion(), version: 2 } });
    // Le tableau n'a pas encore reçu la nouvelle version.
    mockList([makeDocument()]);
    const view = within(await openDetail(doc, makeAnalysis({
      version: 1, resume: 'Résumé réservé à la version v1',
    })));
    expect(await view.findByRole('heading', { name: 'Revue de la version v2' })).toBeVisible();
    expect(await view.findByText(/n'a pas encore été analysé/)).toBeVisible();
    expect(view.queryByText('Résumé réservé à la version v1')).not.toBeInTheDocument();
    expect(view.queryByRole('button', { name: 'Appliquer la suggestion' })).not.toBeInTheDocument();
  });

  it('affiche les six libellés de cycle de vie', () => {
    const states: LifecycleStatus[] = [
      'IMPORTE', 'EN_COURS_TRAITEMENT', 'A_VERIFIER', 'INCOMPLET', 'VALIDE', 'ERREUR_TRAITEMENT',
    ];
    for (const state of states) {
      const { unmount } = render(<LifecycleBadge status={state} />);
      expect(screen.getByText(LIFECYCLE_LABELS[state])).toBeInTheDocument();
      unmount();
    }
  });

  it('actualise automatiquement le statut après import (polling borné)', async () => {
    vi.useFakeTimers();
    const imported = makeDocument({ lifecycle_status: 'IMPORTE', statut_verification: 'non_verifie' });
    const done = makeDocument({ lifecycle_status: 'A_VERIFIER', statut_verification: 'complet' });
    let calls = 0;
    vi.mocked(apiClient.searchDocuments).mockImplementation(async () => {
      calls += 1;
      return paginated([calls === 1 ? imported : done]) as never;
    });
    vi.mocked(apiClient.listCategories).mockResolvedValue(paginated([makeCategory()]) as never);
    vi.mocked(apiClient.getDocumentHistory).mockResolvedValue(
      { items: [], total: 0, page: 1, page_size: 20 } as never,
    );

    renderPage();
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    expect(screen.getAllByText('Importé').length).toBeGreaterThan(0);

    await act(async () => { vi.advanceTimersByTime(3000); });
    await act(async () => { await Promise.resolve(); });
    expect(screen.getAllByText('À vérifier').length).toBeGreaterThan(0);
    expect(screen.queryByText('Importé')).not.toBeInTheDocument();
  });

  it('arrête le polling au démontage', async () => {
    vi.useFakeTimers();
    mockList([makeDocument({ lifecycle_status: 'EN_COURS_TRAITEMENT' })]);

    const { unmount } = renderPage();
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    const before = vi.mocked(apiClient.searchDocuments).mock.calls.length;
    expect(before).toBeGreaterThan(0);

    unmount();
    await act(async () => { vi.advanceTimersByTime(12000); });
    expect(vi.mocked(apiClient.searchDocuments).mock.calls.length).toBe(before);
  });

  it('relance un document en erreur avec une clé d’idempotence', async () => {
    mockList([makeDocument({ lifecycle_status: 'ERREUR_TRAITEMENT' })]);
    vi.mocked(apiClient.runDocumentAnalysis).mockResolvedValue(
      makeAnalysis({ statut: 'processing' }) as never,
    );

    renderPage();
    await waitFor(() => expect(screen.getByText('Erreur de traitement')).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: 'Réessayer' }));

    await waitFor(() => expect(apiClient.runDocumentAnalysis).toHaveBeenCalledTimes(1));
    const args = vi.mocked(apiClient.runDocumentAnalysis).mock.calls[0];
    expect(args[0]).toBe('doc-1');
    expect(typeof args[2]).toBe('string');
    expect((args[2] as string).length).toBeGreaterThanOrEqual(16);
  });

  it('affiche un message français en cas de rejet 409 du retry', async () => {
    mockList([makeDocument({ lifecycle_status: 'ERREUR_TRAITEMENT' })]);
    vi.mocked(apiClient.runDocumentAnalysis).mockRejectedValue(
      new ApiError(409, 'Traitement déjà actif.'),
    );

    renderPage();
    await waitFor(() => expect(screen.getByText('Erreur de traitement')).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: 'Réessayer' }));

    await waitFor(() =>
      expect(screen.getByText('Un traitement est déjà en cours pour ce document.')).toBeInTheDocument(),
    );
  });

  it('préserve les corrections non enregistrées pendant un rafraîchissement', async () => {
    vi.useFakeTimers();
    const doc = makeDocument({ lifecycle_status: 'EN_COURS_TRAITEMENT' });
    const fresh = makeDocument({
      lifecycle_status: 'A_VERIFIER',
      metadata: { numero: 'F-CONTEMPORAIN' },
      metadata_revision: 1,
    });
    vi.mocked(apiClient.getDocument)
      .mockResolvedValueOnce(doc as never)
      .mockResolvedValue(fresh as never);
    vi.mocked(apiClient.getDocumentAnalysis)
      .mockResolvedValueOnce(makeAnalysis({ statut: 'processing' }) as never)
      .mockResolvedValue(makeAnalysis({
        statut: 'completed', analysis_run_id: 'run-2', suggested_metadata: { numero: 'F-3' },
      }) as never);
    mockList([doc]);

    renderPage();
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    fireEvent.click(screen.getByTitle('Ouvrir'));
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const dialog = screen.getByRole('dialog', { name: /facture fournisseur/i });
    const input = dialog.querySelector('#correction-montant') as HTMLInputElement | null;
    expect(input).not.toBeNull();
    fireEvent.change(input!, { target: { value: '1300' } });
    expect(input!.value).toBe('1300');

    await act(async () => { vi.advanceTimersByTime(3000); });
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await Promise.resolve(); });

    const after = dialog.querySelector('#correction-montant') as HTMLInputElement | null;
    expect(after).toBe(input);
    expect(after!.value).toBe('1300');
    expect(within(dialog).getByText('Suggérée : F-3')).toBeVisible();
  });

  it('explique en français un conflit 409 de barrière de catégorie lors de la validation', async () => {
    mockList([makeDocument({ statut_verification: 'complet' })]);
    vi.mocked(apiClient.validateDocument).mockRejectedValue(
      new ApiError(409, 'Une modification de cette catégorie est déjà en cours.'),
    );
    const dialog = await openDetail(makeDocument({ statut_verification: 'complet' }), makeAnalysis());
    await user.click(within(dialog).getByRole('button', { name: /^valider$/i }));
    const confirm = screen.getByRole('dialog', { name: /valider le document/i });
    await user.click(within(confirm).getByRole('button', { name: /valider définitivement/i }));

    await waitFor(() =>
      expect(
        screen.getAllByText('La définition de la catégorie est en cours de modification : réessayez dans quelques instants.').length,
      ).toBeGreaterThan(0),
    );
  });

  it('désactive la validation définitive quand le traitement est incomplet', async () => {
    const doc = makeDocument({ lifecycle_status: 'IMPORTE' });
    mockList([doc]);
    const dialog = await openDetail(doc, makeAnalysis({ statut: 'pending' }));

    expect(within(dialog).getByRole('button', { name: /^valider$/i })).toBeDisabled();
    expect(within(dialog).getByText('Validation disponible après la revue humaine.')).toBeInTheDocument();
  });

  it('réserve la validation aux utilisateurs autorisés', async () => {
    mockList([makeDocument({ statut_verification: 'complet' })]);
    const auth = makeAuth({
      permissions: ALL_PERMISSIONS.filter((p) => p !== 'documents:validate'),
      hasPermission: (p: string) => p !== 'documents:validate',
    });
    vi.mocked(apiClient.getDocument).mockResolvedValue(makeDocument() as never);
    vi.mocked(apiClient.getDocumentAnalysis).mockResolvedValue(makeAnalysis() as never);
    renderPage(auth as never);
    await waitFor(() => expect(screen.getByText('Facture fournisseur')).toBeInTheDocument());
    await user.click(screen.getByTitle('Ouvrir'));
    const dialog = screen.getByRole('dialog', { name: /facture fournisseur/i });

    expect(
      within(dialog).getByText('Validation réservée aux utilisateurs autorisés (documents:validate).'),
    ).toBeInTheDocument();
  });

  it('affiche la provenance réelle du fournisseur d’analyse', async () => {
    const doc = makeDocument({ statut_verification: 'complet' });
    mockList([doc]);
    const dialog = await openDetail(doc, makeAnalysis({ provider: 'deterministic' }));

    await waitFor(() =>
      expect(within(dialog).getByText('Analyse déterministe (locale)')).toBeInTheDocument(),
    );
  });

  async function openForWholeApply() {
    const doc = makeDocument({ metadata: {} });
    mockList([doc]);
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue({
      document_id: 'doc-1', statut_verification: 'non_verifie', metadata: {},
      category_id: 'cat-1', champs_obligatoires: ['numero'], champs_manquants: ['numero'],
      champs_invalides: [], champs_ok: [], erreurs: [], completude: 0,
    } as never);
    const dialog = await openDetail(doc, makeAnalysis({
      suggested_metadata: { numero: 'F-2', montant: 1250 },
    }));
    const fresh = makeDocument({ metadata: { numero: 'F-2', montant: 1250 }, metadata_revision: 1 });
    vi.mocked(apiClient.getDocument).mockResolvedValue(fresh as never);
    vi.mocked(apiClient.applyDocumentAnalysisSuggestion).mockResolvedValue(fresh as never);
    return dialog;
  }

  it('affiche les métadonnées confirmées immédiatement après une application globale', async () => {
    const dialog = await openForWholeApply();
    const numeroInput = dialog.querySelector('#correction-numero') as HTMLInputElement;
    expect(numeroInput.value).toBe('');

    await user.click(within(dialog).getByRole('button', { name: /appliquer la suggestion/i }));

    await waitFor(() => expect(numeroInput.value).toBe('F-2'));
    expect((dialog.querySelector('#correction-montant') as HTMLInputElement).value).toBe('1250');
  });

  it('préserve une saisie non enregistrée lors de l’application globale', async () => {
    const dialog = await openForWholeApply();
    const montantInput = dialog.querySelector('#correction-montant') as HTMLInputElement;
    fireEvent.change(montantInput, { target: { value: '1300' } });
    expect(montantInput.value).toBe('1300');

    await user.click(within(dialog).getByRole('button', { name: /appliquer la suggestion/i }));

    await waitFor(() =>
      expect((dialog.querySelector('#correction-numero') as HTMLInputElement).value).toBe('F-2'),
    );
    expect(montantInput.value).toBe('1300');
  });

  it('rend la barre mobile et le bouton de menu accessibles (structure)', async () => {
    mockList([]);
    const { container } = renderPage();
    await waitFor(() => expect(screen.getByText(/Aucun document trouvé/)).toBeInTheDocument());

    expect(container.querySelector('.mobile-topbar')).not.toBeNull();
    expect(screen.getByRole('button', { name: /ouvrir le menu/i })).toBeInTheDocument();
  });
});
