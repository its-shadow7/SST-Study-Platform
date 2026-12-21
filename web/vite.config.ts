/// <reference types="vitest" />
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'path';
import tailwindcss from 'tailwindcss';
import autoprefixer from 'autoprefixer';

// https://vitejs.dev/config/
export default defineConfig({
  envDir: path.resolve(__dirname, '..'),
  plugins: [react()],
  css: {
    postcss: {
      plugins: [
        tailwindcss(),
        autoprefixer(),
      ],
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true
      }
    }
  },
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      '@sst/lecture-bridge': path.resolve(__dirname, '../packages/lecture-bridge/index.ts')
    }
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          const normalized = id.replace(/\\/g, '/');
          if (
            normalized.includes('vite/preload-helper') ||
            normalized.includes('commonjsHelpers') ||
            normalized.includes('/node_modules/react/') ||
            normalized.includes('/node_modules/react-dom/') ||
            normalized.includes('/node_modules/scheduler/') ||
            normalized.includes('/node_modules/react-router')
          ) {
            return 'vendor-react';
          }
          if (
            normalized.includes('/node_modules/react-syntax-highlighter/') ||
            normalized.includes('/node_modules/refractor/') ||
            normalized.includes('/node_modules/prismjs/')
          ) {
            return 'vendor-syntax';
          }
          if (normalized.includes('/node_modules/katex/')) {
            return 'vendor-katex';
          }
          if (
            normalized.includes('/node_modules/react-markdown/') ||
            normalized.includes('/node_modules/remark-') ||
            normalized.includes('/node_modules/rehype-') ||
            normalized.includes('/node_modules/unified/') ||
            normalized.includes('/node_modules/micromark')
          ) {
            return 'vendor-markdown';
          }
        }
      }
    }
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    exclude: ['**/node_modules/**', '**/dist/**', '**/e2e/**'],
  }
});
