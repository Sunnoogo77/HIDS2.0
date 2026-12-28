import { useEffect, useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import Print from "../components/Print";
import { Field, Problem } from "../components/ui";
import { useSession } from "../context/session";
import { useAction, useTitle } from "../lib/hooks";
import { sha256 } from "../lib/sha256";

const GENUINE = sha256("PermitRootLogin no");

export default function Login() {
  useTitle("Connexion");
  const { signIn, expired } = useSession();
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const { run, busy, error } = useAction(() => signIn(name, password));

  // L'affiche explique l'outil : la même ligne, à un mot près, change toute l'empreinte.
  const [altered, setAltered] = useState(false);
  useEffect(() => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = setInterval(() => setAltered((a) => !a), 3200);
    return () => clearInterval(timer);
  }, []);
  const line = `PermitRootLogin ${altered ? "yes" : "no"}`;

  return (
    <div className="login">
      <section className={altered ? "poster altered" : "poster"} aria-hidden="true">
        <strong>HIDS</strong>
        <div className="disc"><Print hash={altered ? sha256(line) : GENUINE} size={300} /></div>
        <div><code>PermitRootLogin <mark>{altered ? "yes" : "no"}</mark></code>
          <p>{altered ? "Un mot a changé, l'empreinte aussi." : "Chaque fichier a son empreinte."}</p></div>
      </section>
      <main>
        <form className="stack" onSubmit={(e) => { e.preventDefault(); run(); }}>
          <h1>Connexion</h1>
          {expired && !error && <div className="note"><p>Votre session a expiré, reconnectez-vous.</p></div>}
          <Field label="Nom d'utilisateur"><input autoFocus autoComplete="username" value={name} onChange={(e) => setName(e.target.value)} /></Field>
          <Field label="Mot de passe">
            <div className="reveal">
              <input type={visible ? "text" : "password"} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
              <button type="button" className="ghost icon" aria-label={visible ? "Masquer le mot de passe" : "Afficher le mot de passe"} onClick={() => setVisible(!visible)}>
                {visible ? <EyeOff size={18} /> : <Eye size={18} />}</button>
            </div>
          </Field>
          {error && <Problem error={error} />}
          <button className="primary" disabled={busy || !name || !password}>{busy ? "Connexion…" : "Se connecter"}</button>
          <small>Premier démarrage ? Le compte administrateur se crée dans un terminal du serveur, avec la commande <code>create-admin</code>.</small>
        </form>
      </main>
    </div>
  );
}
