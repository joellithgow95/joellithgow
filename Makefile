# ── Local dev ────────────────────────────────────────────────────────────────

## Start local CMS + Astro dev server
.PHONY: dev
dev: cms-up
	bun run dev

## Start the local CMS container (without Astro)
.PHONY: cms-up
cms-up:
	docker compose -f docker-compose.local.yml up -d
	@echo "⏳ Waiting for CMS to be ready..."
	@until curl -s -o /dev/null http://localhost:8001/ 2>/dev/null; do sleep 0.5; done
	@echo "✅ CMS local running at http://localhost:8001"

## Stop the local CMS container
.PHONY: cms-down
cms-down:
	docker compose -f docker-compose.local.yml down

## Register the local dev reload webhook on the local CMS
.PHONY: cms-webhook-local
cms-webhook-local:
	@curl -sf -X POST http://localhost:8001/api/webhooks \
		-H "Authorization: Bearer local-secret" \
		-H "Content-Type: application/json" \
		-d '{"url":"http://host.docker.internal:4322/__cms-reload","events":["document.published","changeset.published"]}' \
		| grep -q '"active":true' && echo "✅ Local reload webhook registered" \
		|| echo "⚠️  Already registered or CMS not running"

## Run pending Piccolo migrations on the local CMS container
.PHONY: cms-migrate
cms-migrate:
	@echo "🔄 Running migrations on cms-local..."
	@CONTAINER=$$(docker compose -f docker-compose.local.yml ps -q cms-local); \
	docker exec $$CONTAINER sh -c " \
		uv run piccolo migrations forwards starlette_cms --fake 2>/dev/null | grep -q 'already complete' && \
		uv run piccolo migrations forwards starlette_cms 2>&1 | grep -v 'already exists' || true \
	" 2>&1 || \
	docker exec $$CONTAINER sh -c " \
		for id in \$$(uv run piccolo migrations check 2>&1 | awk '/False/{print \$$1}'); do \
			uv run piccolo migrations forwards starlette_cms --migration_id=\$$id --fake 2>/dev/null || \
			uv run piccolo migrations forwards starlette_cms --migration_id=\$$id 2>/dev/null || true; \
		done \
	"
	@echo "✅ Migrations complete"

## Rebuild the local CMS Docker image (after Dockerfile or CMS source changes)
.PHONY: cms-build
cms-build:
	docker compose -f docker-compose.local.yml build

# ── CI image build ───────────────────────────────────────────────────────────

ASTRAEUS_REPO := https://github.com/joellithgow95/astraeus

## Build the CMS image in CI against the latest astraeus main, and wait for it
.PHONY: image-build
image-build:
	@REF=$$(git ls-remote $(ASTRAEUS_REPO) main | cut -f1); \
	test -n "$$REF" || { echo "❌ could not resolve astraeus main — network?"; exit 1; }; \
	echo "🔖 astraeus ref: $$REF"; \
	gh workflow run build-cms.yml -f astraeus_ref=$$REF; \
	echo "⏳ waiting for the run to start..."; sleep 8; \
	gh run watch $$(gh run list --workflow=build-cms.yml --limit 1 --json databaseId --jq '.[0].databaseId') --exit-status

# ── Help ─────────────────────────────────────────────────────────────────────

.PHONY: help
help:
	@echo ""
	@echo "Local dev"
	@echo "  make dev                Start CMS + Astro HMR"
	@echo "  make cms-up             Start local CMS only"
	@echo "  make cms-down           Stop local CMS"
	@echo "  make cms-migrate        Run pending migrations on local CMS container"
	@echo "  make cms-build          Rebuild local CMS image"
	@echo "  make cms-webhook-local  Register local reload webhook"
	@echo ""
	@echo "CI"
	@echo "  make image-build        Build the CMS image in CI against latest astraeus main"
	@echo ""
