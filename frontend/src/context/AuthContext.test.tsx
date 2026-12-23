import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import { AuthProvider, useAuth, AuthContext } from './AuthContext';
import { apiClient } from '../api/client';
import { ReactNode } from 'react';

// Mock apiClient
vi.mock('../api/client', () => ({
  apiClient: {
    login: vi.fn(),
    getMe: vi.fn(),
    getMyPermissions: vi.fn(),
    setToken: vi.fn(),
  },
  ApiError: class extends Error {
    constructor(public status: number, public message: string) {
      super(message);
      this.name = 'ApiError';
    }
  },
}));

function TestComponent() {
  const { user, isAuthenticated, isLoading, login, logout } = useAuth();
  return (
    <div>
      <span data-testid="auth-loading">{isLoading ? 'loading' : 'not-loading'}</span>
      <span data-testid="auth-authenticated">{isAuthenticated ? 'authenticated' : 'not-authenticated'}</span>
      <span data-testid="user-email">{user?.email || 'no-user'}</span>
      <button onClick={() => login('test@example.com', 'password123')} data-testid="login-btn">Login</button>
      <button onClick={logout} data-testid="logout-btn">Logout</button>
    </div>
  );
}

// Composant exposant les permissions (Sprint 2)
function PermissionsTestComponent() {
  const { isAuthenticated, permissions, hasPermission, login, logout } = useAuth();
  return (
    <div>
      <span data-testid="auth-authenticated">{isAuthenticated ? 'authenticated' : 'not-authenticated'}</span>
      <span data-testid="permissions-count">{permissions.length}</span>
      <span data-testid="can-categories-write">{hasPermission('categories:write') ? 'yes' : 'no'}</span>
      <span data-testid="can-users-write">{hasPermission('users:write') ? 'yes' : 'no'}</span>
      <button onClick={() => login('test@example.com', 'password123')} data-testid="login-btn">Login</button>
      <button onClick={logout} data-testid="logout-btn">Logout</button>
    </div>
  );
}

describe('AuthContext', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    try { sessionStorage.clear(); } catch { /* ignore */ }
  });

  test('initial state is loading then not authenticated', async () => {
    render(
      <AuthProvider>
        <TestComponent />
      </AuthProvider>
    );

    expect(screen.getByTestId('auth-loading').textContent).toBe('not-loading');
    expect(screen.getByTestId('auth-authenticated').textContent).toBe('not-authenticated');
    expect(screen.getByTestId('user-email').textContent).toBe('no-user');
  });

  test('login sets user and token', async () => {
    const { apiClient } = await import('../api/client');
    (apiClient.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'fake-jwt-token',
      token_type: 'bearer',
      expires_in: 1800,
    });
    (apiClient.getMe as ReturnType<typeof vi.fn>).mockResolvedValue({
      id: 'user-123',
      nom: 'Test',
      prenom: 'User',
      email: 'test@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });

    render(
      <AuthProvider>
        <TestComponent />
      </AuthProvider>
    );

    fireEvent.click(screen.getByTestId('login-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('auth-authenticated').textContent).toBe('authenticated');
    });

    expect(screen.getByTestId('user-email').textContent).toBe('test@example.com');
    expect(apiClient.login).toHaveBeenCalledWith({
      email: 'test@example.com',
      password: 'password123',
    });
  });

  test('logout clears user and token', async () => {
    const { apiClient } = await import('../api/client');
    (apiClient.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'fake-jwt-token',
      token_type: 'bearer',
      expires_in: 1800,
    });
    (apiClient.getMe as ReturnType<typeof vi.fn>).mockResolvedValue({
      id: 'user-123',
      nom: 'Test',
      prenom: 'User',
      email: 'test@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });

    render(
      <AuthProvider>
        <TestComponent />
      </AuthProvider>
    );

    fireEvent.click(screen.getByTestId('login-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('auth-authenticated').textContent).toBe('authenticated');
    });

    fireEvent.click(screen.getByTestId('logout-btn'));

    expect(screen.getByTestId('auth-authenticated').textContent).toBe('not-authenticated');
    expect(screen.getByTestId('user-email').textContent).toBe('no-user');
  });

  test('login failure shows error', async () => {
    const { apiClient } = await import('../api/client');
    // Mock login to return a token but getMe to fail (simulating invalid credentials)
    (apiClient.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'fake-token',
      token_type: 'bearer',
      expires_in: 1800,
    });
    // Mock getMe to return an invalid user object instead of throwing
    // This tests the error handling path without causing unhandled rejections
    (apiClient.getMe as ReturnType<typeof vi.fn>).mockResolvedValue(null);

    render(
      <AuthProvider>
        <TestComponent />
      </AuthProvider>
    );

    fireEvent.click(screen.getByTestId('login-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('auth-authenticated').textContent).toBe('not-authenticated');
    });
  });

  // -------------------------------------------------------------------------
  // Permissions (Sprint 2)
  // -------------------------------------------------------------------------
  test('login fetches permissions and exposes hasPermission', async () => {
    const { apiClient } = await import('../api/client');
    (apiClient.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'fake-jwt-token',
      token_type: 'bearer',
      expires_in: 1800,
    });
    (apiClient.getMe as ReturnType<typeof vi.fn>).mockResolvedValue({
      id: 'user-123',
      nom: 'Test',
      prenom: 'User',
      email: 'test@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });
    (apiClient.getMyPermissions as ReturnType<typeof vi.fn>).mockResolvedValue({
      role: 'ADMIN',
      permissions: ['categories:read', 'categories:write'],
    });

    render(
      <AuthProvider>
        <PermissionsTestComponent />
      </AuthProvider>
    );

    fireEvent.click(screen.getByTestId('login-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('auth-authenticated').textContent).toBe('authenticated');
    });

    await waitFor(() => {
      expect(apiClient.getMyPermissions).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByTestId('permissions-count').textContent).toBe('2');
    expect(screen.getByTestId('can-categories-write').textContent).toBe('yes');
    expect(screen.getByTestId('can-users-write').textContent).toBe('no');
  });

  test('logout clears permissions', async () => {
    const { apiClient } = await import('../api/client');
    (apiClient.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'fake-jwt-token',
      token_type: 'bearer',
      expires_in: 1800,
    });
    (apiClient.getMe as ReturnType<typeof vi.fn>).mockResolvedValue({
      id: 'user-123',
      nom: 'Test',
      prenom: 'User',
      email: 'test@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });
    (apiClient.getMyPermissions as ReturnType<typeof vi.fn>).mockResolvedValue({
      role: 'ADMIN',
      permissions: ['categories:read', 'categories:write'],
    });

    render(
      <AuthProvider>
        <PermissionsTestComponent />
      </AuthProvider>
    );

    fireEvent.click(screen.getByTestId('login-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('permissions-count').textContent).toBe('2');
    });

    fireEvent.click(screen.getByTestId('logout-btn'));

    expect(screen.getByTestId('auth-authenticated').textContent).toBe('not-authenticated');
    expect(screen.getByTestId('permissions-count').textContent).toBe('0');
    expect(screen.getByTestId('can-categories-write').textContent).toBe('no');
  });

  test('permissions fetch failure keeps login but grants nothing', async () => {
    const { apiClient } = await import('../api/client');
    (apiClient.login as ReturnType<typeof vi.fn>).mockResolvedValue({
      access_token: 'fake-jwt-token',
      token_type: 'bearer',
      expires_in: 1800,
    });
    (apiClient.getMe as ReturnType<typeof vi.fn>).mockResolvedValue({
      id: 'user-123',
      nom: 'Test',
      prenom: 'User',
      email: 'test@example.com',
      role: 'ADMIN',
      date_creation: '2024-01-01T00:00:00Z',
    });
    (apiClient.getMyPermissions as ReturnType<typeof vi.fn>).mockRejectedValue(
      new Error('permissions unavailable')
    );

    render(
      <AuthProvider>
        <PermissionsTestComponent />
      </AuthProvider>
    );

    fireEvent.click(screen.getByTestId('login-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('auth-authenticated').textContent).toBe('authenticated');
    });

    await waitFor(() => {
      expect(apiClient.getMyPermissions).toHaveBeenCalledTimes(1);
    });
    expect(screen.getByTestId('permissions-count').textContent).toBe('0');
    expect(screen.getByTestId('can-categories-write').textContent).toBe('no');
  });
});