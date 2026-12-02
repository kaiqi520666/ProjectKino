import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [vue(), tailwindcss()],
  resolve: {
    alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) },
    dedupe: ['vue'],
  },
  optimizeDeps: { include: ['vue', 'reka-ui', '@xyflow/vue', 'x-sender'] },
  server: {
    port: 5173,
    proxy: {
      '/api/': { target: 'http://127.0.0.1:8000', changeOrigin: true },
      '/v1/': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
})
