/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

const API = process.env.VITE_API_URL ?? 'http://localhost:8000'

// Production builds get a strict Content-Security-Policy. The dev server is left without it
// because React Fast Refresh injects an inline script. In production, the web server should
// also send this as an HTTP header.
function cspForBuild(): Plugin {
  return {
    name: 'csp-for-build',
    apply: 'build',
    transformIndexHtml: (html) =>
      html.replace(
        '<head>',
        `<head>\n    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self'; ` +
          `connect-src 'self' ${API}; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'" />`,
      ),
  }
}

export default defineConfig({
  plugins: [react(), cspForBuild()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
  },
})
