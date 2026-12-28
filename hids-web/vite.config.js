import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const API = process.env.HIDS_API || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  cacheDir: '.vite',
  // La CSP n'autorise pas les polices en `data:`.
  build: { assetsInlineLimit: 0 },
  server: {
    port: 5173,
    strictPort: true,
    // Même origine qu'en production : le cookie de session l'exige.
    proxy: { '/api': API, '/ws': { target: API, ws: true } },
  },
})
