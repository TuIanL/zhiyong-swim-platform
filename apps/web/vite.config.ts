import { fileURLToPath } from 'node:url';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  // 嵌入式演示（内存路由）用相对路径；正式部署用根路径
  base: process.env.VITE_ROUTER === 'memory' ? './' : '/',
  plugins: [react()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: { assetsInlineLimit: 0 },
  test: { environment: 'node' },
});
