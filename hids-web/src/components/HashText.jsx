/** Empreinte en clair ; les caractères qui diffèrent de `against` ressortent. */
export default function HashText({ hash, against }) {
  if (!hash) return <span className="hash muted">aucune</span>;
  return (
    <code className="hash">
      {hash.match(/.{1,8}/g).map((group, g) => (
        <span key={g}>
          {[...group].map((c, i) => (against && against[g * 8 + i] !== c ? <mark key={i}>{c}</mark> : c))}
        </span>
      ))}
    </code>
  );
}
