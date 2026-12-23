import process from 'node:process'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const backend = `http://localhost:${process.env.APP_PORT || 8000}`

export default defineConfig({
  plugins: [react()],
  base: './', // Home Assistant serves the app under a path of its own
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: backend,
      },
      '/health': {
        target: backend,
      },
    },
  },
  build: {
    outDir: '../frontend-dist',
    emptyOutDir: true,
  },
})
