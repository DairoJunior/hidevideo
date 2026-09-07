# The entry point for working on this repository locally.
#
# One command, `make dev`, replaces the four-step sequence in
# `deploy/local-edge/README.md`: build the SPA with the right variable set,
# build the Go image, `docker run` it with fifteen `-e` flags, bring up a second
# compose file for the edge, and export a token that is in no file. The work
# lives in `scripts/dev.py`, not here — a Makefile is a poor place for logic
# that has to wait for a health endpoint and explain what failed — so each
# target below is one line and the reasoning that matters is in that script and
# in `docs/local-development.md`.
#
# A Makefile at all, rather than only the script, because `make` is what someone
# tries first in an unfamiliar repository, and being the least surprising thing
# is most of the value of an entry point.

PYTHON ?= python3
COMPOSE_FILE := compose.dev.yml

# The origin the SPA's Content-Security-Policy must name, kept here only for the
# test target below. `scripts/dev.py` owns the value for every other purpose,
# and `tests/test_dev_compose_contract.py` asserts it agrees with the control
# plane's R2_PUBLIC_ENDPOINT_URL.
BUCKET_ORIGIN ?= http://127.0.0.1:9000

# Which service `make logs` follows. Empty means all of them.
SERVICE ?=

.DEFAULT_GOAL := help
.PHONY: help dev up down logs status reset spa test test-python test-go test-webapp

help:
	@echo "make dev     bring the whole local stack up and print where it is"
	@echo "make down    stop it, keep the data"
	@echo "make logs    follow the logs (SERVICE=hv-go-api for one of them)"
	@echo "make status  what compose thinks is running, and what actually answers"
	@echo "make reset   stop it and destroy its volumes (asks first)"
	@echo "make spa     rebuild only the SPA, then reload the edge's policy"
	@echo "make test    the Python, Go and webapp suites"

dev:
	$(PYTHON) scripts/dev.py up

# `up` as an alias, because half of the people who type `make dev` will type
# `make up` the next day.
up: dev

down:
	$(PYTHON) scripts/dev.py down

logs:
	$(PYTHON) scripts/dev.py logs $(SERVICE)

status:
	$(PYTHON) scripts/dev.py status

# Destroys the database, the object store and every uploaded video, so
# `scripts/dev.py reset` requires a typed confirmation. `make reset YES=1`
# skips it, for a script that has already asked.
reset:
	$(PYTHON) scripts/dev.py reset $(if $(YES),--yes,)

# The SPA on its own. `make dev --skip-spa` is the other half of the same pair:
# a UI change needs this and nothing else, and a backend change needs the stack
# restarted and not a five-minute Next build.
spa:
	cd webapp && HIDEVIDEO_BUCKET_ORIGIN=$(BUCKET_ORIGIN) npm run build
	docker compose -f $(COMPOSE_FILE) --env-file .env.local exec -T hv-edge nginx -s reload || true

test: test-python test-go test-webapp

test-python:
	$(PYTHON) -m pytest -q

test-go:
	cd go && go test ./...

# `npm run verify` is typecheck, build and the bundle secret-string scan, which
# is what CI runs. The bucket origin is set for it deliberately: verify performs
# a real `next build`, so without it the export and
# `deploy/local-edge/spa-headers.inc` are both rewritten with a policy that has
# no bucket in `connect-src` — and a running stack silently loses its result
# previews because someone ran the tests.
test-webapp:
	cd webapp && HIDEVIDEO_BUCKET_ORIGIN=$(BUCKET_ORIGIN) npm run verify
