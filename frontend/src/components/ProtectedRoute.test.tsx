import { render, screen, waitFor } from '@testing-library/react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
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
    const authState = createAuthContext({
      isLoading: true,
      isAuthenticated: false,
      user: null,
    });

    render(
      <AuthContext.Provider value={createAuthContext({
        isLoading: true,
        isAuthenticated: false,
        user: null,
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

    expect(screen.getByTestId('auth-loading').textContent).toBe('loading');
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

    expect(screen.getByTestId('auth-loading').textContent).toBe('loading');
  });
});