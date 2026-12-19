import { render, screen, waitFor } from '@testing-library/react';
import { BrowserRouter, MemoryRouter, Routes, Route } from 'react-router-dom';
import { ProtectedRoute } from './ProtectedRoute';
import { AuthProvider, useAuth, AuthContext } from '../context/AuthContext';
import { ReactNode } from 'react';

// Create different auth contexts for different test scenarios
const createAuthContext = (overrides: Partial<{
  isAuthenticated: boolean;
  isLoading: boolean;
  user: { id: string; nom: string; prenom: string; email: string; role: 'ADMIN' | 'GED_USER'; date_creation: string } | null;
}>) => {
  const defaults = {
    isAuthenticated: false,
    isLoading: false,
    user: null,
    login: vi.fn(),
    logout: vi.fn(),
  };
  return { ...defaults, ...overrides };
};

// Test component that uses useAuth
function TestComponent() {
  const { isAuthenticated, isLoading, user } = useAuth();
  return (
    <div>
      <span data-testid="auth-loading">{isLoading ? 'loading' : 'not-loading'}</span>
      <span data-testid="authenticated">{isAuthenticated ? 'yes' : 'no'}</span>
      <span data-testid="user-role">{user?.role || 'none'}</span>
    </div>
  );
}

// Test wrapper with routes
function createTestApp({ authState, allowedRoles = ['ADMIN'] }: {
  authState: ReturnType<typeof createAuthContext>;
  allowedRoles?: ('ADMIN' | 'GED_USER')[];
}) {
  return (
    <AuthContext.Provider value={authState}>
      <BrowserRouter>
        <Routes>
          <Route path="/test" element={
            <ProtectedRoute allowedRoles={allowedRoles}>
              <TestComponent />
            </ProtectedRoute>
          } />
          <Route path="/unauthorized" element={<div data-testid="unauthorized">Unauthorized</div>} />
        </Routes>
      </BrowserRouter>
    </AuthContext.Provider>
  );
}

describe('ProtectedRoute', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  test('shows loading state when isLoading is true', () => {
    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: true,
        isAuthenticated: false,
        user: null,
      })}>
        <MemoryRouter initialEntries={['/test']}>
          <Routes>
            <Route path="/login" element={<div data-testid="login">Login</div>} />
            <Route path="/unauthorized" element={<div data-testid="unauthorized">Unauthorized</div>} />
            <Route path="/*" element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <TestComponent />
              </ProtectedRoute>
            } />
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    );

    // Indicateur de chargement visible
    expect(screen.getByRole('status', { name: 'Chargement en cours' })).toBeInTheDocument();
    expect(screen.getByText("Vérification de l'authentification...")).toBeInTheDocument();
    // Children absents pendant le chargement
    expect(screen.queryByTestId('authenticated')).not.toBeInTheDocument();
    expect(screen.queryByTestId('user-role')).not.toBeInTheDocument();
    // Pas de redirection prématurée
    expect(screen.queryByTestId('login')).not.toBeInTheDocument();
    expect(screen.queryByTestId('unauthorized')).not.toBeInTheDocument();
  });

  test('shows not authenticated when not logged in', () => {
    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: false,
        isAuthenticated: false,
        user: null,
      })}>
        <BrowserRouter>
          <Routes>
            {/* Route /login requise : sans elle, <Navigate to="/login"> match
                path="/*" → reboucle indéfiniment (bug préexistant qui faisait
                planter le worker vitest, Sprint 2). */}
            <Route path="/login" element={<TestComponent />} />
            <Route path="/*" element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <TestComponent />
              </ProtectedRoute>
            } />
          </Routes>
        </BrowserRouter>
    </AuthContext.Provider>
    );

    expect(screen.getByTestId('authenticated').textContent).toBe('no');
  });

  test('allows access for ADMIN role', () => {
    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: false,
        isAuthenticated: true,
        user: {
          id: 'admin-123',
          nom: 'Admin',
          prenom: 'Test',
          email: 'admin@example.com',
          role: 'ADMIN',
          date_creation: '2024-01-01T00:00:00Z',
        },
      })}>
        <BrowserRouter>
          <Routes>
            <Route path="/*" element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <TestComponent />
              </ProtectedRoute>
            } />
          </Routes>
        </BrowserRouter>
    </AuthContext.Provider>
    );

    expect(screen.getByTestId('authenticated').textContent).toBe('yes');
    expect(screen.getByTestId('user-role').textContent).toBe('ADMIN');
  });

  test('allows access for GED_USER when allowed', () => {
    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: false,
        isAuthenticated: true,
        user: {
          id: 'user-123',
          nom: 'User',
          prenom: 'GED',
          email: 'ged@example.com',
          role: 'GED_USER',
          date_creation: '2024-01-01T00:00:00Z',
        },
      })}>
        <BrowserRouter>
          <Routes>
            <Route path="/*" element={
              <ProtectedRoute allowedRoles={['GED_USER']}>
                <TestComponent />
              </ProtectedRoute>
            } />
          </Routes>
        </BrowserRouter>
    </AuthContext.Provider>
    );

    expect(screen.getByTestId('authenticated').textContent).toBe('yes');
    expect(screen.getByTestId('user-role').textContent).toBe('GED_USER');
  });

  test('redirects to unauthorized when role not allowed', () => {
    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: false,
        isAuthenticated: true,
        user: {
          id: 'user-123',
          nom: 'User',
          prenom: 'GED',
          email: 'ged@example.com',
          role: 'GED_USER',
          date_creation: '2024-01-01T00:00:00Z',
        },
      })}>
        <BrowserRouter>
          <Routes>
            <Route path="/*" element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <TestComponent />
              </ProtectedRoute>
            } />
            <Route path="/unauthorized" element={<div data-testid="unauthorized">Unauthorized</div>} />
          </Routes>
        </BrowserRouter>
      </AuthContext.Provider>
    );

    // The ProtectedRoute should redirect to /unauthorized
    expect(screen.getByTestId('unauthorized')).toBeInTheDocument();
  });

  test('shows loading when isLoading is true even for authenticated user', () => {
    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: true,
        isAuthenticated: true,
        user: {
          id: 'admin-123',
          nom: 'Admin',
          prenom: 'Test',
          email: 'admin@example.com',
          role: 'ADMIN',
          date_creation: '2024-01-01T00:00:00Z',
        },
      })}>
        <MemoryRouter initialEntries={['/test']}>
          <Routes>
            <Route path="/login" element={<div data-testid="login">Login</div>} />
            <Route path="/unauthorized" element={<div data-testid="unauthorized">Unauthorized</div>} />
            <Route path="/*" element={
              <ProtectedRoute allowedRoles={['ADMIN']}>
                <TestComponent />
              </ProtectedRoute>
            } />
          </Routes>
        </MemoryRouter>
    </AuthContext.Provider>
    );

    // Indicateur de chargement visible
    expect(screen.getByRole('status', { name: 'Chargement en cours' })).toBeInTheDocument();
    expect(screen.getByText("Vérification de l'authentification...")).toBeInTheDocument();
    // Children absents même pour un utilisateur authentifié
    expect(screen.queryByTestId('authenticated')).not.toBeInTheDocument();
    expect(screen.queryByTestId('user-role')).not.toBeInTheDocument();
    // Pas de redirection prématurée
    expect(screen.queryByTestId('login')).not.toBeInTheDocument();
    expect(screen.queryByTestId('unauthorized')).not.toBeInTheDocument();
  });

  // -------------------------------------------------------------------------
  // Permission requise (Sprint 2)
  // -------------------------------------------------------------------------
  test('renders children when requiredPermission is granted', () => {
    const authState = {
      isAuthenticated: true,
      isLoading: false,
      user: {
        id: 'admin-123',
        nom: 'Admin',
        prenom: 'Test',
        email: 'admin@example.com',
        role: 'ADMIN' as const,
        date_creation: '2024-01-01T00:00:00Z',
      },
      permissions: ['categories:read', 'categories:write'] as const,
      hasPermission: (permission: string) =>
        ['categories:read', 'categories:write'].includes(permission),
      login: vi.fn(),
      logout: vi.fn(),
    };

    render(
      <AuthContext.Provider value={authState}>
        <MemoryRouter initialEntries={['/test']}>
          <Routes>
            <Route
              path="/test"
              element={
                <ProtectedRoute
                  allowedRoles={['ADMIN']}
                  requiredPermission="categories:write"
                >
                  <TestComponent />
                </ProtectedRoute>
              }
            />
            <Route path="/login" element={<div data-testid="login">Login</div>} />
            <Route path="/unauthorized" element={<div data-testid="unauthorized">Unauthorized</div>} />
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    );

    expect(screen.getByTestId('authenticated').textContent).toBe('yes');
    expect(screen.getByTestId('user-role').textContent).toBe('ADMIN');
  });

  test('redirects to unauthorized when requiredPermission is missing', () => {
    const authState = {
      isAuthenticated: true,
      isLoading: false,
      user: {
        id: 'user-123',
        nom: 'User',
        prenom: 'GED',
        email: 'ged@example.com',
        role: 'GED_USER' as const,
        date_creation: '2024-01-01T00:00:00Z',
      },
      permissions: ['categories:read'] as const,
      hasPermission: (permission: string) => permission === 'categories:read',
      login: vi.fn(),
      logout: vi.fn(),
    };

    render(
      <AuthContext.Provider value={authState}>
        <MemoryRouter initialEntries={['/test']}>
          <Routes>
            <Route
              path="/test"
              element={
                <ProtectedRoute
                  allowedRoles={['ADMIN', 'GED_USER']}
                  requiredPermission="categories:write"
                >
                  <TestComponent />
                </ProtectedRoute>
              }
            />
            <Route path="/login" element={<div data-testid="login">Login</div>} />
            <Route path="/unauthorized" element={<div data-testid="unauthorized">Unauthorized</div>} />
          </Routes>
        </MemoryRouter>
      </AuthContext.Provider>
    );

    expect(screen.getByTestId('unauthorized')).toBeInTheDocument();
    expect(screen.queryByTestId('authenticated')).not.toBeInTheDocument();
  });
});