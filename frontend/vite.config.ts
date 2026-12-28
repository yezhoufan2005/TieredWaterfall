import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const apiTarget = process.env.TW_API_TARGET || 'http://127.0.0.1:8000'
const webPort = Number(process.env.TW_WEB_PORT || 5173)

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: webPort,
    strictPort: true,
    proxy: { '/api': apiTarget },
  },
  build: {
    rollupOptions: {
      output: { manualChunks: { react: ['react', 'react-dom/client'] } },
    },
  },
})
