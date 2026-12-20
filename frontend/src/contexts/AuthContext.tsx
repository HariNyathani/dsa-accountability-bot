/* ──────────────────────────────────────────────────────────────────────────
   Auth Context — manages Discord OAuth session state across the app.

   • On mount, checks /auth/me to restore an existing session (cookie-based)
   • Provides login (redirect), logout, user data, and loading state
   • All components can useAuth() to conditionally render personalized content
   ────────────────────────────────────────────────────────────────────────── */

import { readJson } from "../services/read";
import {
  Fragment,
  createContext,
  useContext,
  useEffect,
  useState,
  useCallback,
  type ReactNode,
} from "react";

export interface AuthUser {
  id: string;
  username: string;
  profile_handle: string | null;
  avatar: string | null;
  avatar_url: string | null;
  discriminator: string;
  is_admin: boolean;
}

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  authenticated: boolean;
  isAdmin: boolean;
  login: () => void;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  user: null,
  loading: true,
  authenticated: false,
  isAdmin: false,
  login: () => {},
  logout: async () => {},
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);

  const [failed, setFailed] = useState(false);
  const [cycle, setCycle] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    readJson("/auth/me", { signal })
      .then(({ response, body }) => {
        if (signal.aborted) return;
        if (response.status === 401) setUser(null);
        else if (response.ok && body?.authenticated === true && body.user?.id) setUser(body.user);
        else throw new Error("Session verification failed");
      })
      .catch(() => { if (!signal.aborted) setFailed(true); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [cycle]);

  const login = useCallback(() => {
    // Redirect to backend auth route which redirects to Discord
    window.location.href = "/auth/login";
  }, []);

  const logout = useCallback(async () => {
    try {
      const response = await fetch("/auth/logout", {
        method: "POST",
        credentials: "include",
        redirect: "error",
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok || (await response.json())?.success !== true) throw new Error();
      setUser(null);
    } catch {
      window.alert("Sign out failed. Please retry before leaving this device.");
    }
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        authenticated: !!user,
        isAdmin: !!user?.is_admin,
        login,
        logout,
      }}
    >
      {loading ? <main role="status">Checking session…</main> : failed ? (
        <main role="alert">
          <p>We couldn’t verify your session. Please check your connection.</p>
          <button onClick={() => { setLoading(true); setFailed(false); setCycle(c => c + 1); }}>
            Retry session check
          </button>
        </main>
      ) : <Fragment key={user?.id ?? "guest"}>{children}</Fragment>}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
