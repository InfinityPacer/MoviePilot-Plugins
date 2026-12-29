import { fileURLToPath } from 'node:url'

import federation from '@originjs/vite-plugin-federation'
import vue from '@vitejs/plugin-vue'
import { defineConfig, normalizePath, type Plugin } from 'vite'
import { configDefaults } from 'vitest/config'

const TEST_ROOT = normalizePath(fileURLToPath(new URL('../../../tests/v3/cirvel/frontend', import.meta.url)))
const REPOSITORY_ROOT = normalizePath(fileURLToPath(new URL('../../..', import.meta.url)))

const isTestMode = (mode: string): boolean => mode === 'test' || process.env.VITEST === 'true'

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
  const plugins: Plugin[] = [vue()]
  if (!isTestMode(mode)) {
    plugins.push(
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
    )
  }

  return {
    plugins,
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
        '@tests': TEST_ROOT,
      },
      dedupe: ['vue', 'vuetify', 'vitest', '@vue/test-utils'],
    },
    build: {
      target: 'esnext',
      // 联邦模块挂载在宿主 /api/v1/plugin/file/ 子路径下，内联兜底剧照避免绝对 /assets 路径 404 与外网依赖。
      assetsInlineLimit: 100 * 1024,
      // 保留 dynamicLoadingCss 标识符，供官方插件门禁 check_federation_css.py 解析引用样式。
      minify: false,
      cssCodeSplit: true,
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
    test: {
      clearMocks: true,
      environment: 'jsdom',
      environmentOptions: {
        jsdom: {
          pretendToBeVisual: true,
          url: 'http://localhost/',
        },
      },
      exclude: [...configDefaults.exclude, '**/.worktrees/**'],
      include: [`${TEST_ROOT}/**/*.spec.ts`],
      restoreMocks: true,
      setupFiles: [`${TEST_ROOT}/setup.ts`],
      server: {
        deps: {
          inline: ['vuetify'],
        },
      },
    },
  }
})
