// AI use disclosure: portions generated with AI (Claude, Gemini); reviewed by the team.
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// base './' makes the build work on GitHub Pages under /<repo>/ and from any static server.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const bridgeTarget = env.VITE_BRIDGE_URL || 'http://10.0.0.25:8080';
  const proxy = {
    '/cowork': { target: bridgeTarget, changeOrigin: true },
    '/health': { target: bridgeTarget, changeOrigin: true },
  };
  return {
    base: './',
    plugins: [react()],
    build: { chunkSizeWarningLimit: 1200 },
    server: { proxy },
    preview: { proxy },
  };
});
