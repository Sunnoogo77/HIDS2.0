# Interface web de HIDS

React et Vite, sans bibliothèque de composants ni de graphiques. En production, l'API sert le résultat de `npm run build`.

```bash
npm ci
npm run dev     # http://localhost:5173 ; HIDS_API=http://… pour viser une autre API
npm test        # hash, catalogue, export CSV, scénarios
npm run lint
```

- `components/Print.jsx` dessine un hash comme une empreinte digitale. Deux hash égaux donnent le même dessin.
- `context/DataProvider.jsx` relit l'état toutes les 10 secondes et annonce les nouvelles alertes.
- `lib/scenarios.js` contient les attaques de la page « Comprendre » : du texte comparé, rien n'est exécuté.
- `styles.css` : bleu pour ce qui fait foi, rouge pour ce qui a été altéré. Les thèmes clair et sombre partagent ses variables.

La session tient dans un cookie `HttpOnly`. L'interface et l'API doivent donc avoir la même origine ; Vite s'en charge en développement.
