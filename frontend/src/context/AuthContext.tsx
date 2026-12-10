import React, { createContext, useContext, useEffect, useState } from 'react';
import { api, HealthInfo, UserProfile } from '../services/api';
import { MoneyUnitMode } from '../utils/format';

interface AuthContextValue {
  user: UserProfile | null;
  loading: boolean;
  health: HealthInfo | null;
  healthError: boolean;
  moneyUnit: MoneyUnitMode;
  setMoneyUnit: (u: MoneyUnitMode) => void;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
  hasPermission: (perm: string) => boolean;
  refreshHealth: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<UserProfile | null>(() => {
    const raw = localStorage.getItem('hi_user');
    return raw ? JSON.parse(raw) : null;
  });
  const [loading, setLoading] = useState<boolean>(true);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [healthError, setHealthError] = useState<boolean>(false);
  const [moneyUnit, setMoneyUnit] = useState<MoneyUnitMode>('wan');

  const refreshHealth = async (retries = 1) => {
    try {
      const res = await api.get<HealthInfo>('/health');
      setHealth(res.data);
      setHealthError(false);
    } catch {
      if (retries > 0) {
        setTimeout(() => refreshHealth(retries - 1), 2000);
        return;
      }
      setHealth(null);
      setHealthError(true);
    }
  };

  useEffect(() => {
    refreshHealth();
    const token = localStorage.getItem('hi_access_token');
    if (token) {
      api
        .get<UserProfile>('/api/v1/auth/me')
        .then((res) => {
          setUser(res.data);
          localStorage.setItem('hi_user', JSON.stringify(res.data));
        })
        .catch(() => {
          localStorage.removeItem('hi_access_token');
          localStorage.removeItem('hi_user');
          setUser(null);
        })
        .finally(() => setLoading(false));
    } else {
      setLoading(false);
    }
  }, []);

  const login = async (username: string, password: string) => {
    const res = await api.post('/api/v1/auth/login', { username, password });
    localStorage.setItem('hi_access_token', res.data.access_token);
    localStorage.setItem('hi_user', JSON.stringify(res.data.user));
    setUser(res.data.user);
  };

  const logout = () => {
    localStorage.removeItem('hi_access_token');
    localStorage.removeItem('hi_user');
    setUser(null);
  };

  const hasPermission = (perm: string) => {
    if (!user) return false;
    return user.permissions.includes(perm);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        health,
        healthError,
        moneyUnit,
        setMoneyUnit,
        login,
        logout,
        hasPermission,
        refreshHealth,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider');
  return ctx;
}
