import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

// Precache exactly the hashed JS, CSS, fonts and stadium art Vite emitted.
const shell = {
  name: 'krikbuzz-offline-shell',
  apply: 'build',
  closeBundle() {
    const worker = resolve('dist/sw.js')
    const assets = readdirSync(resolve('dist/assets')).map(file => '/assets/' + file)
    const source = readFileSync(resolve('public/sw.js'), 'utf8')
    writeFileSync(worker, source.replace('/* BUILD_ASSETS */', JSON.stringify(assets).slice(1, -1)))
  },
}

export default defineConfig({
  plugins: [react(), tailwindcss(), shell],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/ws': { target: 'http://127.0.0.1:8000', ws: true },
    },
  },
})
