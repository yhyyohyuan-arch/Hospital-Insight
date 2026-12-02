import axios from 'axios';

export const api = axios.create({
  baseURL: '',
  timeout: 30000,
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('hi_access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (resp) => resp,
  (err) => {
    if (err.response?.status === 401 && !window.location.pathname.includes('/login')) {
      localStorage.removeItem('hi_access_token');
      localStorage.removeItem('hi_user');
      window.location.href = '/login';
    }
    return Promise.reject(err);
  }
);

export interface UserProfile {
  id: number;
  username: string;
  full_name: string;
  role: string;
  role_label: string;
  department_id: number | null;
  department_name: string | null;
  permissions: string[];
  is_active: boolean;
}

export interface HealthInfo {
  status: string;
  app: string;
  version: string;
  hospital_name: string;
  database_dialect: string;
  database_connected: boolean;
  recommendations_enabled: boolean;
  tracelens_connected: boolean;
}
