import { defineConfig } from 'vite'

export default defineConfig({
  root: 'studio',
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8765',
        changeOrigin: true,
        configure(proxy) {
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
