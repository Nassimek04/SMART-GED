import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    globals: true,
    pool: 'forks',
    singleFork: true,
    testTimeout: 10000,
    hookTimeout: 10000,
    isolate: true,
  },
});