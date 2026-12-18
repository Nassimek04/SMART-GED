import { render, screen, waitFor, vi } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import { UsersPage } from './UsersPage';
import { AuthProvider, useAuth, AuthContext } from '../context/AuthContext';
import { apiClient } from '../api/client';

// Mock the API client
vi.mock('../api/client', () => ({
  apiClient: {
    listUsers: vi.fn(),
    createUser: vi.fn(),
    updateUser: vi.fn(),
    activateUser: vi.fn(),
    deactivateUser: vi.fn(),
    resetUserPassword: vi.fn(),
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

// Setup mock admin user
const mockAdmin = {
  id: 'admin-123',
  nom: 'Admin',
  prenom: 'Test',
  email: 'admin@example.com',
  role: 'ADMIN',
  date_creation: '2024-01-01T00:00:00Z',
};

const createAuthContext = (overrides: Partial<{
  isAuthenticated: boolean;
  isLoading: boolean;
  user: { id: string; nom: string; prenom: string; email: string; role: 'ADMIN' | 'GED_USER'; date_creation: string } | null;
}>) => {
  const defaults = {
    isAuthenticated: true,
    isLoading: false,
    user: mockAdmin,
    login: vi.fn(),
    logout: vi.fn(),
  };
  return { ...defaults, ...overrides };
};

describe('UsersPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('should load users with pagination', async () => {
    // Mock listUsers response
    apiClient.listUsers.mockResolvedValue({
      items: [
        { id: 'user-1', nom: 'Test', prenom: 'User', email: 'user@example.com', role: 'GED_USER', date_creation: '2024-01-01T00:00:00Z' },
      ],
      total: 1,
      page: 1,
      page_size: 20,
    });

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Wait for loading and then data
    await waitFor(() => {
      const loadingElement = screen.getByText('Chargement...');
      const userRow = screen.getByText('Test User');
      expect(userRow).toBeInTheDocument();
      expect(loadingElement).not.toBeInTheDocument();
    });
  });

  test('should create a new user', async () => {
    // Mock createUser response
    apiClient.createUser.mockResolvedValue({
      id: 'user-456',
      nom: 'New',
      prenom: 'Admin',
      email: 'newadmin@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Open create modal and fill form
    const createButton = screen.getByRole('button', { name: /nouvel utilisateur/i });
    await userEventInstance.click(createButton);

    const nomInput = screen.getByLabelText(/nom/i);
    const prenomInput = screen.getByLabelText(/prénom/i);
    const emailInput = screen.getByLabelText(/email/i);
    const passwordInput = screen.getByLabelText(/mot de passe/i);
    const confirmPasswordInput = screen.getByLabelText(/confirmation mot de passe/i);

    await userEvent.type(nomInput, 'Test');
    await userEvent.type(prenomInput, 'User');
    await userEvent.type(emailInput, 'test@example.com');
    await userEvent.type(passwordInput, 'Password123!');
    await userEvent.type(confirmPasswordInput, 'Password123!');

    const submitButton = screen.getByRole('button', { name: /créer/i });
    await userEvent.click(submitButton);

    await waitFor(() => {
      expect(apiClient.createUser).toHaveBeenCalled();
    });
  });

  test('should edit an existing user', async () => {
    // Mock updateUser response
    apiClient.updateUser.mockResolvedValue({
      id: 'user-123',
      nom: 'Updated',
      prenom: 'Test',
      email: 'admin@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Open edit modal for first user
    await waitFor(() => {
      const editButton = screen.getByRole('button', { name: /modifier/i });
      expect(editButton).toBeInTheDocument();
    });

    const firstEditButton = screen.getByRole('button', { name: /modifier/i });
    await userEventInstance.click(firstEditButton);

    const editNomInput = screen.getByLabelText(/nom/);
    await userEvent.type(editNomInput, 'Modified');

    const submitButton = screen.getByRole('button', { name: /enregistrer/i });
    await userEvent.click(submitButton);

    await waitFor(() => {
      expect(apiClient.updateUser).toHaveBeenCalled();
    });
  });

  test('should activate a user', async () => {
    // Mock activateUser response
    apiClient.activateUser.mockResolvedValue(undefined);

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Wait for users to load
    await waitFor(() => {
      const activateButton = screen.getByRole('button', { name: /activer/i });
      expect(activateButton).toBeInTheDocument();
    });

    const firstActivateButton = screen.getByRole('button', { name: /activer/i });
    await userEventInstance.click(firstActivateButton);

    await waitFor(() => {
      expect(apiClient.activateUser).toHaveBeenCalled();
    });
  });

  test('should deactivate a user', async () => {
    // Mock deactivateUser response
    apiClient.deactivateUser.mockResolvedValue(undefined);

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Wait for users to load
    await waitFor(() => {
      const deactivateButton = screen.getByRole('button', { name: /désactiver/i });
      expect(deactivateButton).toBeInTheDocument();
    });

    const firstDeactivateButton = screen.getByRole('button', { name: /désactiver/i });
    await userEventInstance.click(firstDeactivateButton);

    await waitFor(() => {
      expect(apiClient.deactivateUser).toHaveBeenCalled();
    });
  });

  test('should reset user password', async () => {
    // Mock resetUserPassword response
    apiClient.resetUserPassword.mockResolvedValue(undefined);

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Wait for users to load
    await waitFor(() => {
      const resetButton = screen.getByRole('button', { name: /réinitialiser mot de passe/i });
      expect(resetButton).toBeInTheDocument();
    });

    const firstResetButton = screen.getByRole('button', { name: /réinitialiser mot de passe/i });
    await userEventInstance.click(firstResetButton);

    const resetNewPassword = screen.getByLabelText(/nouveau mot de passe/i);
    const resetConfirmPassword = screen.getByLabelText(/confirmation/i);

    await userEvent.type(resetNewPassword, 'NewPassword123!');
    await userEvent.type(resetConfirmPassword, 'NewPassword123!');

    const submitButton = screen.getByRole('button', { name: /réinitialiser/i });
    await userEvent.click(submitButton);

    await waitFor(() => {
      expect(apiClient.resetUserPassword).toHaveBeenCalled();
    });
  });

  test('should handle pagination page changes', async () => {
    // Mock listUsers for page 1 and page 2
    apiClient.listUsers
      .mockResolvedValueOnce({
        items: [
          { id: 'user-1', nom: 'User1', prenom: 'First', email: 'user1@example.com', role: 'GED_USER', date_creation: '2024-01-01T00:00:00Z' },
        ],
        total: 5,
        page: 1,
        page_size: 20,
      })
      .mockResolvedValueOnce({
        items: [
          { id: 'user-2', nom: 'User2', prenom: 'Second', email: 'user2@example.com', role: 'GED_USER', date_creation: '2024-01-01T00:00:00Z' },
        ],
        total: 5,
        page: 2,
        page_size: 20,
      });

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // Wait for first page
    await waitFor(() => {
      const userRows = screen.getAllByRole('row', { name: /User/ });
      expect(userRows.length).toBe(1);
    });

    // Change to page 2 (or next page)
    const nextButton = screen.getByRole('button', { name: /suivant/i });
    await userEventInstance.click(nextButton);

    // Wait for second page
    await waitFor(() => {
      const userRows = screen.getAllByRole('row', { name: /User/ });
      expect(userRows.length).toBe(1);
      expect(screen.getByText('User2')).toBeInTheDocument();
    });
  });

  test('should show loading state while loading users', async () => {
    // Mock slow loading - keep loading state
    apiClient.listUsers.mockImplementation(() => new Promise(() => {}));

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    const loadingRow = screen.getByText('Chargement...');
    expect(loadingRow).toBeInTheDocument();
  });

  test('should show empty state when no users', async () => {
    apiClient.listUsers.mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
    });

    render(
      <AuthContext.Provider value={createAuthContext()}>
        <BrowserRouter>
          <Routes>
            <Route path="/users" element={<UsersPage />} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    const emptyState = screen.getByText('Aucun utilisateur trouvé');
    expect(emptyState).toBeInTheDocument();
  });
});