import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

export default defineConfig({
  // Stamped into the bundle at build time and shown in the sidebar. Exists to
  // answer, at a glance, "is this window actually running the latest build?" —
  // UI changes only take effect after the window reloads, and without a visible
  // marker there is no way to tell a fix that didn't work from a fix that was
  // never loaded. Both of those look identical, and guessing between them wastes
  // real time.
  define: {
    __BUILD_ID__: JSON.stringify(
      new Date().toLocaleString('en-CA', { hour12: false })
        .replace(/[/,]/g, '').replace(' ', ' ').slice(5),
    ),
  },
  // Relative base so built assets work from any subdirectory the server hosts
  // them from (e.g. /_ui/index.html → ./assets/... resolves correctly).
  base: './',
  plugins: [
    react(),
    tailwindcss(),
  ],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  server: {
    port: 5173,
    proxy: {
      // All /api/* calls go to the Python backend
      '/api': {
        target: 'http://localhost:8765',
        changeOrigin: true,
      },
      // Static data files (models_discovered.json, my_favorites.json, etc.)
      '/models_discovered.json': { target: 'http://localhost:8765', changeOrigin: true },
      '/my_favorites.json':      { target: 'http://localhost:8765', changeOrigin: true },
      '/run_log.json':           { target: 'http://localhost:8765', changeOrigin: true },
      '/sync_result.json':       { target: 'http://localhost:8765', changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
})
