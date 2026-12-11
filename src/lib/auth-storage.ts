import { safeGetLocalStorage, safeSetLocalStorage } from './storage';

export const REMEMBERED_LOGIN_KEY = 'spoortracker-remembered-login';
export const GUEST_MODE_KEY = 'spoortracker-guest-mode';
export const GUEST_MODE_EVENT = 'spoortracker:guest-mode-changed';

export const getRememberedLogin = () => {
  return safeGetLocalStorage(REMEMBERED_LOGIN_KEY) || '';
};

export const updateRememberedLoginIfEnabled = (login: string) => {
  if (typeof window === 'undefined') return;
  const current = getRememberedLogin();
  if (!current) return;
  safeSetLocalStorage(REMEMBERED_LOGIN_KEY, login);
};
