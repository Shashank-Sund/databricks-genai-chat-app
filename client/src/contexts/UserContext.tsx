import { createContext, useContext, useEffect, useState, ReactNode } from 'react';

export interface Me {
  email: string;
  is_steward: boolean;
}

interface UserContextValue {
  me: Me | null;
  loading: boolean;
}

const UserContext = createContext<UserContextValue | undefined>(undefined);

export function useUser() {
  const ctx = useContext(UserContext);
  if (!ctx) throw new Error('useUser must be used inside UserProvider');
  return ctx;
}

export function UserProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    fetch('/api/me', { credentials: 'include' })
      .then((r) => (r.ok ? r.json() : Promise.reject(r.status)))
      .then((data) => setMe(data))
      .catch(() => setMe({ email: 'anonymous', is_steward: false }))
      .finally(() => setLoading(false));
  }, []);

  return <UserContext.Provider value={{ me, loading }}>{children}</UserContext.Provider>;
}
