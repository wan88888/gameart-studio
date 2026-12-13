import tailwindcss from '@tailwindcss/vite'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'

export default defineConfig({
  root: 'studio',
  plugins: [
    tailwindcss(),
    {
      name: 'studio-offline-api-docs',
      generateBundle() {
        for (const name of ['swagger-ui.css', 'swagger-ui-bundle.js', 'LICENSE', 'NOTICE']) {
          this.emitFile({
            type: 'asset',
            fileName: 'api-docs/' + name,
            source: readFileSync('node_modules/swagger-ui-dist/' + name),
          })
        }
      },
    },
  ],
  server: {
    proxy: {
      '^/(docs$|openapi.json$|api-docs/)': { target: 'http://127.0.0.1:8765', changeOrigin: true },
      '/api': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: true,
        ws: true,
        configure(proxy) {
          proxy.on('proxyReqWs', (req, incoming) => {
            if (incoming.headers.origin === 'http://' + incoming.headers.host) {
              req.setHeader('origin', 'http://127.0.0.1:8765')
            }
          })
          proxy.on('proxyReq', (req, incoming) => {
            if (incoming.headers.origin === 'http://' + incoming.headers.host) {
              req.setHeader('origin', 'http://127.0.0.1:8765')
            }
          })
        },
      },
    },
  },
})
