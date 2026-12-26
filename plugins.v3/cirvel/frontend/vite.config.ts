import { fileURLToPath } from 'node:url'

import federation from '@originjs/vite-plugin-federation'
import vue from '@vitejs/plugin-vue'
import { defineConfig, normalizePath, type Plugin } from 'vite'

const REPOSITORY_ROOT = normalizePath(fileURLToPath(new URL('../../..', import.meta.url)))

function cleanFederationAssets(): Plugin {
  return {
    name: 'clean-federation-assets',
    enforce: 'post',
    generateBundle(_options, bundle) {
      for (const fileName of Object.keys(bundle)) {
        // Federation 在 generate:false 移除 JS fallback 后仍可能残留抽取出的 Vuetify CSS。
        if (fileName.startsWith('assets/__federation_shared_vuetify/')) {
          delete bundle[fileName]
        }
      }

      const remoteEntry = bundle['assets/remoteEntry.js']
      if (remoteEntry?.type === 'chunk') {
        remoteEntry.code = remoteEntry.code
          .split('\n')
          .map(line => line.trimEnd())
          .join('\n')
      }
    },
  }
}

export default defineConfig(({ mode }) => {
  const isMockBuild = mode === 'mock'

  return {
    define: {
      __CIRVEL_MOCK__: JSON.stringify(isMockBuild),
    },
    plugins: [
      vue(),
      federation({
        name: 'Cirvel',
        filename: 'remoteEntry.js',
        exposes: {
          './Page': './src/components/Page.vue',
          './Config': './src/components/Config.vue',
          './Dashboard': './src/components/Dashboard.vue',
          './AppPage': './src/components/AppPage.vue',
        },
        shared: {
          vue: {
            requiredVersion: false,
            generate: false,
          },
          vuetify: {
            requiredVersion: false,
            generate: false,
          },
          'vuetify/styles': {
            requiredVersion: false,
            generate: false,
          },
        },
      }),
      cleanFederationAssets(),
    ],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
        '@cirvel-mock-scenarios': fileURLToPath(
          new URL(isMockBuild ? './src/data/mockScenarios.ts' : './src/data/emptyScenarios.ts', import.meta.url),
        ),
      },
      dedupe: ['vue', 'vuetify'],
    },
    build: {
      target: 'esnext',
      minify: false,
      cssCodeSplit: true,
      assetsInlineLimit(filePath) {
        // 样张构建模式下将模拟海报内联，避免联邦组件在宿主子路径下解析相对图片地址失败。
        if (isMockBuild && filePath.endsWith('.webp')) return true
        return undefined
      },
      outDir: 'dist',
      emptyOutDir: true,
      rollupOptions: {
        input: 'src/main.ts',
      },
    },
    server: {
      fs: {
        allow: [REPOSITORY_ROOT],
      },
    },
  }
})
