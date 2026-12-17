// Who is signed in. Local dev: pick a demo worker (X-Dev-Worker header). Deployed: Cognito phone + PIN
// (to be wired; the API client already sends a bearer token when setAuthToken is called).
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { api, getDevWorker, setDevWorker } from "./api/client";
import type { Me } from "./api/types";

export const DEV_WORKERS = [
  { id: "dev-anm-sunita", hi: "सिस्टर सुनीता · ANM", en: "Sister Sunita · ANM" },
  { id: "dev-mo-mehta", hi: "डॉ. मेहता · MO", en: "Dr Mehta · MO" },
];

interface AuthState {
  me: Me | null;
  loading: boolean;
  error: string | null;
  signIn: (workerId: string) => Promise<Me>;
  signOut: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState<boolean>(!!getDevWorker());
  const [error, setError] = useState<string | null>(null);

  const signIn = useCallback(async (workerId: string) => {
    setDevWorker(workerId);
    setLoading(true);
    setError(null);
    try {
      const m = await api.me();
      setMe(m);
      return m;
    } catch (e) {
      setDevWorker(null);
      setMe(null);
      setError((e as Error).message);
      throw e;
    } finally {
      setLoading(false);
    }
  }, []);

  const signOut = useCallback(() => {
    setDevWorker(null);
    setMe(null);
  }, []);

  useEffect(() => {
    const saved = getDevWorker();
    if (saved) signIn(saved).catch(() => {});
  }, [signIn]);

  return <AuthContext.Provider value={{ me, loading, error, signIn, signOut }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const a = useContext(AuthContext);
  if (!a) throw new Error("useAuth outside AuthProvider");
  return a;
}

/** Sends signed-out users to the sign-in screen. */
export function RequireAuth({ children, role }: { children: ReactNode; role?: "MO" }) {
  const { me, loading } = useAuth();
  const where = useLocation();
  if (loading) return null;
  if (!me) return <Navigate to="/" replace state={{ from: where.pathname }} />;
  if (role && me.worker.role !== role) return <Navigate to="/find" replace />;
  return <>{children}</>;
}
