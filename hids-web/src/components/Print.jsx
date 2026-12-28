const RIDGES = 8;

/**
 * Dessine une empreinte SHA-256 comme une empreinte digitale : ses 32 octets
 * placent les coupures des huit crêtes. Deux hash égaux donnent le même dessin.
 */
export default function Print({ hash, size = 64, className = "" }) {
  const label = hash ? `Empreinte ${hash.slice(0, 8)}` : "Aucune empreinte";
  return (
    <svg className={`print ${className}`} width={size} height={size * 1.2} viewBox="0 0 100 120" role="img" aria-label={label}>
      {hash ? ridges(hash) : <ellipse cx="50" cy="60" rx="43" ry="54" pathLength="100" strokeDasharray="2.500 2.500" />}
    </svg>
  );
}

function ridges(hash) {
  const byte = (i) => (parseInt(hash.slice(i * 2, i * 2 + 2), 16) || 0) / 255;
  return Array.from({ length: RIDGES }, (_, i) => {
    const t = i / (RIDGES - 1);
    const long = 10 + byte(i * 4) * 38, gap = 6 + byte(i * 4 + 1) * 8, short = 10 + byte(i * 4 + 2) * 25;
    return (
      <ellipse
        key={i} cx="50" cy={68 - 8 * t} rx={4 + 40 * t} ry={7 + 48 * t} pathLength="100"
        strokeDasharray={`${long} ${gap} ${short} ${100 - long - gap - short}`} strokeDashoffset={byte(i * 4 + 3) * 100}
      />
    );
  });
}
