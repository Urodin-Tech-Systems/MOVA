"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from "react";
import type { ReactNode } from "react";

import {
  SessionRequestError,
  fetchSession,
  logout as logoutRequest,
} from "@/lib/auth-client";
import type {
  ContextSelectors,
  SessionErrorKind,
  SessionState,
} from "@/lib/auth-client";

export type SessionStatus = "loading" | "authenticated" | "anonymous" | "error";

export interface SessionContextValue {
  status: SessionStatus;
  session: SessionState | null;
  /** Classification of the most recent failure, when one is present. */
  errorKind: SessionErrorKind | null;
  /** Current server-verified context selection (memory only; never persisted). */
  selectors: ContextSelectors;
  /** Incremented on every accepted context switch; consumers key by this. */
  contextEpoch: number;
  isSwitching: boolean;
  refresh: () => Promise<void>;
  selectContext: (selectors: ContextSelectors) => Promise<boolean>;
  applySession: (session: SessionState) => void;
  logout: () => Promise<void>;
}

const SessionContext = createContext<SessionContextValue | null>(null);

function errorKindOf(err: unknown): SessionErrorKind {
  return err instanceof SessionRequestError ? err.kind : "unexpected";
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<SessionStatus>("loading");
  const [session, setSession] = useState<SessionState | null>(null);
  const [errorKind, setErrorKind] = useState<SessionErrorKind | null>(null);
  const [selectors, setSelectors] = useState<ContextSelectors>({});
  const [contextEpoch, setContextEpoch] = useState(0);
  const [isSwitching, setIsSwitching] = useState(false);

  const sessionRef = useRef<SessionState | null>(null);
  const selectorsRef = useRef<ContextSelectors>({});
  const requestSeqRef = useRef(0);
  const inFlightRef = useRef<Promise<void> | null>(null);
  const startedRef = useRef(false);

  const applyPayload = useCallback((payload: SessionState) => {
    sessionRef.current = payload;
    setSession(payload);
    setErrorKind(null);
    if (payload.authenticated) {
      setStatus("authenticated");
    } else {
      // Explicit unauthenticated payload: the session is gone or expired.
      sessionRef.current = null;
      setSession(null);
      setStatus("anonymous");
    }
  }, []);

  const applyError = useCallback((kind: SessionErrorKind) => {
    if (kind === "unauthenticated") {
      // Explicit 401: clear authentication state (session expired/invalid).
      sessionRef.current = null;
      setSession(null);
      setStatus("anonymous");
      setErrorKind(null);
      return;
    }
    setErrorKind(kind);
    if (sessionRef.current?.authenticated) {
      // 403 (authorization denial) and recoverable failures keep the valid
      // session; a 403 is never treated as session expiry.
      setStatus("authenticated");
    } else {
      setStatus("error");
    }
  }, []);

  const load = useCallback(
    (nextSelectors: ContextSelectors) => {
      const seq = ++requestSeqRef.current;
      const promise = (async () => {
        try {
          const payload = await fetchSession(nextSelectors);
          if (seq !== requestSeqRef.current) return; // superseded by a newer request
          applyPayload(payload);
        } catch (err) {
          if (seq !== requestSeqRef.current) return;
          applyError(errorKindOf(err));
        }
      })();
      inFlightRef.current = promise;
      return promise;
    },
    [applyError, applyPayload],
  );

  // Fetch the session exactly once during initial resolution.
  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    void load(selectorsRef.current);
  }, [load]);

  const refresh = useCallback(async () => {
    await load(selectorsRef.current);
  }, [load]);

  const applySession = useCallback(
    (payload: SessionState) => {
      requestSeqRef.current += 1; // invalidate any in-flight bootstrap result
      applyPayload(payload);
    },
    [applyPayload],
  );

  const selectContext = useCallback(
    async (next: ContextSelectors): Promise<boolean> => {
      const current = sessionRef.current;
      if (!current?.authenticated) return false;

      // Selectors are only ever accepted from server-supplied memberships.
      // This is a presentation guard; the backend remains authoritative.
      const available = current.available_tenants ?? [];
      const tenantId = next.tenantId ?? current.active_tenant?.id ?? null;
      const tenant = available.find((item) => item.id === tenantId) ?? null;
      if (tenantId && !tenant) return false;
      if (next.organizationId && tenant) {
        const allowed = tenant.organizations.some((org) => org.id === next.organizationId);
        if (!allowed) return false;
      }

      const nextSelectors: ContextSelectors = {
        tenantId: tenantId ?? undefined,
        organizationId: next.organizationId ?? undefined,
      };
      selectorsRef.current = nextSelectors;
      setSelectors(nextSelectors);
      setContextEpoch((epoch) => epoch + 1);
      setIsSwitching(true);
      // Invalidate previous-context data immediately: drop the active
      // tenant/organization/permissions until the server revalidates.
      const cleared: SessionState = {
        ...current,
        active_tenant: null,
        active_organization: null,
        permissions: [],
      };
      sessionRef.current = cleared;
      setSession(cleared);
      try {
        await load(nextSelectors);
        return true;
      } finally {
        setIsSwitching(false);
      }
    },
    [load],
  );

  const logout = useCallback(async () => {
    try {
      await logoutRequest();
    } catch (err) {
      if (errorKindOf(err) !== "unauthenticated") {
        // Recoverable logout failure: keep the authenticated state visible.
        setErrorKind(errorKindOf(err));
        return;
      }
      // Already unauthenticated server-side: fall through and clear locally.
    }
    requestSeqRef.current += 1;
    sessionRef.current = null;
    selectorsRef.current = {};
    setSession(null);
    setSelectors({});
    setErrorKind(null);
    setContextEpoch((epoch) => epoch + 1);
    setStatus("anonymous");
  }, []);

  const value: SessionContextValue = {
    status,
    session,
    errorKind,
    selectors,
    contextEpoch,
    isSwitching,
    refresh,
    selectContext,
    applySession,
    logout,
  };

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (value === null) {
    throw new Error("useSession must be used within a SessionProvider");
  }
  return value;
}
