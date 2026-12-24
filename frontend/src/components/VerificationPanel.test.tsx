import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { VerificationPanel } from './VerificationPanel';
import { ToastProvider } from './Toast';
import { apiClient } from '../api/client';
import type { Category, DocumentAnalysis, GedDocument, VerificationResult } from '../types';

vi.mock('../api/client', () => ({
  apiClient: {
    getVerificationStatus: vi.fn(), verifyDocument: vi.fn(), correctDocumentField: vi.fn(),
    getDocumentAnalysis: vi.fn(), getDocument: vi.fn(),
    acceptSuggestionField: vi.fn(), rejectSuggestionField: vi.fn(),
    rejectDocumentAnalysisSuggestion: vi.fn(),
  },
  ApiError: class extends Error { constructor(public status: number, public message: string) { super(message); this.name = 'ApiError'; } },
}));

const category: Category = {
  id: 'cat-1', nom: 'Facture', description: null, couleur: null, icone: null, actif: true,
  date_creation: '2024-01-01T00:00:00Z', date_modification: '2024-01-01T00:00:00Z', created_by: null, updated_by: null,
  champs: [
    { nom: 'numero', libelle: 'Numéro', type: 'texte', requis: true, options: [] },
    { nom: 'montant', libelle: 'Montant', type: 'nombre', requis: false, options: [] },
    { nom: 'statut', libelle: 'Statut', type: 'liste', requis: false, options: ['Payée', 'Impayée'] },
    { nom: 'date_facture', libelle: 'Date', type: 'date', requis: false, options: [] },
    { nom: 'archivée', libelle: 'Archivée', type: 'booleen', requis: false, options: [] },
  ],
};

const doc = {
  id: 'doc-1', titre: 'Facture fournisseur', description: null, category_id: 'cat-1', owner_id: 'ged-001',
  metadata: { montant: 'beaucoup' }, statut: 'actif', statut_verification: 'incomplet', current_version: 1,
  date_creation: '2024-01-01T00:00:00Z', date_modification: '2024-01-01T00:00:00Z', created_by: 'ged-001', updated_by: null,
  deleted_at: null, deleted_by: null,
  current_file: { id: 'v1', document_id: 'doc-1', version: 1, file_id: 'f1', filename: 'facture.pdf', content_type: 'application/pdf', size: 10, sha256: 'a', commentaire: null, uploaded_by: 'ged-001', date_creation: '2024-01-01T00:00:00Z' },
} as unknown as GedDocument;

const baseVerification = (over: Partial<VerificationResult> = {}): VerificationResult => ({
  document_id: 'doc-1', verifie: false, statut: 'actif', statut_verification: 'incomplet', category_id: 'cat-1',
  category_nom: 'Facture', champs_obligatoires: ['numero'], champs_ok: [],
  champs_manquants: ["Champ obligatoire 'Numéro' (numero) manquant."],
  champs_invalides: ["'Montant' (montant) : Le champ 'Montant' doit être un nombre."],
  erreurs: ["Champ obligatoire 'Numéro' (numero) manquant."], completeness_percent: 0, metadata: { montant: 'beaucoup' }, ...over,
});

function renderPanel(canWrite = true, onRefreshed?: () => Promise<void>) {
  return render(
    <ToastProvider>
      <VerificationPanel document={doc} category={category} canWrite={canWrite} onRefreshed={onRefreshed} />
    </ToastProvider>,
  );
}

describe('VerificationPanel', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders missing/invalid fields and completeness', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    renderPanel();
    expect((await screen.findAllByText(/Champ obligatoire 'Numéro' \(numero\) manquant/)).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/doit être un nombre/).length).toBeGreaterThan(0);
    expect(screen.getByText(/Complétude/)).toBeInTheDocument();
    expect(screen.getByText(/Statut global/)).toBeInTheDocument();
  });

  it('starts verification on button click', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    vi.mocked(apiClient.verifyDocument).mockResolvedValue(baseVerification({ statut_verification: 'complet', verifie: true, champs_manquants: [], champs_invalides: [], erreurs: [], champs_ok: ['numero'], completeness_percent: 100 }));
    renderPanel();
    await screen.findAllByText(/manquant/);
    await userEvent.setup().click(screen.getByText('Démarrer / relancer la vérification'));
    await waitFor(() => expect(apiClient.verifyDocument).toHaveBeenCalledWith('doc-1'));
    expect(await screen.findByText(/Complet/)).toBeInTheDocument();
  });

  it('renders dynamic fields of all types with required indicator', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    renderPanel();
    expect(await screen.findByLabelText(/Numéro/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Montant/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Statut/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Date/)).toBeInTheDocument();
    expect(screen.getByLabelText(/Archivée/)).toBeInTheDocument();
    expect(screen.getByText(/Numéro \*/)).toBeInTheDocument();
  });

  it('client validation: required field empty blocks correction', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    renderPanel();
    await screen.findAllByText(/manquant/);
    await userEvent.setup().click(screen.getByText('Enregistrer les corrections'));
    expect(await screen.findByText(/est requis/)).toBeInTheDocument();
    expect(apiClient.correctDocumentField).not.toHaveBeenCalled();
  });

  it('successful correction sends typed values, refreshes and re-verifies', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    vi.mocked(apiClient.correctDocumentField).mockResolvedValue({ success: true, changed: true, document_id: 'doc-1', field: 'numero', value: 'F-42', previous_value: null, message: 'ok', statut_verification: 'non_verifie', verification: null });
    vi.mocked(apiClient.verifyDocument).mockResolvedValue(baseVerification({ statut_verification: 'complet', completeness_percent: 100, champs_manquants: [], champs_invalides: [], erreurs: [], champs_ok: ['numero'] }));
    const refreshed = vi.fn(async () => {});
    const user = userEvent.setup();
    renderPanel(true, refreshed);
    await user.type(await screen.findByLabelText(/Numéro/), 'F-42');
    const montantInput = screen.getByLabelText(/Montant/) as HTMLInputElement;
    await user.clear(montantInput); await user.type(montantInput, '0');
    await user.click(screen.getByText('Enregistrer les corrections'));
    await waitFor(() => expect(apiClient.correctDocumentField).toHaveBeenCalledWith('doc-1', { field_name: 'numero', value: 'F-42' }));
    expect(apiClient.correctDocumentField).toHaveBeenCalledWith('doc-1', { field_name: 'montant', value: 0 });
    await waitFor(() => expect(refreshed).toHaveBeenCalled());
    expect(apiClient.verifyDocument).toHaveBeenCalledWith('doc-1');
  });

  it('preserves false boolean value', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification({ metadata: { numero: 'F-1' }, champs_manquants: [], champs_invalides: [], erreurs: [] }));
    vi.mocked(apiClient.correctDocumentField).mockResolvedValue({ success: true, changed: true, document_id: 'doc-1', field: 'archivée', value: false, previous_value: null, message: 'ok', statut_verification: 'non_verifie', verification: null });
    vi.mocked(apiClient.verifyDocument).mockResolvedValue(baseVerification());
    const user = userEvent.setup();
    renderPanel();
    await user.selectOptions(await screen.findByLabelText(/Archivée/), 'false');
    await user.click(screen.getByText('Enregistrer les corrections'));
    await waitFor(() => expect(apiClient.correctDocumentField).toHaveBeenCalledWith('doc-1', { field_name: 'archivée', value: false }));
  });

  it('failed correction shows backend error', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    vi.mocked(apiClient.correctDocumentField).mockRejectedValue(new Error('Valeur invalide backend'));
    const user = userEvent.setup();
    renderPanel();
    await user.type(await screen.findByLabelText(/Numéro/), 'F-42');
    const montant = screen.getByLabelText(/Montant/) as HTMLInputElement;
    await user.clear(montant); await user.type(montant, '12');
    await user.click(screen.getByText('Enregistrer les corrections'));
    expect(await screen.findByText(/Valeur invalide backend/)).toBeInTheDocument();
  });

  it('loading state shown initially', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockReturnValue(new Promise(() => {}));
    renderPanel();
    expect(screen.getByText(/Chargement du statut/)).toBeInTheDocument();
  });

  it('permission restriction: no write permission hides form', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    renderPanel(false);
    expect(await screen.findByText(/permission « documents:write »/)).toBeInTheDocument();
    expect(screen.queryByText('Enregistrer les corrections')).not.toBeInTheDocument();
  });

  it('API error on load is displayed', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockRejectedValue(new Error('boom'));
    renderPanel();
    expect(await screen.findByText(/boom|Erreur lors du chargement/)).toBeInTheDocument();
  });
});

// ---------------------------------------------------------------------------
// AI suggestions section (provider/model, evidence, provenance, per-field decisions)
// ---------------------------------------------------------------------------

const baseAnalysis = (over: Partial<DocumentAnalysis> = {}): DocumentAnalysis => ({
  document_id: 'doc-1', version: 1, statut: 'completed', provider: 'groq',
  model_id: 'openai/gpt-oss-20b', analysis_outcome: 'completed', fallback_reason: null,
  duration_seconds: 1.2, prompt_tokens: 100, completion_tokens: 50, total_tokens: 150,
  predicted_category_id: 'cat-1', predicted_category_name: 'Facture',
  classification_confidence: 0.9, classification_candidates: [],
  resume: 'Facture fournisseur Atlas.', mots_cles: [], entites: [],
  suggested_metadata: { numero: 'F-100', montant: 42 },
  evidence: { numero: 'Facture N° F-100 du 01/01/2024' },
  suggestion_sources: { numero: 'groq', montant: 'agreement' },
  disagreements: [{ field: 'montant', groq_value: 42, deterministic_value: 43 }],
  analysis_run_id: 'run-1', error_message: null, error_code: null,
  texte_extrait_length: 100, texte_tronque: false, ocr_used: false, ocr_language: null,
  extraction_method: 'native_text', langue_detectee: 'fr',
  date_creation: '2024-01-01T00:00:00Z', date_modification: '2024-01-01T00:00:00Z',
  ...over,
} as unknown as DocumentAnalysis);

function renderPanelWithAnalysis(
  document: GedDocument,
  analysis: DocumentAnalysis,
  canWrite = true,
) {
  return render(
    <ToastProvider>
      <VerificationPanel document={document} category={category} canWrite={canWrite} analysis={analysis} />
    </ToastProvider>,
  );
}

describe('VerificationPanel AI suggestions', () => {
  beforeEach(() => vi.clearAllMocks());

  it('renders provider/model, resume, evidence (plain text), source badge and disagreement', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    renderPanelWithAnalysis(doc, baseAnalysis());
    expect(await screen.findByText(/Groq \(openai\/gpt-oss-20b\)/)).toBeInTheDocument();
    expect(screen.getByText(/Facture fournisseur Atlas/)).toBeInTheDocument();
    expect(screen.getByText(/Facture N° F-100 du 01\/01\/2024/)).toBeInTheDocument();
    expect(screen.getByText('IA (Groq)')).toBeInTheDocument();
    expect(screen.getByText(/Désaccord IA\/déterministe/)).toBeInTheDocument();
    expect(screen.getByText(/Suggérée : F-100/)).toBeInTheDocument();
  });

  it('shows deterministic fallback hint when fallback_reason is present', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    renderPanelWithAnalysis(doc, baseAnalysis({
      provider: 'deterministic', model_id: null, fallback_reason: 'rate_limited',
      suggestion_sources: { numero: 'deterministic', montant: 'deterministic' },
    }));
    expect(await screen.findByText(/Mode dégradé/)).toBeInTheDocument();
    expect(screen.getByText(/rate_limited/)).toBeInTheDocument();
    expect(screen.getByText('Analyse déterministe (locale)')).toBeInTheDocument();
  });

  it('accept sends expected_run_id and expected_metadata_revision', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    const analysis = baseAnalysis();
    vi.mocked(apiClient.acceptSuggestionField).mockResolvedValue({
      document: { ...doc, metadata_revision: 4 }, analysis,
    } as never);
    const docV3 = { ...doc, metadata_revision: 3 } as unknown as GedDocument;
    renderPanelWithAnalysis(docV3, analysis);
    const user = userEvent.setup();
    await user.click((await screen.findAllByText('Accepter'))[0]);
    await waitFor(() => expect(apiClient.acceptSuggestionField).toHaveBeenCalledWith(
      'doc-1', 'numero', { expected_run_id: 'run-1', expected_metadata_revision: 3 },
    ));
  });

  it('reject calls field-reject endpoint and writes no metadata', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    const analysis = baseAnalysis();
    vi.mocked(apiClient.rejectSuggestionField).mockResolvedValue(analysis);
    renderPanelWithAnalysis(doc, analysis);
    const user = userEvent.setup();
    await user.click((await screen.findAllByText('Rejeter'))[0]);
    await waitFor(() => expect(apiClient.rejectSuggestionField).toHaveBeenCalledWith(
      'doc-1', 'numero', { expected_run_id: 'run-1' },
    ));
    expect(apiClient.correctDocumentField).not.toHaveBeenCalled();
  });

  it('409 on accept refreshes and preserves unsaved correction input', async () => {
    const { ApiError } = await import('../api/client');
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    const analysis = baseAnalysis();
    vi.mocked(apiClient.acceptSuggestionField).mockRejectedValue(new ApiError(409, 'Conflit'));
    vi.mocked(apiClient.getDocument).mockResolvedValue({ ...doc, metadata_revision: 9 } as never);
    vi.mocked(apiClient.getDocumentAnalysis).mockResolvedValue(analysis);
    const user = userEvent.setup();
    renderPanelWithAnalysis({ ...doc, metadata_revision: 3 } as unknown as GedDocument, analysis);
    const numeroInput = await screen.findByLabelText(/Numéro/);
    await user.type(numeroInput, 'BROUILLON');
    await user.click((await screen.findAllByText('Accepter'))[0]);
    expect(await screen.findByText(/Conflit de version \(409\)/)).toBeInTheDocument();
    await waitFor(() => expect((screen.getByLabelText(/Numéro/) as HTMLInputElement).value).toBe('BROUILLON'));
  });

  it('successful accept preserves unsaved correction input in another field', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    const analysis = baseAnalysis();
    vi.mocked(apiClient.acceptSuggestionField).mockResolvedValue({
      document: { ...doc, metadata_revision: 4 }, analysis,
    } as never);
    const user = userEvent.setup();
    renderPanelWithAnalysis(doc, analysis);
    const montantInput = await screen.findByLabelText(/Montant/) as HTMLInputElement;
    await user.clear(montantInput);
    await user.type(montantInput, '1300');
    expect(montantInput.value).toBe('1300');
    await user.click((await screen.findAllByText('Accepter'))[0]);
    await waitFor(() => expect(apiClient.acceptSuggestionField).toHaveBeenCalled());
    await waitFor(() => expect((screen.getByLabelText(/Montant/) as HTMLInputElement).value).toBe('1300'));
  });

  it('definitively validated document shows no accept/reject buttons', async () => {
    vi.mocked(apiClient.getVerificationStatus).mockResolvedValue(baseVerification());
    const validatedDoc = { ...doc, validation_status: 'validated' } as unknown as GedDocument;
    renderPanelWithAnalysis(validatedDoc, baseAnalysis());
    expect(await screen.findByText(/définitivement validé/)).toBeInTheDocument();
    expect(screen.queryByText('Accepter')).not.toBeInTheDocument();
    expect(screen.queryByText('Rejeter')).not.toBeInTheDocument();
  });
});
