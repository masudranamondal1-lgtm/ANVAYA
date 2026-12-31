import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';

// The built interface is served by service/server.py, so all addresses are relative to it.
export default defineConfig({
  plugins: [svelte({ onwarn: (w, next) => { if (!/_deprecated$/.test(w.code)) next(w); } })],
  build: { target: 'es2022', chunkSizeWarningLimit: 900 },
});
