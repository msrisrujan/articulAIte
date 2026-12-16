# ArticulAIte — developer commands.
# Requires: uv, Node 22+, ffmpeg. See README.md.

SHELL := /bin/bash
BACKEND := backend
FRONTEND := frontend
UV := uv --directory $(BACKEND)

.PHONY: api-types models voices purge-sdk-sessions setup doctor migrate dev start backend frontend test test-backend test-frontend security-test e2e e2e-setup lint typecheck build backup restore signin spike live-test clean

setup:            ## Install locked Python and Node dependencies, create the database
	$(UV) sync --frozen
	cd $(FRONTEND) && npm ci
	$(MAKE) migrate

migrate:          ## Apply database migrations
	$(UV) run alembic upgrade head

models:           ## One-time download of the local speech-to-text model
	$(UV) run python ../scripts/download_models.py

voices:           ## One-time download of the natural question voice (Kokoro, about 350 MB)
	$(UV) run python ../scripts/download_voice.py

doctor:           ## Print readiness checks (DB, ffmpeg, STT, TTS, Claude sign-in)
	$(UV) run python ../scripts/doctor.py

dev:              ## Run backend (127.0.0.1:8765) and UI (127.0.0.1:5173) together
	@$(UV) run python ../scripts/dev_ports.py
	@trap 'kill 0' EXIT; \
	$(UV) run python -m app & \
	(cd $(FRONTEND) && npm run dev) & \
	wait

start:            ## One command: install what is missing, update the database, build the UI, start and open the app
	./scripts/start.sh

backend:
	$(UV) run python -m app

frontend:
	cd $(FRONTEND) && npm run dev

test: test-backend test-frontend  ## Run all default tests (no model calls)

test-backend:
	$(UV) run pytest -q

test-frontend:
	cd $(FRONTEND) && npm test

security-test:    ## The security regression suite on its own (part of `make test`; no model calls)
	$(UV) run pytest -q -m security

e2e-setup:        ## One-time download of the test browsers (Chromium and WebKit)
	cd $(FRONTEND) && npx playwright install chromium webkit

e2e:              ## Browser tests in mock mode, no model calls (one browser: ARGS=--project=chromium)
	cd $(FRONTEND) && npx playwright test --trace off $(ARGS)

lint:             ## Lint and format-check
	$(UV) run ruff check app ../tests ../scripts
	$(UV) run ruff format --check app ../tests ../scripts

typecheck:
	$(UV) run mypy app
	cd $(FRONTEND) && npm run typecheck

api-types:        ## Regenerate frontend API types from the backend's OpenAPI document
	$(UV) run python ../scripts/export_openapi.py > $(FRONTEND)/openapi.json
	cd $(FRONTEND) && npx openapi-typescript openapi.json -o src/types/generated.ts && rm openapi.json

build:            ## Production UI build
	cd $(FRONTEND) && npm run build

backup:           ## Back up your data into data/backups (add ARGS=--include-media for recordings)
	$(UV) run python ../scripts/backup.py $(ARGS)

restore:          ## Restore a backup into a new folder: make restore ARGS="--from <backup folder> --to <new folder>"
	ARTICULAITE_INVOKE_DIR="$(CURDIR)" $(UV) run python ../scripts/restore.py $(ARGS)

signin:           ## Sign in to your Claude plan with the SDK's bundled Claude Code
	"$$($(UV) run python -c 'import claude_agent_sdk,os;print(os.path.join(os.path.dirname(claude_agent_sdk.__file__),"_bundled","claude"))')" auth login

spike:            ## Live SDK spike (uses your Claude plan usage; ~7 small calls)
	$(UV) run python ../scripts/sdk_spike.py --yes $(ARGS)

purge-sdk-sessions: ## Delete SDK transcripts written by this app's agents (only those)
	$(UV) run python ../scripts/purge_sdk_sessions.py

live-test:        ## Opt-in live SDK tests
	RUN_LIVE_SDK_TESTS=1 $(UV) run pytest -q -s -m live

clean:
	rm -rf $(FRONTEND)/dist $(FRONTEND)/tsconfig.tsbuildinfo $(FRONTEND)/e2e/.work $(FRONTEND)/test-results $(FRONTEND)/playwright-report
