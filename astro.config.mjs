import { defineConfig } from 'astro/config';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, URL } from 'node:url';
import sitemap from '@astrojs/sitemap';
import mdx from '@astrojs/mdx';

function findLegacyMediaUrls(rootDir) {
  const hits = [];
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name.endsWith('.html')) {
        if (readFileSync(full, 'utf8').includes('cms.joellithgow.com/media/iiif/')) {
          hits.push(full);
        }
      }
    }
  };
  walk(rootDir);
  return hits;
}

/**
 * Fail a production/staging build that fetched zero documents from Astraeus —
 * a healthy-looking build that would otherwise silently publish an empty site.
 * Gated by the same REQUIRE_CMS_CONTENT / CONTEXT signal the content loader uses
 * (see src/lib/astraeus-loader.ts). The loader tallies fetched docs on
 * globalThis.__cmsDocsLoaded; this hook runs after all loaders have executed.
 */
function cmsContentGuard() {
  return {
    name: 'cms-content-guard',
    hooks: {
      'astro:build:done': ({ dir, logger }) => {
        const flag = process.env.REQUIRE_CMS_CONTENT;
        const required =
          flag !== undefined
            ? flag === '1'
            : process.env.CONTEXT !== undefined && process.env.CONTEXT !== 'dev';
        if (!required) return;

        const loaded = globalThis.__cmsDocsLoaded ?? 0;
        if (loaded === 0) {
          throw new Error(
            'CMS content guard: build fetched 0 documents from Astraeus while REQUIRE_CMS_CONTENT is on — refusing to publish an empty site.',
          );
        }
        logger.info(`CMS content guard: ${loaded} documents loaded.`);

        const legacyHits = findLegacyMediaUrls(fileURLToPath(dir));
        if (legacyHits.length > 0) {
          const msg = `Found legacy cms.joellithgow.com/media/iiif/ URLs in ${legacyHits.length} built HTML file(s). Run scripts/migrate_media_urls.py before dropping the public CMS tunnel.`;
          if (process.env.FORBID_CMS_MEDIA_URLS === '1') {
            throw new Error(msg);
          }
          logger.warn(msg);
        }
      },
    },
  };
}

// https://astro.build/config
export default defineConfig({
  output: 'static',
  site: 'https://joellithgow.com',
  server: { port: 4322 },
  integrations: [sitemap(), mdx(), cmsContentGuard()],
  build: {
    assets: 'assets',
    inlineStylesheets: 'auto',
    splitting: true
  },
  prefetch: {
    prefetchAll: true,
    defaultStrategy: 'viewport'
  },
  image: {
    service: {
      entrypoint: 'astro/assets/services/sharp'
    }
  },
  compressHTML: true,
  vite: {
    plugins: [
      // In dev mode, expose /__cms-reload so the browser can trigger a dev-server
      // restart after a CMS publish. Restart re-runs the content layer loaders so
      // the freshly-published data is available when the page reloads.
      {
        name: 'cms-reload',
        configureServer(server) {
          server.middlewares.use('/__cms-reload', (_req, res) => {
            res.writeHead(204);
            res.end();
            // Restart Vite so Astro re-runs content layer loaders with fresh CMS data.
            // The browser will reconnect via HMR after the restart.
            server.restart();
          });
        },
      },
    ],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
        '@components': fileURLToPath(new URL('./src/components', import.meta.url)),
        '@layouts': fileURLToPath(new URL('./src/layouts', import.meta.url)),
        '@content': fileURLToPath(new URL('./src/content', import.meta.url)),
        '@styles': fileURLToPath(new URL('./src/styles', import.meta.url)),
        '@lib': fileURLToPath(new URL('./src/lib', import.meta.url)),
        '@features': fileURLToPath(new URL('./src/features', import.meta.url))
      }
    },
    build: {
      cssCodeSplit: true,
      rollupOptions: {
        output: {
          // Optimize chunk splitting for better caching
          manualChunks: {
            'vendor': ['astro'],
                'three': ['three'],
            'interactive': ['src/components/interactive/InteractiveElements.astro'],
            'snake': ['src/pages/snake.astro'],
            'themes': ['src/features/themes/index.ts'],
            'artworks': ['src/features/artworks/index.ts']
          },
          // Optimize asset naming for better caching
          chunkFileNames: 'assets/js/[name]-[hash].js',
          entryFileNames: 'assets/js/[name]-[hash].js',
          assetFileNames: (assetInfo) => {
            const extType = assetInfo.name ? assetInfo.name.split('.').pop() : '';
            if (/png|jpe?g|svg|gif|tiff|bmp|ico/i.test(extType)) {
              return `assets/images/[name]-[hash][extname]`;
            }
            if (/css/i.test(extType)) {
              return `assets/css/[name]-[hash][extname]`;
            }
            return `assets/[name]-[hash][extname]`;
          }
        }
      },
      target: 'es2020',
      minify: 'esbuild'
    },
    optimizeDeps: {
      include: [],
      exclude: ['@astrojs/components']
    }
  }
});