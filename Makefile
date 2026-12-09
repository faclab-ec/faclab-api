# Makefile generated with pymakefile
help:
	@grep -E '^[A-Za-z0-9_.-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "[36m%-30s[0m %s\n", $$1, $$2}'

build:  ## Build the docker image
	docker compose build

start:
	docker compose up -d

dev: 
	docker compose up -d && docker rm -f api && docker compose run --rm -p 3000:3000 api

down:  ## Stop the docker containers
	docker compose down

test:  ## Run tests
	docker compose run --no-deps --rm api pytest --cov='src'

test-integration:  ## Run the Postgres integration tests on a throwaway <db>_test database, with the roles of .env
	docker compose run --rm -e IMPORT_VOLUME_ROWS api sh -c 'DB="$${DATABASE_URL##*/}_test"; \
		TEST_DATABASE_URL="$${DATABASE_URL_ADMIN%/*}/$$DB" \
		TEST_DATABASE_URL_APP="$${DATABASE_URL%/*}/$$DB" \
		TEST_DATABASE_URL_WORKER="$${DATABASE_URL_WORKER%/*}/$$DB" \
		TEST_DATABASE_URL_MIGRATIONS="$${DATABASE_URL_MIGRATIONS%/*}/$$DB" \
		TEST_DATABASE_URL_MONITOR="$${DATABASE_URL_MONITOR:+$${DATABASE_URL_MONITOR%/*}/$$DB}" \
		pytest tests/integration/postgres $(args)'

lint:  ## Fix linter errors
	source .venv/bin/activate && ruff check --fix . && ruff format .

public-openapi:  ## Write docs/public-api/openapi-v1.json and the webhooks' JSON Schemas, the public contract, from the code
	OTEL_ENABLED=false .venv/bin/python -m src.public_api.infra.openapi
	OTEL_ENABLED=false .venv/bin/python -m src.webhooks.infra.contracts

public-openapi-invoicing:  ## Copy faclab-invoicing's public OpenAPI (../faclab-invoicing) for the docs page /docs/public: d=<its checkout>
	mkdir -p docs/public-api/invoicing
	cp $(or $(d),../faclab-invoicing)/docs/public-api/openapi-v1.json docs/public-api/invoicing/openapi-v1.json

typecheck:  ## Type check with ty
	source .venv/bin/activate && ty check

db-roles:  ## Create or update the database roles and the database (idempotent; before `make upgrade`)
	docker compose run --no-deps --rm api python -m src.shared.infra.db_roles

migrations:  ## Create a new migration with Alembic
	docker compose run --no-deps --rm api alembic revision --autogenerate -m "$(m)"

upgrade:  ## Apply all pending migrations with Alembic
	docker compose run --no-deps --rm api alembic upgrade head

downgrade:  ## Downgrade the database to the previous migration
	docker compose run --no-deps --rm api alembic downgrade $(d)

seed:  ## Seed the database with test data
	docker compose run --rm api python -m scripts.seed

seed-admin:  ## Bootstrap the default tenant and its first admin (idempotent)
	docker compose run --rm api python -m src.auth.seed

provision-tenant:  ## Create a tenant and its first admin (idempotent): args="--ruc ... --legal-name ... --admin-username ... --admin-email ... [--plan CODE] [--trial-days N]"
	docker compose run --rm -e PROVISION_ADMIN_PASSWORD api python -m src.tenancy.provision $(args)

sandbox:  ## Sandbox company with made-up data, optionally an integration client (refuses outside the sandbox): args="--ruc ... --legal-name ... --admin-username ... --admin-email ... [--client-name ...] [--reset]"
	docker compose run --rm -e PROVISION_ADMIN_PASSWORD api python -m scripts.sandbox $(args)

purge-idempotency-keys:  ## Delete the Idempotency-Key rows older than IDEMPOTENCY_KEY_RETENTION_HOURS now (the worker does it hourly)
	docker compose run --rm api python -m src.shared.infra.idempotency.purge

worker:  ## Run the worker (outbox relay, Kafka consumer, purges) in the foreground
	docker compose rm -sf worker && docker compose run --rm worker

plans:  ## Plans and subscriptions of the platform (S8.4): args="plans" | "plan-create CODE --name ..." | "subscription --ruc ..." | "subscription-set --ruc ... --status suspended --by <who>"
	docker compose run --rm api python -m src.subscriptions.cli $(args)

platform:  ## Operators of the platform console (S8.5): args="operators" | "operator-create --username ana --email ana@faclab.ec --by <who>" (no company; asks the password) | "operator-add --username ana --by <who>" | "operator-remove --username ana --by <who>" | "password-reset --username ana --by <who>" (a forgotten operator password; asks it, audited) | "two-factor-reset --username ana --by <who>" (S9.5, audited)
	docker compose run --rm -e OPERATOR_PASSWORD api python -m src.platform_console.cli $(args)

offboard-tenant:  ## Termination of a company (S8.7): args="plan|start|cancel --ruc R --by <who>" | "anonymize --ruc R --by <who> [--execute] [--skip-grace]" | "purge --ruc R --by <who> --confirm-ruc R [--execute]"
	docker compose run --rm api python -m src.data_protection.cli $(args)

outbox-failed:  ## List the outbox messages that failed (every tenant)
	docker compose run --rm api python -m src.background.cli outbox-failed

outbox-retry:  ## Put failed outbox messages back in the queue: ids="1 2" (or ids=--all) by=<who>
	docker compose run --rm api python -m src.background.cli outbox-retry $(ids) --by "$(by)"

dead-letters:  ## List the consumer's pending dead letters (every tenant)
	docker compose run --rm api python -m src.background.cli dead-letters

reprocess-dead-letter:  ## Process a dead letter again: id=<id> by=<who>
	docker compose run --rm api python -m src.background.cli dead-letter-reprocess $(id) --by "$(by)"
