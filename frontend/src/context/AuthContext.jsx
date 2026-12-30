import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import { isSupabaseConfigured, supabase } from "../lib/supabase";

const AuthContext = createContext(null);

function formatAuthError(error) {
  if (!error) return "Authentication failed. Please try again.";
  const msg = typeof error === "string" ? error : error.message || String(error);

  if (/invalid login credentials/i.test(msg)) {
    return "Invalid email or password. Please check your credentials and try again.";
  }
  if (/email not confirmed/i.test(msg)) {
    return "Please confirm your email address using the link we sent before signing in.";
  }
  if (/user already registered/i.test(msg)) {
    return "An account with this email already exists. Try signing in instead.";
  }
  if (/password.*at least/i.test(msg)) {
    return msg;
  }
  if (/jwt expired|token.*expired|session.*expired/i.test(msg)) {
    return "Your session has expired. Please sign in again.";
  }
  return msg;
}

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null);
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const [authError, setAuthError] = useState(null);
  const [notice, setNotice] = useState(null);

  useEffect(() => {
    if (!supabase || !isSupabaseConfigured) {
      setLoading(false);
      setAuthError(
        "Supabase is not configured. Set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY in your .env file."
      );
      return;
    }

    let active = true;

    const initSession = async () => {
      try {
        const { data, error } = await supabase.auth.getSession();
        if (!active) return;

        if (error) {
          console.warn("[Auth] Failed to restore session:", error.message);
          setSession(null);
          setUser(null);
          setAuthError(formatAuthError(error));
        } else {
          setSession(data.session ?? null);
          setUser(data.session?.user ?? null);
        }
      } catch (err) {
        if (!active) return;
        console.warn("[Auth] Unexpected session restore error:", err);
        setAuthError(formatAuthError(err));
      } finally {
        if (active) setLoading(false);
      }
    };

    void initSession();

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!active) return;
      setSession(nextSession ?? null);
      setUser(nextSession?.user ?? null);
      setLoading(false);

      if (event === "SIGNED_IN") {
        setAuthError(null);
        setNotice(null);
      } else if (event === "SIGNED_OUT") {
        setSession(null);
        setUser(null);
      }
    });

    return () => {
      active = false;
      subscription?.unsubscribe();
    };
  }, []);

  const clearAuthError = useCallback(() => setAuthError(null), []);
  const clearNotice = useCallback(() => setNotice(null), []);

  const signInWithEmail = useCallback(async (email, password) => {
    if (!supabase) {
      const msg = "Supabase client is not configured.";
      setAuthError(msg);
      return { error: msg };
    }
    setAuthError(null);
    setNotice(null);
    const { data, error } = await supabase.auth.signInWithPassword({
      email: email.trim(),
      password,
    });
    if (error) {
      const msg = formatAuthError(error);
      setAuthError(msg);
      return { error: msg };
    }
    setSession(data.session ?? null);
    setUser(data.user ?? data.session?.user ?? null);
    return { data, error: null };
  }, []);

  const signUpWithEmail = useCallback(async (email, password) => {
    if (!supabase) {
      const msg = "Supabase client is not configured.";
      setAuthError(msg);
      return { error: msg };
    }
    setAuthError(null);
    setNotice(null);
    const { data, error } = await supabase.auth.signUp({
      email: email.trim(),
      password,
      options: {
        emailRedirectTo: window.location.origin,
      },
    });
    if (error) {
      const msg = formatAuthError(error);
      setAuthError(msg);
      return { error: msg };
    }
    if (!data.session) {
      setNotice(
        "Account created! Check your email to verify your address, then sign in."
      );
    } else {
      setSession(data.session);
      setUser(data.user ?? data.session.user ?? null);
    }
    return { data, error: null };
  }, []);

  const signInWithGoogle = useCallback(async () => {
    if (!supabase) {
      const msg = "Supabase client is not configured.";
      setAuthError(msg);
      return { error: msg };
    }
    setAuthError(null);
    setNotice(null);
    const { data, error } = await supabase.auth.signInWithOAuth({
      provider: "google",
      options: {
        redirectTo: window.location.origin,
      },
    });
    if (error) {
      const msg = formatAuthError(error);
      setAuthError(msg);
      return { error: msg };
    }
    return { data, error: null };
  }, []);

  const signOut = useCallback(async () => {
    if (!supabase) return;
    setAuthError(null);
    setNotice(null);
    const { error } = await supabase.auth.signOut();
    if (error) {
      console.warn("[Auth] Sign out error:", error.message);
    }
    setSession(null);
    setUser(null);
  }, []);

  const handleSessionExpired = useCallback(async (message) => {
    setAuthError(message || "Your session has expired. Please sign in again.");
    setNotice(null);
    if (supabase) {
      await supabase.auth.signOut().catch(() => {});
    }
    setSession(null);
    setUser(null);
  }, []);

  const getAccessToken = useCallback(async () => {
    if (!supabase) return null;
    const { data, error } = await supabase.auth.getSession();
    if (error || !data.session) {
      return null;
    }
    return data.session.access_token || null;
  }, []);

  const value = useMemo(
    () => ({
      session,
      user,
      accessToken: session?.access_token ?? null,
      loading,
      authError,
      notice,
      isAuthenticated: Boolean(user && session),
      isSupabaseConfigured,
      signInWithEmail,
      signUpWithEmail,
      signInWithGoogle,
      signOut,
      getAccessToken,
      handleSessionExpired,
      clearAuthError,
      clearNotice,
    }),
    [
      session,
      user,
      loading,
      authError,
      notice,
      signInWithEmail,
      signUpWithEmail,
      signInWithGoogle,
      signOut,
      getAccessToken,
      handleSessionExpired,
      clearAuthError,
      clearNotice,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return ctx;
}
