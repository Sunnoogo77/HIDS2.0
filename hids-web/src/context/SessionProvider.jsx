import { useCallback, useEffect, useMemo, useState } from "react";
import { api, setUnauthorizedHandler } from "../lib/api";
import { SessionContext } from "./session";

export function SessionProvider({ children }) {
  const [user, setUser] = useState(null);
  const [ready, setReady] = useState(false);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    // L'ancienne interface y gardait le jeton, lisible par n'importe quel script.
    localStorage.removeItem("hids.token");
    setUnauthorizedHandler(() => { setUser(null); setExpired(true); });
    api.me().then(setUser, () => {}).finally(() => setReady(true));
  }, []);

  const signIn = useCallback(async (name, password) => {
    setUser(await api.signIn(name, password));
    setExpired(false);
  }, []);
  const signOut = useCallback(async () => {
    await api.signOut().catch(() => {});
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, ready, expired, signIn, signOut, isAdmin: !!user?.is_admin }),
    [user, ready, expired, signIn, signOut]);
  return <SessionContext value={value}>{children}</SessionContext>;
}
