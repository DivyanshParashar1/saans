// Who is signed in. Local dev (VITE_AUTH=dev, or no Cognito client id): pick a demo worker, sent as the
// X-Dev-Worker header. Deployed: Cognito phone + PIN (src/api/cognito.ts); the ID token is kept in memory and
// sessionStorage and sent as a bearer token. A 401 from the API (token expired) signs the user out.
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { api, getDevWorker, setAuthToken, setDevWorker, setUnauthorizedHandler } from "./api/client";
import { AUTH_MODE, clearSession, loadSession, saveSession, signInWithPin } from "./api/cognito";
import { openDrafts } from "./drafts";
import { expiredSession, installIdleLock } from "./idle";
import type { Me } from "./api/types";

export const DEV_WORKERS = [
  { id: "dev-anm-sunita", hi: "सिस्टर सुनीता · ANM", en: "Sister Sunita · ANM" },
  { id: "dev-mo-mehta", hi: "डॉ. मेहता · MO", en: "Dr Mehta · MO" },
];

interface AuthState {
  me: Me | null;
  loading: boolean;
  error: string | null;
  /** True when a saved session ran out; the sign-in screen says so. */
  expired: boolean;
  /** Local demo: sign in as a demo worker. */
  signIn: (workerId: string) => Promise<Me>;
  /** Deployed: phone + 4-digit PIN. */
  signInPin: (phone: string, pin: string) => Promise<Me>;
  signOut: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [saved] = useState(() => (AUTH_MODE === "cognito" ? loadSession() : null));
  const [loading, setLoading] = useState<boolean>(AUTH_MODE === "cognito" ? !!saved : !!getDevWorker());

  const forget = useCallback(() => {
    setDevWorker(null);
    setAuthToken(null);
    clearSession();
    void openDrafts();
    window.speechSynthesis?.cancel();
    setMe(null);
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const m = await api.me();
      await openDrafts(["MO","DOCTOR"].includes(m.worker.role) ? undefined : m.worker.workerId);
      setMe(m);
      return m;
    } catch (e) {
      forget();
      setError((e as Error).message);
      throw e;
    } finally {
      setLoading(false);
    }
  }, [forget]);

  const signIn = useCallback(
    async (workerId: string) => {
      setDevWorker(workerId);
      return load();
    },
    [load],
  );

  const signInPin = useCallback(
    async (phone: string, pin: string) => {
      setExpired(false);
      setError(null);
      const t = await signInWithPin(phone, pin);
      setAuthToken(t.idToken);
      const m = await load();
      saveSession(t);
      return m;
    },
    [load],
  );

  const signOut = useCallback(() => {
    forget();
    setExpired(false);
  }, [forget]);

  useEffect(() => {
    if (me) return installIdleLock(() => { forget(); setExpired(true); });
  }, [me, forget]);

  useEffect(() => {
    if (AUTH_MODE === "cognito") {
      setUnauthorizedHandler(() => {
        forget();
        setExpired(true);
      });
      if (saved && expiredSession()) {
        forget(); setExpired(true); setLoading(false);
      } else if (saved) {
        setAuthToken(saved.idToken);
        load().catch(() => {});
      }
      return () => setUnauthorizedHandler(null);
    }
    const dev = getDevWorker();
    if (dev) signIn(dev).catch(() => {});
    // runs once on load
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <AuthContext.Provider value={{ me, loading, error, expired, signIn, signInPin, signOut }}>{children}</AuthContext.Provider>
  );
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
  if (role && !["MO","DOCTOR"].includes(me.worker.role)) return <Navigate to="/find" replace />;
  if (!role && ["MO","DOCTOR"].includes(me.worker.role)) return <Navigate to="/board" replace />;
  return <>{children}</>;
}
