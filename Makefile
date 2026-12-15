.PHONY: setup db-up all data db train evaluate score migrate explain plans serve test lint up down \
        ingest check predict-file score-file ablation rehearsal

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
ablation: ; $(PY) -m delivery.ablation

# Organiser data (set DATASET=datasets/<their>.json and SPLIT_MODE=auto first; see docs/runbook.md)
check:        ; $(PY) -m delivery.cli check $(FILES)
ingest:       ; $(PY) -m delivery.cli ingest $(FILES)
predict-file: ; $(PY) -m delivery.cli predict-file $(FILE)
score-file:   ; $(PY) -m delivery.cli score-file $(PRED) $(LABELS)

rehearsal:        ## full hackathon-day dry run on unseen data in another file layout
	bash scripts/rehearsal.sh

test:             ## unit + API smoke tests (DB tests skip if PostgreSQL is down)
	$(PY) -m pytest

lint:
	$(PY) -m ruff check src tests

up:               ## everything in Docker: db + pipeline + API on :8000
	GIT_SHA=$$(git rev-parse HEAD 2>/dev/null) docker compose up --build

down:
	docker compose down
