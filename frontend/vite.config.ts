import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// The FastAPI backend owns the API and the legacy static assets. During
// development and preview we proxy both prefixes so the browser talks to a
// single origin, exactly like the built app does when served by FastAPI.
// Change this if the FastAPI backend runs somewhere else.
const backend = 'http://127.0.0.1:8000'

const proxy = {
  '/api': { target: backend, changeOrigin: false },
  '/static': { target: backend, changeOrigin: false }
}

export default defineConfig({
  plugins: [vue()],
  base: '/static/dist/',
  define: {
    // Lets the browser tell which build it is actually running (local time).
    __BUILD_STAMP__: JSON.stringify(new Date().toLocaleString('sv-SE').slice(5, 16))
  },
  build: {
    outDir: '../static/dist',
    emptyOutDir: true
  },
  server: { port: 5173, proxy },
  preview: { port: 4173, proxy }
})
