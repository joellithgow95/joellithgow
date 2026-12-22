# joellithgow.com — Claude Code context

Personal portfolio site for Joel Lithgow. Astro SSG frontend (Cloudflare Workers static assets) + tailnet-only Astraeus CMS on a k3s cluster (`jlithgow-ops`), signed in with Pocket ID (`auth.joellithgow.com`).

---

## Where prod runs

Prod runs in the k3s cluster (`jlithgow-ops`, `cluster/apps/astraeus-cms/`), **tailnet-only** at `http://hetzner-cloud:30820` (with `mcp-proxy` on `http://hetzner-cloud:30821`). Nothing on the CMS or MCP servers is exposed on a public tunnel.

- **Deploy CMS code:** merge to `main` (`build-cms.yml` pushes `ghcr.io/joellithgow95/joellithgow-cms:jl-<joellithgow sha>-astraeus-<astraeus sha>`), then bump the image pin in jlithgow-ops (`deployment.yaml`, `mcp.yaml`, `gateways-daily.yaml`, `music-month.yaml`) to that tag and merge. Argo syncs it.
- **Config / secrets:** `secrets.enc.yaml` (sops) in jlithgow-ops. Pods read it as plain env vars, so after a change run `kubectl -n astraeus rollout restart deploy/astraeus-cms`. Pocket ID OIDC credentials live in the `astraeus-oidc` Secret managed by `pocket-id-bootstrap`.
- **Auth:** `read_auth=True` on `CMS` and `require_read_auth=True` on `/media` — nothing is anonymously readable. Browser sessions sign in via Pocket ID OIDC (`auth.joellithgow.com`, PKCE + `CMS_OIDC_ALLOWED_SUBJECTS`). Machine/CI access uses `CMS_API_KEY` / `MEDIA_API_KEY` / `MCP_TOKEN`.
- **Collab verification (ADR 024):** `CMS_VERIFY_COLLAB=1` applies rich-text collab steps on the server.
- **Backups:** Litestream streams `content.db` and `media.db` to R2 (`jlithgow-ops-backups`, `astraeus-cms/prod/*.db`) and restores them into an empty volume on pod start. To get live prod locally, run `litestream restore` from R2.
- **Public media:** post images point directly at `https://media.joellithgow.com/derivatives/...` (pre-rendered on upload into `jlithgow-media-public`). The public static site never hits the CMS pod.
- **Site builds:** `.github/workflows/deploy-site.yml` joins Tailscale ephemerally via GitHub OIDC (`tag:ci-site-build`, reaching `hetzner-cloud:30820` only), fetches content with `ASTRAEUS_API_KEY`, and deploys to Cloudflare Workers. Publishing fires the workflow via `/api/site-deploy`.
- **Editing:** edit in the tailnet shell at `http://hetzner-cloud:30820/editor/` (no cross-origin `embed.js` inline editor on the public site).

---

## Key commands

```bash
make dev              # start local CMS + Astro HMR (run db-sync first if DB is stale)
make db-sync          # pull latest prod backup from EC2 → restore local CMS container
make backup           # trigger a prod DB backup on EC2 right now
make staging-restore  # restore latest backup into EC2 staging + restart it
make staging-restart  # restart staging container only (no DB change)
make ssh              # ssh joellithgow-cms shortcut
make webhooks         # list registered CMS webhooks across prod + staging
make mcp-deploy       # build + start the MCP sidecars on EC2 (content :8002, gateway :8003)
make caddy-deploy     # ship Caddyfile to EC2 + reload

bun run build         # production Astro build
bun run preview       # preview the build locally
```

## Admin home

`https://cms.joellithgow.com/` is the portal (astraeus-portal): sign in, then a card each for the Editor (`/editor/`), Media (`/editor/#media`, the library inside the editor shell; the older standalone pages at `/media/admin` still work), Gateways (`/gateways/`) and Feedback (`/feedback/`). Every one of those pages carries the portal's app bar across the top, a home link and a link to each app, because `cms/main.py` gives each `portal_url="/"`. The portal is spliced in at the root (`*portal.routes`: `/`, `/apps.json`, `/app-bar.js`) ahead of the CMS, which is mounted at `/` too, so `/api/...` is untouched. Old paths still work: `/admin` redirects home, `/editor/shell` still serves the editor, and bare `/editor`, `/gateways`, `/feedback` and `/media` redirect to their pages. Add an app by adding a `PortalApp` there; the bar picks it up from `apps.json`.

## Architecture

```
Netlify (Astro SSG)
  └── fetches from ASTRAEUS_URL at build time
        ├── local dev:  http://localhost:8001  (docker-compose.local.yml)
        ├── staging:    https://cms-staging.joellithgow.com  (:8001 on EC2)
        └── prod:       https://cms.joellithgow.com  (k3s cluster)

k3s cluster (jlithgow-ops, namespace astraeus) — Cloudflare Tunnel into ClusterIP services:
  ├── astraeus-cms     → :8000 → cms.joellithgow.com   (Litestream sidecar → R2, continuous)
  └── mcp-proxy        → :8080 → cms.joellithgow.com/mcp*   (Caddy, bearer-token gate)
        ├── cms-mcp          :8002 → /mcp          (content MCP)
        └── cms-gateway-mcp  :8003 → /mcp/gateway  (gateway MCP)

EC2 (joellithgow-cms SSH alias) — fallback until retired; staging still lives here:
  ├── joellithgow-cms-prod-1, -mcp-1, -gateway-mcp-1 → old prod stack, stale data, no traffic
  ├── joellithgow-cms-staging-1     → port 8001 → cms-staging.joellithgow.com
  └── ~/backups/latest.db.gz        ← nightly cron at 2am UTC (backs up the stale EC2 DB)
```

## DB / backup flow

**This flow covers the EC2 fallback box, whose DB has been stale since the 2026-10-01 cutover.** Live prod is backed up by Litestream to R2 (see *Where prod runs*). To get live prod locally, `litestream restore` from the R2 replica (credentials in jlithgow-ops `litestream-secrets.enc.yaml`) until `make db-sync` is repointed.

The EC2 backup is a gzipped raw SQLite binary.

```
make backup           →  EC2: docker cp prod container → ~/backups/content-TIMESTAMP.db.gz
                                                       → symlink ~/backups/latest.db.gz

make db-sync          →  scp latest.db.gz from EC2
                      →  gunzip + docker cp into local cms-local container
                      →  restart cms-local

make staging-restore  →  ssh: restore-db.sh latest.db.gz → staging container
                      →  docker restart staging
```

**Note:** prod is the content home (holds the live docs); staging is currently empty/scratch. Use `make db-sync` (prod backup → local) to get real content locally — `make db-sync-staging` pulls staging, which is empty unless you repopulate it.

## Rebuilding the site

The Astro frontend is rebuilt on Netlify. **Publishing rebuilds the site automatically:** the prod CMS has an active webhook to the Netlify build hook (events `document.published`, `document.unpublished`, `document.deleted` and `changeset.published`), so a publish through the editor or the MCP tools updates the site in about a minute. `make webhooks` lists the registered webhooks. For a rebuild with no content change, use the **"Rebuild site"** button in the editor toolbar — prod only; it POSTs `/api/rebuild`, which fires the same build hook from `NETLIFY_BUILD_HOOK_URL`.

**Moving to Cloudflare Workers.** `.github/workflows/deploy-site.yml` builds the site and deploys it with `wrangler.jsonc` (static assets, no Worker script, no branch previews). It runs on a push to `main` that touches the site, and on `workflow_dispatch`. The CMS dispatches it (`cms/site_deploy.py`) when `SITE_DEPLOY_TOKEN` is set: from the Rebuild button, and from a second CMS webhook pointed at `http://localhost:8000/api/site-deploy?key=<SITE_DEPLOY_HOOK_KEY>` (a webhook can't send GitHub's auth header, so it calls back into the CMS, which does). Until DNS cuts over both hosts build on every publish; afterwards delete the Netlify webhook and unset `NETLIFY_BUILD_HOOK_URL`. Workflow secrets: `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `ASTRAEUS_API_KEY`.

## Drafts on the blog index

The site is built from published documents only, so a post that was never published has no card on `/blog`. When you are logged in, the embed script draws a card for each unpublished `blog_post` from the `<template data-cms-draft-template="blog_post">` block in `src/pages/blog/[...page].astro` and the picker next to Edit chooses which: live + all drafts (default), live only, or live + one open changeset. The page follows the picker at once and on load (read-only until you press **Edit**, which makes the drawn cards editable). The contract and its limits live in the astraeus editor README (*Inline editing on a static site*). Things worth knowing:

- **Drafts look like what they will publish as.** The template only fills text; the embed then dispatches `astraeus:preview` on the card and `src/scripts/draft-preview.ts` draws the rest (hero image, slices, beat form and title, definition quotes, tags) with the same code the build uses: `src/lib/slice-resolve.ts` (resolving slices), `src/lib/slice-html.ts` (the feed's slice markup, which the slice components render with `set:html`) and `src/lib/feed-card.ts` (the beat rules). So a change to how the feed shows a slice or a beat goes in those shared files, and the preview follows. Slice styles are `<style is:global>` scoped by the slice's class, because markup drawn in the browser carries no Astro scope.
- **A draft shows on the quarter page its publish date falls in, among the live posts by date** (newest first, above a live post of the same day). Undated or future-dated drafts go on `/blog`. Each quarter's feed carries its date range (`data-cms-list-from`/`-until`, contiguous, so a draft in a quarter with no posts lands on the page before it) and each card `data-cms-date`, and every quarter page has the template. Change a draft's date and its card moves.
- **Live posts with unpublished edits** in the lens are redrawn from their draft on every quarter page (each feed has `data-cms-list`). Picking *Live + Link tags* shows the link collections with their retagged links, say.
- **What a draft post picks** shows as the lens has it: a staged link or definition in the same changeset shows as staged. Definitions, links and data docs have no feed card, so one nobody picks is not drawn; the dictionary, `/blog/links`, `/blog/music` and `/blog/nature` pages are not previewed (open those in the shell).
- **It stays live:** while a lens is on, an edit from the shell, an agent or another tab redraws the card within a moment.
- **New drafts collect in a "Staging" changeset** (`CMS(default_changeset=…)`, `CMS_DEFAULT_CHANGESET`, default `Staging`; empty turns it off; astraeus ADR 025). A post made with `create_document` (the MCP bot, hermes), or an edit that names no changeset, joins the open changeset called Staging, made if none is open; publishing it starts a fresh one next time. The toolbar's **Publish** ships the changeset you are working in, else Staging, and the confirm says which and how many documents (so on a phone: log in, Edit, check the posts, Publish). Staging is a bag: it ships everything in it, so move a half-written post to another changeset in the panel first. Gateway runs name their own changeset and are not affected. Publishing one document on its own (`publish_document`) takes it out of Staging.
- **Drafts made before Staging existed are in no changeset**, so publishing Staging skips them. Move them once with `uv run python -m cms.stage_orphan_drafts --cms-url https://cms.joellithgow.com` (a dry run that lists them; add `--api-key "$CMS_API_KEY" --apply` to move them). Safe to re-run. It changes no document.
- *All drafts* in the picker shows every unpublished post whether or not it is in a changeset, so it still finds strays.
- The picker lives in the embed bundle (`starlette_editor/static/embed.js`, built from astraeus `editor_src/embed/`). A change there reaches prod through the usual path: merge astraeus, then build a new image and bump the pin in jlithgow-ops (see *Where prod runs*). `build-cms.yml` builds against astraeus `main` whatever the `Dockerfile` says, but it only runs on a push touching `cms/**`, `Dockerfile`, `pyproject.toml` or the workflow (or a manual run), so a site-only merge builds nothing. Bumping the `Dockerfile`'s `ASTRAEUS_REF` is the usual way to trigger it, and keeps local `make dev` builds on the same astraeus.

## Every feature is a CMS feature and a live-editor feature

Joel previews and makes his last edits on the live site (log in, open the page, use the editor bar's picker on *Live + Staging*), not only in the editor shell, and the visual editor matters a lot to him. So treat every content change as having two surfaces, and design the UX of both even when a request names one:

- **The CMS / shell:** the field in `cms/schema.py` (mirrored in `src/lib/astraeus-types.ts` and `src/content/config.ts`), its widget or picker in the shell, slice validation in `cms/slices.py`.
- **The live site:** what renders it carries the editor's markup (`data-cms-id`/`data-cms-type` on the card, `data-cms-field` on what is editable), and **a draft of it shows before it is published**: a new post type, slice kind, card variant (beats) or data type must look right in the picker's lens on `/blog`. Put feed markup and rules in the shared files the draft preview uses (`src/lib/slice-html.ts`, `src/lib/feed-card.ts`, `src/lib/slice-resolve.ts`; see *Drafts on the blog index*), never only in an `.astro` file, or drafts of it will look different from what publishes. A type with no card of its own (links, definitions, data docs) shows through the posts that pick it, so check the post that picks a staged one.
- **Before calling it done,** put a test draft in a changeset, log in, pick that changeset in the editor bar and look (screenshot it for the PR). Don't publish to check.

If a feature can't be previewed or edited on the live site yet, say so in the PR and in this file rather than leaving it for Joel to find.

## MCP servers

`starlette-cms` exposes MCP via a standalone `build_mcp_server()` FastMCP builder — it is **not**
mounted in-process on the CMS app. So MCP runs as its own process:

- **Local / Claude Code** — stdio launcher, no deploy needed:
  `uv run python -m cms.mcp_server` (defaults to `CMS_URL=https://cms.joellithgow.com`).
- **Remote (the hermes content bot, which runs in the cluster, and remote Claude)** — two HTTP Deployments in the cluster behind
  `mcp-proxy` (Caddy):
  - `cms-mcp` → `cms.joellithgow.com/mcp` — content CRUD/publish tools.
  - `cms-gateway-mcp` → `cms.joellithgow.com/mcp/gateway` — Spotify/iNat sync tools.
    (Caddy rewrites `/mcp/gateway` → `/mcp` since the MCP server serves at `/mcp`. It is not
    `/gateways`: the CMS serves the gateway admin UI there.)

**Editing a post someone may have open (astraeus ADR 027: every field is live).** The body has one
writer, the editor's collab authority. Change it with `edit_document_body`: a list of anchored edits
(`{find, replace}` with text copied exactly from `get_document`, empty replace deletes; `{section, replace}`
by heading; `{insert, after_heading | at}`), applied to the live draft all or nothing. An open editor
shows them land with the person's typing kept; if a `find` was just retyped, nothing is applied and the
error says which edit. `get_document` reads the draft. `update_document` is for plain fields (title, tags,
image); a body passed there replaces the whole field, so it needs `base_version` and is refused if stale.

Deploy: they run the same image as the CMS, so a tool change ships with the image-pin bump in
jlithgow-ops (see *Where prod runs*). The `mcp-deploy` / `caddy-deploy` targets only touch the EC2 fallback.

**Auth model** (important — the `/mcp` + `/mcp/gateway` routes are public):
- The CMS API uses `auth="apikey"` with `read_auth=False` — **writes need `CMS_API_KEY`; reads are
  intentionally public** (the static site needs them).
- The editor/gateway **shell pages are session-login gated** (`check_session_auth`, users from
  `CMS_ADMIN_USERS`) — they'd otherwise leak the api-key in their HTML. See `cms/main.py`.
- The MCP routes are **write-capable**, so `mcp-proxy` **bearer-token gates** `/mcp` + `/mcp/gateway`
  against `MCP_TOKEN`, held in jlithgow-ops `mcp-proxy-secrets.enc.yaml` (sops) — **never committed
  in plaintext**. The sidecars are ClusterIP-only and the tunnel sends only `/mcp*` to the proxy, so
  the gate can't be bypassed. Give the same token to hermes and any MCP client as
  `Authorization: Bearer <token>`. Keep the gate's `respond 401` inside the `route` block in the
  proxy's Caddyfile: outside it, Caddy runs `handle` first and the gate silently never runs.
- **OAuth, for the Claude app connector.** The mobile connector form has no bearer-token field, only
  OAuth client details, so `cms/oauth.py` is a small single-user OAuth server: one pre-registered
  client, the CMS login as the sign-in step (`/oauth/authorize` → `/api/auth/login`), and stateless
  HMAC-signed tokens (rotate `OAUTH_SIGNING_SECRET` to revoke everything). `mcp-proxy` calls
  `/oauth/verify` before proxying; the static bearer tokens still work for hermes. It needs
  `OAUTH_CLIENT_ID`, `OAUTH_CLIENT_SECRET`, `OAUTH_SIGNING_SECRET` and `CMS_SESSION_SECRET`; with any
  unset the routes aren't mounted. Tests: `uv run --with pytest --with pytest-asyncio --with respx python -m pytest tests/` (`python -m`, so `cms` is importable).

## Media library (images on posts)

`cms/media.py` mounts astraeus-media at `/media`, backed by the private R2 bucket `jlithgow-media`. It is only built when `MEDIA_BUCKET` is set, so local dev and staging run without it. astraeus-media serves every image itself: `/media/iiif/<key>/<region>/<size>/0/default.webp` makes a derivative on first request and answers 302 to a presigned R2 URL (1 h). The bucket has no public access and its keys never leave the pod.

- **Env:** `MEDIA_BUCKET`, `MEDIA_ENDPOINT_URL` and `MEDIA_CATALOG_PATH` (default `./cms/data/media.db`, so it sits on the pod's volume) are plain env in the Deployment. `MEDIA_ACCESS_KEY_ID` / `MEDIA_SECRET_ACCESS_KEY` come from the `media` secret (jlithgow-ops `media-secrets.enc.yaml`, an R2 token scoped to `jlithgow-media` only, never the backups bucket's). Optional `MEDIA_API_KEY` for Bearer access. Rotating the token means re-encrypting that file and restarting `astraeus-cms`.
- **Renditions are public, originals are not.** `MEDIA_DERIVATIVES_BUCKET` (`jlithgow-media-public`) and `MEDIA_DERIVATIVES_PUBLIC_URL` (`https://media.joellithgow.com`) send IIIF renditions to a separate bucket on a Cloudflare custom domain (jlithgow-ops `r2.tf`), where the edge caches them (`Cache-Control` is set on write, 30 days). `/media/iiif/...` stays the stable URL in posts and 302s there. The R2 token must cover both buckets. Deleting an asset deletes its renditions; a CDN may still hold a cached copy until its TTL.
- **Auth:** reads (`GET /media/assets`, the IIIF routes) are public, because the static site's `<img>` tags carry no credentials. The admin pages (`/media/admin`, picker at `?picker=1`) and every write need the CMS login cookie or `Authorization: Bearer $MEDIA_API_KEY`. `/media/assets/<key>` hands a presigned URL for the *original* to anyone who knows a key.
- **Media MCP.** `cms/media_mcp_server.py` wraps astraeus-media's MCP server (list, search, get, upload from a public https URL, update, delete, IIIF URL) and runs as the `cms-media-mcp` sidecar on port 8004, reached at `/mcp/media` through mcp-proxy. It calls `/media` over HTTP with `MEDIA_API_KEY` as the Bearer key and hands back URLs under `MEDIA_PUBLIC_URL`, so the CMS pod and the sidecar read the same key from the `media` secret.
- **The catalog is state.** `media.db` holds alt text, tags and references; the bucket holds only the files. It needs Litestream (jlithgow-ops), or a pod move loses it.
- **Putting an image on a post.** The blog `image` field is a `JSONField` `{src, alt}` with a schema hint, so the editor draws an image picker for it: **Choose image** opens the media library (search, upload), and picking sets `image.src` to the **absolute** URL `https://cms.joellithgow.com/media/iiif/<asset key>/full/1200,/0/default.webp` and fills `image.alt` from the library's alt text. Absolute because the site is static: a relative `src` resolves against the site host and 404s. Outside the editor (MCP), set the same shape by hand; `get_block_schema("blog_post")` documents it.
- **Browser uploads PUT straight to R2**, so the bucket needs a CORS rule allowing `PUT` from `https://cms.joellithgow.com` (Terraform, jlithgow-ops).

## Gateways (Spotify + iNaturalist sync)

The gateways are `starlette-cms-gateways` subclasses in `cms/gateways/`, run through the `sync_gateway` MCP tool
(hermes, the Claude app), the admin page (`/gateways`) or `gateways sync`. Both make data documents (astraeus ADR 026):

- **`spotify-likes` and `inaturalist-observations`.** One small document per song (`spotify_like`, ref
  `spotify:like:<track id>`) and per sighting (`inat_observation`, ref `inaturalist:observation:<id>`), filed under
  **Data** in the editor. Published, with no page or feed card of their own: a post shows them through a slice in its
  `data` field (see *Content collections*), and `/blog/music` and `/blog/nature` browse them by month and by day.
  Every field is the gateway's, so a re-sync overwrites the record (the `title` is a label built from the data, not
  for hand edits), and a re-sync that finds nothing new writes nothing. No clustering: which sightings make an outing
  is a post's choice. Stored observations are slim records (`curate_observation`), not iNaturalist's raw payload.
- **`spotify-albums`.** One document per album saved to the Spotify library (`spotify_album`, ref
  `spotify:album:<album id>`), under **Data** like the likes: name, artist, release date, track count, 640px cover,
  link, `saved_at`. Same Spotify credentials and scope as `spotify-likes` (`user-library-read` covers saved albums),
  same ranges and `LIKED_FLOOR`, its own cursor. It never makes a post: Joel makes an album beat by hand, a
  `blog_post` with no body whose only slice is an `album_picks` of one album (chosen 2026-11-15).
- **Daily sync.** The `gateways-daily` CronJob in jlithgow-ops runs the gateways with `since_last_sync` at 04:00 Pacific.
- **Monthly music post.** `uv run python -m cms.compose_music_month` (dry run; `--api-key … --apply` to write)
  makes last month's "What I've been listening to — <month>" as a **draft** `blog_post` in Staging, slug
  `spotify-dump-YYYY-MM`, holding only a `music_range` slice. Import ref `music:month:YYYY-MM`, so a month that
  has a post already, or has no likes, gets nothing. The `music-month` CronJob in jlithgow-ops runs it at 09:00 on
  the 1st, after the daily sync has collected the month. It never syncs and never publishes.
- **A run is one changeset, published once at the end**: one `changeset.published` webhook, so one site build however
  many documents changed, and all or nothing (a quiet sync opens no changeset and starts no build). If the publish
  fails the run raises (the job is an error) and the cursor stays, so the next run finishes. A document a person has a
  draft on, or one you unpublished, is left alone and named in the sync reply (*deferred*); run `all_time` once the
  draft is resolved to catch it up. See ADR 023 in astraeus.
- **Ranges and the cursor.** `since_last_sync` (default), `all_time` (first run / repair), `custom`
  (`from_date`..`to_date`: the observed date, or the liked date for Spotify). Spotify's floor is `LIKED_FLOOR`
  (2025-01-01). The cursor and job history live **in the CMS's own database** (`content.db`, so Litestream carries
  them to R2); the MCP sidecar and `gateways sync` read and write them through the CMS gateway API
  (`/api/gateways/{name}/cursor|runs`), so the admin page, the MCP tool, the CLI and the CronJob share one cursor. It
  moves to the run's start after any run that did not raise (never after `custom`).
- **Deletions.** An incremental run cannot see an unliked song or a deleted observation, and no sync ever deletes a
  document: a song you un-like or a deleted observation keeps its document.
- **History.** The month and outing posts (`spotify-dump-YYYY-MM`, `nature-outing-YYYY-MM-DD`) were once their own
  document types made by two older gateways; on 2026-10-28 they became ordinary `blog_post`s with slices on the same
  slugs, and that code is gone.

## Environment

`.env` controls which CMS Astro talks to. Defaults to local:

```
ASTRAEUS_URL=http://localhost:8001   # local dev default
ASTRAEUS_API_KEY=local-secret        # matches docker-compose.local.yml default
```

Prod/staging keys are commented out in `.env` — uncomment to point Astro at them.

## Project layout (key files)

```
Makefile                        # all dev/ops commands — start here
docker-compose.local.yml        # local CMS only (cms-local on :8001)
docker-compose.yml              # EC2 fallback: cms-prod (:8000) + cms-staging (:8001) + MCP sidecars (:8002/:8003)
Dockerfile                      # CMS image — multi-stage, clones astraeus at build (ASTRAEUS_REF)
Caddyfile                       # EC2 fallback reverse proxy; the live one is jlithgow-ops mcp-proxy
scripts/
  backup-prod-db.sh             # runs on EC2 (fallback) — backs up its prod container → ~/backups/
  restore-db.sh                 # runs on EC2 — restores .db.gz into a container
cms/
  main.py                       # CMS app entrypoint
  schema.py                     # document type definitions
  seed.py                       # one-time seed (MD/MDX → CMS API)
  oauth.py                      # OAuth server for the MCP connectors (Claude app)
  mcp_server.py                 # content MCP (stdio local / streamable-http sidecar :8002)
  gateway_mcp_server.py         # gateway MCP sidecar (:8003) — sync tools
  gateways/                     # Spotify + iNaturalist sync workers (data: spotify_likes, inaturalist_observations)
src/lib/
  astraeus-loader.ts            # paginated HTTP loader for Astro Content Layer
  astraeus-types.ts             # TypeScript interfaces mirroring CMS schemas
  astraeus.ts                   # public API shim (delegates to getCollection)
src/content/config.ts           # collection definitions + Zod schemas
```

## Content collections

| Collection | CMS doc type | Notes |
|---|---|---|
| `blog` | `blog_post` | Every post (one type: articles, short thoughts, link lists) |
| `projects` | `project_page` | Case studies |
| `experience` | `experience_entry` | Work history |
| `spotify_likes`, `spotify_albums`, `inat_observations` | `spotify_like`, `spotify_album`, `inat_observation` | Gateway data docs (ADR 026), filed under **Data** in the editor, keyed by document id. Shown only through posts' slices and the music/nature pages |
| `links` | `link` | Hand-curated links, in the main content list (not **Data**, which is only scraped third-party data). Shown only through posts' link slices |
| `taste_shapes` | `taste_shape` | Joel's drawn taste shapes (a drawing pad in the editor; photo optional, beside the shape). Shown through posts' `taste_picks` / `tastes_range` slices and on `/blog/tastes`. See `docs/blog-conventions.md`, *Taste shapes* |
| `definitions` | `definition` | Dictionary data; pages under `/blog/dictionary/` (the old `/blog/<slug>` URLs redirect there). No feed card, tag-page entry or RSS item: it reaches the feed only through a post's `definition_picks`. CMS-only, not seeded from local files |
| `applications` | Local MDX | Not in CMS — intentional |

### Writing content

**`cms/schema.py` is the source of truth for field names and types.** `src/lib/astraeus-types.ts` and `src/content/config.ts` mirror it by hand, so check `schema.py` first if they disagree. **`docs/blog-conventions.md` is the guide for writing content**: posts vs data, slices, the definition flow (a definition is the term and its sources; Joel's take goes in a post that picks it), links, voice, tags, and what is still in progress.

- CMS fields are `snake_case` (`publish_date`, `reading_time`). The legacy markdown files in `src/content/blog/` are seed sources with `camelCase` frontmatter (`publishDate`, `readingTime`); their `type` and `hasDetailPage` are no longer read. The site reads from the CMS, not from those files.
- A definition is **not** a blog post: it has `term`, `definition`, `personal_notes` (legacy; empty on new ones), `sources`, `tags`. `fetchBlogPosts()` (`src/lib/astraeus.ts`) returns posts only, each tagged `kind: 'post'`; definitions come from `fetchDefinitions()`. `blog_post` has no type field: every post has a detail page, and the feed card shows the excerpt, or the whole body when it is short (see `docs/blog-conventions.md`).
- **Slices.** `blog_post.data` is a list of slice blocks (`cms/slices.py`): `music_range`, `nature_range`,
  `music_picks`, `album_picks`, `nature_picks`, `definition_picks`, `link_picks`, `links_by_tag`, `taste_picks`, `tastes_range`. Each is an instruction, not a copy:
  `src/lib/slices.ts` resolves it against the published data docs at build time and skips a picked id that is not
  published, so a slice cannot break the build. The CMS validates slices on save (dates, order, tag shape, and that
  every picked ref exists and has the right type). Components: `src/components/blog/slices/`.
  In the editor, **Data** on a post is a card per slice: ranges get date pickers, `links_by_tag` suggests the tags
  already on links (it takes several: a link with any of them is in), and a picks slice searches its type by title (a definition by `term`). In `link_picks`, pasting
  a URL no link has offers to create the `link` document there (a draft in the same changeset, so publish them
  together; the site skips an unpublished pick).
- **Link collections** are the posts with a `links_by_tag` slice: `/blog/links` lists only those under *Collections*,
  so a link joins a collection by being tagged (see `docs/blog-conventions.md`, *Links*).
- Publishing, unpublishing and deleting fire the Netlify build hook through a CMS webhook. See *Rebuilding the site*.

## Gotchas

- The `gateways` console script cannot import `cms` on its own (the repo root is not on its path): run it as
  `PYTHONPATH=. uv run gateways ...`, from the repo root. `python -m` entry points (`cms.mcp_server`, `cms.compose_music_month`) are fine.
- The Docker **image** no longer needs a sibling astraeus checkout — the multi-stage Dockerfile clones astraeus (pinned by `ASTRAEUS_REF`) at build time. **Local dev** (`docker-compose.local.yml`) still bind-mounts `../astraeus/`, so the sibling checkout is still required for `make dev`.
- `bun run dev` hangs if the CMS is unreachable — always run `make cms-up` or `make dev` instead of bare `bun run dev`.
- The content loader returns `[]` silently if `ASTRAEUS_API_KEY` is unset — useful for skipping CMS during pure frontend work.
- Docker Desktop on Mac: volume paths (`/var/lib/docker/volumes/...`) are inside a VM — always use `docker cp` to move files in/out of containers, never direct volume path access.
