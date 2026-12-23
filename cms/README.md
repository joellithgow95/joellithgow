# Astraeus CMS

Headless CMS backend for [joellithgow.com](https://joellithgow.com). Built with Astraeus — a lightweight, self-hosted CMS that exposes content over a REST API consumed by the Astro frontend at build time.

---

## What this is

This directory contains the Astraeus CMS backend that serves as the content source for the portfolio site. The Astro frontend fetches content from the CMS API during the Cloudflare Workers deploy workflow (`.github/workflows/deploy-site.yml`), replacing the previous file-based Astro content collections for projects, blog posts, and experience entries.

The `applications` collection remains file-based (local MDX) and is not served through Astraeus.

---

## Local development

> **TL;DR** — use `make dev` from the repo root. See the root `README.md` for the full workflow.

### Prerequisites

- Docker and Docker Compose
- [Bun](https://bun.sh) (for the Astro frontend)

### Start everything

```bash
# From repo root:
make dev       # start local CMS + Astro HMR
```

The local CMS runs at `http://localhost:8001` via `docker-compose.local.yml`.  
The Astro frontend at `http://localhost:4321` points at it automatically.

### Environment variables

Copy `.env.example` to `.env` from the repo root — it's pre-configured for local dev:

```bash
cp .env.example .env
```

Key variables:

| Variable | Description |
|---|---|
| `ASTRAEUS_URL` | CMS URL for the Astro frontend. Default: `http://localhost:8001` |
| `ASTRAEUS_API_KEY` | API key for the Astro frontend. Default: `local-secret` |
| `CMS_LOCAL_API_KEY` | API key for `cms-local` container. Default: `local-secret` |
| `CMS_API_KEY` | API key for prod (`astraeus-cms` in k3s) |
| `DATABASE_URL` | SQLite path — set automatically by Docker Compose |

---

## Seeding content

The seed script reads content from the `data/` directory and pushes it to the CMS API.

### Seed all collections

```bash
cd cms
python seed.py
```

### Seed a specific collection

```bash
python seed.py --collection projects
python seed.py --collection blog
python seed.py --collection experience
```

### Data directory layout

```
cms/data/
  projects/      # One JSON file per project
  blog/          # One JSON file per post
  experience/    # One JSON file per role
```

Each file maps directly to the schema defined in `schema.py`.

---

## Verifying seeded documents

After seeding, confirm documents are present via the API:

```bash
# List all projects
curl -s http://localhost:8001/api/projects \
  -H "Authorization: Bearer $ASTRAEUS_API_KEY" | jq '.data | length'

# Fetch a single document by slug
curl -s http://localhost:8001/api/projects/your-slug \
  -H "Authorization: Bearer $ASTRAEUS_API_KEY" | jq .

# List blog posts
curl -s http://localhost:8001/api/blog \
  -H "Authorization: Bearer $ASTRAEUS_API_KEY" | jq '.[].title'

# List experience entries
curl -s http://localhost:8001/api/experience \
  -H "Authorization: Bearer $ASTRAEUS_API_KEY" | jq '.[].company'
```

---

## Site deploy webhook

Publishing content triggers `.github/workflows/deploy-site.yml` via the CMS's
built-in `/api/site-deploy` hook (`cms/site_deploy.py`), which dispatches the
workflow using `SITE_DEPLOY_TOKEN`:

```bash
curl -X POST http://localhost:8001/api/webhooks \
  -H "Authorization: Bearer $ASTRAEUS_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "http://localhost:8000/api/site-deploy?key=SITE_DEPLOY_HOOK_KEY",
    "events": ["document.published", "document.unpublished", "document.deleted", "changeset.published"]
  }'
```

Event names are **past tense** and matched exactly, so `document.publish`
subscribes to nothing and the webhook lists as active while never firing. The
full set: `document.created`, `document.updated`, `document.published`,
`document.unpublished`, `document.deleted`, `changeset.published`.

**`changeset.published` matters.** Publishing a changeset fires it *once*
instead of one `document.published` per member document (ADR 018 §4). A webhook
subscribed only to document events therefore never rebuilds the site after a
changeset publish — which is what the editor's Review & Publish flow uses.

---

## Production deployment

Production runs in k3s on `hetzner-cloud` (managed in `joellithgow95/jlithgow-ops`
under `cluster/apps/astraeus-cms/`), tailnet-only on `http://hetzner-cloud:30820`
(MCP proxy on `:30821`) with Pocket ID OIDC login and Litestream replication to R2.

Images are built in CI (`.github/workflows/build-cms.yml`) against a pinned
`ASTRAEUS_REF` SHA and deployed by bumping the image tag in `jlithgow-ops`.

---

## Gateways

Gateways are Python workers that pull external data into the CMS as published data documents, one changeset per run. In prod the `gateways-daily` CronJob (jlithgow-ops) runs them every morning.

### Available gateways

| Gateway | Document type | Source |
|---|---|---|
| `SpotifyLikesGateway` (`spotify-likes`) | `spotify_like` | One data document per liked track (ADR 026) |
| `SpotifyAlbumsGateway` (`spotify-albums`) | `spotify_album` | One data document per saved album |
| `INaturalistObservationsGateway` (`inaturalist-observations`) | `inat_observation` | One data document per observation (ADR 026) |

### Running a sync

1. Start the local CMS: `make cms-up` (from repo root)
2. Open the gateway admin UI: `http://localhost:8001/gateways/shell`
3. Click **Sync now** for the gateway you want to run
4. The run publishes what it found as one changeset; the documents are under **Data** at `http://localhost:8001/editor`

### Environment variables

| Variable | Description |
|---|---|
| `SPOTIPY_CLIENT_ID` | Spotify app client ID |
| `SPOTIPY_CLIENT_SECRET` | Spotify app client secret |
| `SPOTIPY_REFRESH_TOKEN` | OAuth refresh token — run `cms/gateways/get_spotify_token.py` once to obtain |
| `INATURALIST_USERNAME` | iNaturalist username to sync (defaults to `joel583`) |

### Adding a new gateway

1. Create a new file in `cms/gateways/` subclassing `BaseGateway`
2. Register it as an entry point in `pyproject.toml` under `[project.entry-points."starlette_cms_gateways.gateways"]`
3. Register the document type in `cms/schema.py`
4. Add Zod schema + Content Layer loader in `src/content/config.ts`
5. Add TypeScript interfaces in `src/lib/astraeus-types.ts`
6. Add fetch helper in `src/lib/astraeus.ts`

---

## Known gaps / future work

| Gap | Phase | Notes |
|---|---|---|
| MCP server integration | Phase 5 | Astraeus MCP server is not yet wired up; Claude Code cannot query CMS content directly during sessions |
| `DateField` serialization | - | Astraeus returns dates as ISO strings; the Astro integration layer must parse them back to `Date` objects to satisfy Zod schemas |
| Media kit / asset management | - | Binary assets (images, videos) are not yet stored in Astraeus; they remain in `public/` in the Astro repo |
| `applications` collection | - | Intentionally kept as local MDX; not migrated to Astraeus |
