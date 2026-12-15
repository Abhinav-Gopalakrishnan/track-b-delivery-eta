.PHONY: setup db-up all data db train evaluate score migrate explain plans serve test lint up down

PY ?= python
export PYTHONPATH := src

setup:            ## install pinned dependencies
	$(PY) -m pip install -r requirements-dev.txt
	$(PY) -m pip install -e . --no-deps

db-up:            ## start only PostgreSQL in Docker
	docker compose up -d db

all:              ## full pipeline: data -> db -> train -> evaluate -> migrate -> explain -> plans
	$(PY) -m delivery.cli all

data:     ; $(PY) -m delivery.cli data
db:       ; $(PY) -m delivery.cli db
train:    ; $(PY) -m delivery.cli train
evaluate: ; $(PY) -m delivery.cli evaluate
score:    ; $(PY) -m delivery.cli score
migrate:  ; $(PY) -m delivery.cli migrate
explain:  ; $(PY) -m delivery.cli explain
plans:    ; $(PY) -m delivery.cli plans
serve:    ; $(PY) -m delivery.cli serve

test:             ## unit + API smoke tests (DB tests skip if PostgreSQL is down)
	$(PY) -m pytest

lint:
	$(PY) -m ruff check src tests

up:               ## everything in Docker: db + pipeline + API on :8000
	GIT_SHA=$$(git rev-parse HEAD 2>/dev/null) docker compose up --build

down:
	docker compose down
