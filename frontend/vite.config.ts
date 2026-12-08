import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    strictPort: true,
    proxy: {
      '/api': process.env.WATTREADY_API_PROXY_TARGET ?? 'http://127.0.0.1:8008',
    },
  },
})
