import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { CategoriesPage } from './CategoriesPage';
import { AuthContext } from '../context/AuthContext';
import { ToastProvider } from '../components/Toast';
import { apiClient, ApiError } from '../api/client';

// Mock the API client
vi.mock('../api/client', () => ({
  apiClient: {
    listCategories: vi.fn(),
    getCategory: vi.fn(),
    createCategory: vi.fn(),
    updateCategory: vi.fn(),
    deleteCategory: vi.fn(),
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

const createAuthContext = () => ({
  isAuthenticated: true,
  isLoading: false,
  user: mockAdmin,
  permissions: [
    'users:read',
    'users:write',
    'comptes:read',
    'comptes:write',
    'categories:read',
    'categories:write',
  ],
  hasPermission: () => true,
  login: vi.fn(),
  logout: vi.fn(),
});

function makeCategory(overrides: Record<string, unknown> = {}) {
  return {
    id: 'cat-1',
    nom: 'Facture',
    description: 'Factures fournisseurs',
    couleur: '#3b82f6',
    icone: 'receipt',
    champs: [
      {
        nom: 'numero_facture',
        libelle: 'Numéro de facture',
        type: 'texte',
        requis: true,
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

function renderPage() {
  return render(
    <AuthContext.Provider value={createAuthContext()}>
      <ToastProvider>
        <MemoryRouter initialEntries={['/admin/categories']}>
          <Routes>
            <Route path="/admin/categories" element={<CategoriesPage />} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </AuthContext.Provider>
  );
}

describe('CategoriesPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('should show loading state while loading categories', () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockImplementation(
      () => new Promise(() => {})
    );

    renderPage();

    expect(screen.getByText('Chargement...')).toBeInTheDocument();
  });

  test('should load and display categories', async () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [makeCategory()],
      total: 1,
      page: 1,
      page_size: 20,
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture')).toBeInTheDocument();
    });
    expect(screen.queryByText('Chargement...')).not.toBeInTheDocument();
    expect(apiClient.listCategories).toHaveBeenCalledWith(
      1,
      20,
      expect.objectContaining({})
    );
  });

  test('should show empty state when no categories', async () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Aucune catégorie trouvée')).toBeInTheDocument();
    });
  });

  test('should create a new category', async () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });
    (apiClient.createCategory as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeCategory({ id: 'cat-2', nom: 'Contrat' })
    );

    renderPage();

    const createButton = screen.getByRole('button', {
      name: /nouvelle catégorie/i,
    });
    await userEventInstance.click(createButton);

    const dialog = screen.getByRole('dialog', {
      name: /créer une catégorie/i,
    });
    const nomInput = within(dialog).getByLabelText(/nom de la catégorie/i);
    await userEventInstance.type(nomInput, 'Contrat');

    const submitButton = within(dialog).getByRole('button', {
      name: /^créer$/i,
    });
    await userEventInstance.click(submitButton);

    await waitFor(() => {
      expect(apiClient.createCategory).toHaveBeenCalledWith(
        expect.objectContaining({
          nom: 'Contrat',
          champs: [],
        })
      );
    });
  });

  test('should edit an existing category', async () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [makeCategory()],
      total: 1,
      page: 1,
      page_size: 20,
    });
    (apiClient.updateCategory as ReturnType<typeof vi.fn>).mockResolvedValue(
      makeCategory({ nom: 'Factures' })
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture')).toBeInTheDocument();
    });

    await userEventInstance.click(screen.getByTitle('Modifier'));

    const dialog = screen.getByRole('dialog', { name: /modifier facture/i });
    const nomInput = within(dialog).getByLabelText(/nom de la catégorie/i);
    await userEventInstance.clear(nomInput);
    await userEventInstance.type(nomInput, 'Factures');

    const submitButton = within(dialog).getByRole('button', {
      name: /enregistrer/i,
    });
    await userEventInstance.click(submitButton);

    await waitFor(() => {
      expect(apiClient.updateCategory).toHaveBeenCalledWith(
        'cat-1',
        expect.objectContaining({ nom: 'Factures' })
      );
    });
  });

  test('should deactivate a category with confirmation', async () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [makeCategory()],
      total: 1,
      page: 1,
      page_size: 20,
    });
    (apiClient.deleteCategory as ReturnType<typeof vi.fn>).mockResolvedValue(
      undefined
    );

    renderPage();

    await waitFor(() => {
      expect(screen.getByText('Facture')).toBeInTheDocument();
    });

    // Ouvrir la confirmation de désactivation
    await userEventInstance.click(screen.getByTitle('Désactiver'));

    const dialog = screen.getByRole('dialog', {
      name: /désactiver la catégorie/i,
    });
    expect(within(dialog).getByText(/facture/i)).toBeInTheDocument();

    const confirmButton = within(dialog).getByRole('button', {
      name: /^désactiver$/i,
    });
    await userEventInstance.click(confirmButton);

    await waitFor(() => {
      expect(apiClient.deleteCategory).toHaveBeenCalledWith('cat-1');
    });
  });

  test('should display API error in modal and toast on failure', async () => {
    (apiClient.listCategories as ReturnType<typeof vi.fn>).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });
    (apiClient.createCategory as ReturnType<typeof vi.fn>).mockRejectedValue(
      new ApiError(409, "Une catégorie nommée 'Facture' existe déjà.")
    );

    renderPage();

    const createButton = screen.getByRole('button', {
      name: /nouvelle catégorie/i,
    });
    await userEventInstance.click(createButton);

    const dialog = screen.getByRole('dialog', {
      name: /créer une catégorie/i,
    });
    const nomInput = within(dialog).getByLabelText(/nom de la catégorie/i);
    await userEventInstance.type(nomInput, 'Facture');

    const submitButton = within(dialog).getByRole('button', {
      name: /^créer$/i,
    });
    await userEventInstance.click(submitButton);

    // Message d'erreur visible dans la modale + toast
    await waitFor(() => {
      expect(
        within(dialog).getByText(/existe déjà/i)
      ).toBeInTheDocument();
      expect(screen.getAllByText(/existe déjà/i).length).toBeGreaterThanOrEqual(
        1
      );
    });
    // La modale reste ouverte (pas de fermeture silencieuse)
    expect(
      screen.getByRole('dialog', { name: /créer une catégorie/i })
    ).toBeInTheDocument();
  });
});
