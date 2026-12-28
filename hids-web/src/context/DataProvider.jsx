import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../lib/api";
import { useLoad } from "../lib/hooks";
import { PLURAL } from "../lib/labels";
import { DataContext } from "./data";
import { useToast } from "./toast";

const REFRESH = 10_000;

/** Un serveur sans agents n'a pas cette route : on montre alors la seule machine locale. */
const loadHosts = () => api.hosts().catch((e) => { if (e.status === 404) return null; throw e; });

export function DataProvider({ children }) {
  const [host, setHost] = useState("");
  const toast = useToast();

  const load = useCallback(async () => {
    const scope = { host_id: host };
    const [files, folders, ips, health, alerts, hosts] = await Promise.all([
      api.list("files", { ...scope, limit: 10000 }), api.list("folders", { ...scope, limit: 10000 }),
      api.list("ips", { limit: 10000 }), api.health(), api.events({ ...scope, alerts: true, limit: 20 }), loadHosts(),
    ]);
    const tag = (kind, list) => list.map((item) => ({ ...item, kind, key: `${kind}${item.id}` }));
    return {
      paths: [...tag("file", files), ...tag("folder", folders)], ips: tag("ip", ips),
      health, alerts: alerts.items, hosts, scope: host,
    };
  }, [host]);
  const { data, error, reload } = useLoad(load, REFRESH);
  const catalog = useLoad(api.catalog).data;

  // Prévient des alertes arrivées depuis le dernier passage, pas de celles déjà là à l'ouverture.
  const seen = useRef(null);
  useEffect(() => {
    if (!data) return;
    const ids = new Set(data.alerts.map((e) => e.id));
    if (seen.current?.scope === data.scope) {
      const fresh = data.alerts.filter((e) => !seen.current.ids.has(e.id) && e.time > seen.current.time);
      const target = fresh[0]?.target;
      if (fresh.length) {
        toast({
          tone: "bad", title: fresh.length > 1 ? `${fresh.length} nouvelles alertes` : "Nouvelle alerte", text: fresh[0].message,
          to: fresh.length === 1 && target?.path ? `/surveillance/${PLURAL[target.kind]}/${target.id}` : "/journal?alerts=true",
        });
      }
    }
    seen.current = { scope: data.scope, ids, time: data.alerts[0]?.time || "" };
  }, [data, toast]);

  const value = useMemo(() => ({
    ...(data || { paths: [], ips: [], health: null, alerts: [], hosts: null }),
    // Après un changement de machine, l'ancienne liste ne doit pas passer pour la nouvelle.
    loaded: data?.scope === host, error, reload, catalog: catalog || [], host, setHost,
  }), [data, error, reload, catalog, host]);
  return <DataContext value={value}>{children}</DataContext>;
}
