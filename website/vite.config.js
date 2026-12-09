import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'url';

const repoRoot = fileURLToPath(new URL('..', import.meta.url));

export default defineConfig({
  plugins: [react()],
  // brand/ lives beside this project: let it use this project's React
  // and let the dev server read it.
  resolve: { dedupe: ['react', 'react-dom'] },
  server: { port: 5174, fs: { allow: [repoRoot] } },
  build: { outDir: 'dist', sourcemap: false },
  base: './',
});
