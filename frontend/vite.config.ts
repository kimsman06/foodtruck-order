import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 로컬 개발에서 실제 백엔드에 붙을 때: API_PROXY_TARGET=https://xxxx.cloudfront.net npm run dev
// /api 요청을 CloudFront로 넘겨 CORS 없이 쓴다. (공개 접두어 VITE_를 붙이지 않아 번들에 들어가지 않는다.)
const proxyTarget = process.env.API_PROXY_TARGET

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // amazon-cognito-identity-js는 Node의 global을 참조한다.
  define: { global: 'globalThis' },
  server: proxyTarget ? { proxy: { '/api': { target: proxyTarget, changeOrigin: true } } } : undefined,
})
