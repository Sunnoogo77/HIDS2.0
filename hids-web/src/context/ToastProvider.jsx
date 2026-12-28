import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { Check, ShieldAlert, X } from "lucide-react";
import { ToastContext } from "./toast";

let next = 0;

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const close = useCallback((id) => setToasts((all) => all.filter((t) => t.id !== id)), []);
  const push = useCallback((toast) => {
    const id = ++next;
    setToasts((all) => [...all.slice(-3), { id, ...toast }]);
    setTimeout(close, toast.tone === "bad" ? 10000 : 4500, id);
  }, [close]);

  return (
    <ToastContext value={push}>
      {children}
      <div className="toasts" role="status">
        {toasts.map((t) => {
          const Icon = t.tone === "bad" ? ShieldAlert : Check;
          return (
            <div key={t.id} className={`toast ${t.tone || "good"}`}>
              <Icon size={18} />
              <div>
                <strong>{t.title}</strong>
                {t.text && <p>{t.text}</p>}
                {t.to && <Link to={t.to} onClick={() => close(t.id)}>Examiner</Link>}
              </div>
              <button className="ghost icon" aria-label="Fermer" onClick={() => close(t.id)}><X size={16} /></button>
            </div>
          );
        })}
      </div>
    </ToastContext>
  );
}
