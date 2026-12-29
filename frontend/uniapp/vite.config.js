import { defineConfig, loadEnv } from 'vite'
import uniPlugin from '@dcloudio/vite-plugin-uni'
import { createRequire } from 'node:module'
const require = createRequire(import.meta.url)

const uni = typeof uniPlugin === 'function' ? uniPlugin : uniPlugin.default
export default defineConfig(({ mode }) => ({
  // Vite 5 includes Safari 14 in its web targets. Keep native ES2015
  // destructuring in H5, WeChat and App output instead of asking esbuild to lower it.
  ...(['mp-weixin', 'h5', 'app'].includes(process.env.UNI_PLATFORM) && {
    esbuild: { supported: { destructuring: true } }
  }),
  define: { __KAIFAN_API_BASE_URL__: JSON.stringify(process.env.VITE_API_BASE_URL || loadEnv(mode, process.cwd(), '').VITE_API_BASE_URL || '') },
  plugins: [uni(), {
  name: 'kaifan-current-i18n-runtime',
  configResolved(config) {
    // DCloud aliases vue-i18n to its embedded v9 runtime. Keep the resolved
    // runtime aligned with the patched v11 packages selected by overrides.
    config.resolve.alias.unshift({ find: /^vue-i18n(?:\/runtime)?$/, replacement: require.resolve('vue-i18n/dist/vue-i18n.runtime.esm-bundler.js') })
  }
}] }))
