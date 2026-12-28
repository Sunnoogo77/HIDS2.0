import { useCallback, useEffect, useRef, useState } from "react";

/** Charge `load` (à mémoriser avec useCallback), puis de nouveau toutes les `every` ms. */
export function useLoad(load, every = 0) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const latest = useRef(0);

  const reload = useCallback(async () => {
    const turn = ++latest.current;
    try {
      const data = await load();
      if (turn === latest.current) setState({ data, error: null, loading: false });
    } catch (error) {
      if (turn === latest.current) setState((s) => ({ ...s, error, loading: false }));
    }
  }, [load]);

  useEffect(() => {
    const counter = latest;
    reload();
    const timer = every && setInterval(() => { if (!document.hidden) reload(); }, every);
    return () => { counter.current++; clearInterval(timer); };
  }, [reload, every]);

  return { ...state, reload };
}

/** Action déclenchée par un bouton : une seule à la fois, erreur affichable. */
export function useAction(fn) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const run = async (...args) => {
    setBusy(true);
    setError(null);
    try {
      return await fn(...args);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return { run, busy, error };
}

export function useTitle(title) {
  useEffect(() => { document.title = `${title} · HIDS`; }, [title]);
}
