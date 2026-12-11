import React, { createContext, useContext, useCallback, useEffect } from 'react';
import { apiFetch } from '@/api/client';
import { useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/api/hooks';
import { GUEST_MODE_EVENT, GUEST_MODE_KEY, updateRememberedLoginIfEnabled } from '@/lib/auth-storage';

export interface AuthUser {
  username: string;
  display_name?: string;
  email?: string;
  role: 'user' | 'admin';
  authenticated: boolean;
}

interface AuthContextType {
  user: AuthUser | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refetch: () => void;
}

const AuthContext = createContext<AuthContextType | null>(null);

export const AuthProvider = ({ children }: { children: React.ReactNode }) => {
  const qc = useQueryClient();
  const { data, isLoading, refetch } = useAuth();

  const user = data?.authenticated ? (data as AuthUser) : null;

  useEffect(() => {
    if (user?.username) updateRememberedLoginIfEnabled(user.username);
  }, [user?.username]);

  const login = useCallback(async (username: string, password: string) => {
    await apiFetch('/api/auth/login', {
      method: 'POST',
      body: { username, password },
    });
    window.sessionStorage.removeItem(GUEST_MODE_KEY);
    window.dispatchEvent(new Event(GUEST_MODE_EVENT));
    qc.removeQueries({ predicate: query => query.queryKey[0] !== 'auth' });
    await qc.invalidateQueries({ queryKey: ['auth'] });
  }, [qc]);

  const logout = useCallback(async () => {
    await apiFetch('/api/auth/logout', { method: 'POST' });
    await qc.cancelQueries();
    qc.setQueryData(['auth', 'me'], { authenticated: false });
    qc.removeQueries({ predicate: query => query.queryKey[0] !== 'auth' });
    qc.getMutationCache().clear();
  }, [qc]);

  return (
    <AuthContext.Provider value={{ user, loading: isLoading, login, logout, refetch }}>
      {children}
    </AuthContext.Provider>
  );
};

export const useAuthContext = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuthContext must be used within AuthProvider');
  return ctx;
};

