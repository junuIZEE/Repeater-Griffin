import path from 'path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  // dev mode: forward API calls to the Python server (scripts/web_dashboard.py)
  server: { proxy: { '/api': 'http://127.0.0.1:8765' } },
})
