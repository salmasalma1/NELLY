import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
export default defineConfig({
  plugins: [react()],
  resolve: {
    dedupe: ['react', 'react-dom'],
  },
  server: {
    port: 5173,
    strictPort: true, // main.js loads exactly this address in development
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
  },
  base: './',
});
