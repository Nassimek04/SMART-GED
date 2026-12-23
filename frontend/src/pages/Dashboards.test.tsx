import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { AdminDashboard } from './AdminDashboard';
import { GedUserDashboard } from './GedUserDashboard';
import { AuthContext } from '../context/AuthContext';
import { apiClient, ApiError } from '../api/client';

vi.mock('../api/client', () => ({
  apiClient: {
    listUsers: vi.fn(),
    listDocuments: vi.fn(),
    getDashboardStats: vi.fn(),
  },
  ApiError: class extends Error {
    constructor(public status: number, public message: string) {
      super(message);
      this.name = 'ApiError';
    }
  },
}));

const userEventInstance = userEvent.setup();

function makeStats(overrides: Record<string, unknown> = {}) {
  return {
    perimetre: 'global',
    total_documents: 12,
    documents_actifs: 10,
    documents_supprimes: 2,
    par_categorie: [
      { category_id: 'cat-1', nom: 'Facture', count: 7 },
      { category_id: null, nom: 'Sans catégorie', count: 3 },
    ],
    par_statut_validation: { pending: 5, validated: 4, rejected: 1 },
    par_statut_analyse: {
      pending: 1,
      processing: 0,
      completed: 6,
      partial: 1,
      failed: 0,
      sans_analyse: 2,
    },
    documents_sans_analyse: 2,
    taille_totale_octets: 2048 * 1024,
    documents_recents: [
      {
        id: 'doc-1',
        titre: 'Facture fournisseur',
        statut: 'actif',
        validation_status: 'validated',
        category_id: 'cat-1',
        date_creation: '2024-03-05T10:00:00Z',
      },
    ],
    activite_recente: [
      {
        event_id: 'evt-1',
        document_id: 'doc-1',
        document_version: 1,
        actor_id: 'ged-001',
        action: 'validated',
        field_name: null,
        previous_value: 'pending',
        new_value: 'validated',
        changes: null,
        outcome: 'success',
        provider: 'manual',
        model_id: null,
        analysis_outcome: null,
        confidence: null,
        suggestion_id: null,
        human_decision: null,
        extras: { resultat: 'validated' },
        date_creation: '2024-03-06T09:00:00Z',
      },
    ],
    uploads_par_mois: [
      { mois: '2024-03', count: 4 },
      { mois: '2024-02', count: 0 },
    ],
    ...overrides,
  };
}

function makeAuth(role: 'ADMIN' | 'GED_USER', permissions: string[]) {
  return {
    isAuthenticated: true,
    isLoading: false,
    token: 'token-test',
    user: {
      id: role === 'ADMIN' ? 'admin-123' : 'ged-001',
      nom: role === 'ADMIN' ? 'Admin' : 'User',
      prenom: role === 'ADMIN' ? 'Root' : 'GED',
      email: role === 'ADMIN' ? 'admin@example.com' : 'ged@example.com',
      role,
      date_creation: '2024-01-01T00:00:00Z',
    },
    permissions: permissions as never,
    hasPermission: (permission: string) => permissions.includes(permission),
    login: vi.fn(),
    logout: vi.fn(),
  };
}

function renderWithAuth(
  auth: ReturnType<typeof makeAuth>,
  element: React.ReactElement
) {
  return render(
    <AuthContext.Provider value={auth as never}>
      <MemoryRouter>{element}</MemoryRouter>
    </AuthContext.Provider>
  );
}

describe('Tableaux de bord Member 2', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('admin dashboard shows global stats including deleted documents', async () => {
    (apiClient.listUsers as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [],
      total: 7,
      page: 1,
      page_size: 1,
    });
    (apiClient.getDashboardStats as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeStats()
    );

    renderWithAuth(
      makeAuth('ADMIN', ['documents:read', 'users:read']),
      <AdminDashboard />
    );

    expect(await screen.findByText('Documents actifs')).toBeInTheDocument();
    expect(apiClient.getDashboardStats).toHaveBeenCalledTimes(1);

    // Cartes du haut : utilisateurs (liste) + documents (stats globales).
    expect(screen.getAllByText('Utilisateurs').length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText('7').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('12')).toBeInTheDocument();

    // Résumé global : supprimés uniquement visibles pour l'ADMIN.
    expect(screen.getByText('Documents supprimés')).toBeInTheDocument();
    expect(screen.getByText('2.0 Mo')).toBeInTheDocument();

    // Barres par catégorie / validation / analyse / uploads.
    expect(screen.getByText('Par catégorie')).toBeInTheDocument();
    expect(screen.getByText('Facture')).toBeInTheDocument();
    expect(screen.getByText('Sans catégorie')).toBeInTheDocument();
    expect(screen.getByText('Statut de validation')).toBeInTheDocument();
    expect(screen.getByText('Statut d’analyse')).toBeInTheDocument();
    expect(screen.getByText('Uploads par mois')).toBeInTheDocument();

    // Récents + activité réelle.
    expect(screen.getByText('Facture fournisseur')).toBeInTheDocument();
    expect(screen.getByText('Document validé')).toBeInTheDocument();
    expect(screen.getByText('2024-03')).toBeInTheDocument();
  });

  test('ged dashboard shows his own scope without deleted count', async () => {
    (apiClient.getDashboardStats as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeStats({
        perimetre: 'mes_documents',
        total_documents: 3,
        documents_actifs: 3,
        documents_supprimes: null,
      })
    );

    renderWithAuth(
      makeAuth('GED_USER', ['documents:read']),
      <GedUserDashboard />
    );

    expect(await screen.findByText('Mes documents en chiffres')).toBeInTheDocument();
    expect(screen.getByText('Documents actifs')).toBeInTheDocument();
    expect(screen.queryByText('Documents supprimés')).not.toBeInTheDocument();
    expect(screen.getByText('Mes documents')).toBeInTheDocument();
  });

  test('ged dashboard without documents:read does not fetch stats', async () => {
    renderWithAuth(makeAuth('GED_USER', []), <GedUserDashboard />);

    await waitFor(() => {
      expect(screen.getByText('Espace Documents')).toBeInTheDocument();
    });
    expect(apiClient.getDashboardStats).not.toHaveBeenCalled();
    expect(screen.queryByText('Mes documents en chiffres')).not.toBeInTheDocument();
  });

  test('stats error is shown and can be retried', async () => {
    (apiClient.listUsers as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [],
      total: 1,
      page: 1,
      page_size: 1,
    });
    (apiClient.getDashboardStats as ReturnType<typeof vi.fn>)
      .mockRejectedValueOnce(
        new ApiError(503, 'Statistiques indisponibles pour le moment.')
      )
      .mockResolvedValue(makeStats());

    renderWithAuth(
      makeAuth('ADMIN', ['documents:read']),
      <AdminDashboard />
    );

    expect(
      await screen.findByText('Statistiques indisponibles pour le moment.')
    ).toBeInTheDocument();

    await userEventInstance.click(
      screen.getByRole('button', { name: /^réessayer$/i })
    );

    expect(await screen.findByText('Documents actifs')).toBeInTheDocument();
    expect(apiClient.getDashboardStats).toHaveBeenCalledTimes(2);
  });
});
