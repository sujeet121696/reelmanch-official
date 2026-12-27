import { readFileSync } from 'node:fs'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The app's name lives in the manifest. As a VITE_ variable, index.html and src/brand.js can use it.
const manifest = new URL('./public/manifest.webmanifest', import.meta.url)
process.env.VITE_APP_NAME = JSON.parse(readFileSync(manifest, 'utf8')).name

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // Only used for `npm run dev` — proxies API calls to the FastAPI backend
    // (reelmanch serve --port 8787) so the two dev servers can talk without
    // CORS friction. In production, `reelmanch serve` serves the built app
    // from the same origin as the API, so this proxy doesn't apply.
    proxy: {
      '/api': 'http://127.0.0.1:8787',
    },
  },
})
