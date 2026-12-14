/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 *
 * BSD 3-Clause License
 */

import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';
import { treatAsCommonjs } from 'vite-plugin-treat-umd-as-commonjs';

/**
 * The web report, as one script and one stylesheet in `agent_ready/static`,
 * which the Python package ships and its local server serves: the same way
 * datalayer-core builds the page of `datalayer sign in`.
 */
export default defineConfig({
  plugins: [
    react(),
    treatAsCommonjs(),
    {
      name: 'raw-css-as-string',
      enforce: 'pre',
      async resolveId(source, importer) {
        if (source.endsWith('.raw.css') && !source.includes('?raw')) {
          const resolved = await this.resolve(source + '?raw', importer, {
            skipSelf: true,
          });
          if (resolved) return resolved.id;
        }
        return null;
      },
    },
    {
      name: 'fix-text-query',
      enforce: 'pre',
      async resolveId(source, importer) {
        if (source.includes('?text')) {
          const fixed = source.replace('?text', '?raw');
          const resolved = await this.resolve(fixed, importer, {
            skipSelf: true,
          });
          return resolved ? resolved.id : fixed;
        }
        return null;
      },
    },
  ],
  define: {
    global: 'globalThis',
    __webpack_public_path__: '""',
  },
  assetsInclude: ['**/*.raw.css'],
  build: {
    outDir: 'agent_ready/static',
    emptyOutDir: true,
    cssCodeSplit: false,
    sourcemap: false,
    commonjsOptions: {
      transformMixedEsModules: true,
    },
    lib: {
      entry: 'src/report.tsx',
      name: 'AgentReadyReport',
      formats: ['iife'],
      fileName: () => 'report.agent-ready.js',
      cssFileName: 'agent-ready',
    },
    rollupOptions: {
      output: {
        inlineDynamicImports: true,
      },
    },
  },
});
