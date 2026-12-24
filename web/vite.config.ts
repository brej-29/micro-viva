import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The built app ships inside the Python package, so `pip install` needs no Node.
export default defineConfig({
  plugins: [react()],
  build: { outDir: '../src/microviva/static', emptyOutDir: true },
  server: { proxy: { '/api': 'http://127.0.0.1:8765' } },
})
