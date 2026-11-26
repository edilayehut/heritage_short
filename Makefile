# ==============================================================================
# Heritage Short Film Studio Pipeline Makefile
# Single Source of Truth: storyboard.json
# ==============================================================================

SHELL := /bin/bash
VENV ?= .venv
PYTHON := $(shell if [ -f $(VENV)/bin/python ]; then echo $(VENV)/bin/python; else echo python3; fi)

.PHONY: all help validate keyframes narration shots music radio film clean clean-cache setup kaggle-bundle import-kaggle

all: help

help:
	@echo "Heritage Short Studio Pipeline Commands:"
	@echo "  make validate      - Validate storyboard.json against schema/storyboard.schema.json"
	@echo "  make radio         - Build rapid preview radio_cut.mp4 (keyframes + narration + ducked music)"
	@echo "  make film          - Full end-to-end studio pipeline (builds film_16x9.mp4 and film_9x16.mp4)"
	@echo "  make keyframes     - Generate character sheet and shot keyframes (Cloudflare FLUX / fallback)"
	@echo "  make narration     - Generate per-shot audio narration (Gemini 3.8 Flash TTS / fallback)"
	@echo "  make shots         - Ingest Wan 2.2 clips or generate Ken Burns animations from keyframes"
	@echo "  make music         - Process ACE-Step candidate music or synthesize ambient highland proxy"
	@echo "  make kaggle-bundle - Package storyboard.json + keyframes into kaggle_inputs.zip for Kaggle dataset"
	@echo "  make import-kaggle - Merge kaggle_runs.jsonl into local runs.jsonl without duplicates"
	@echo "  make clean-cache   - Remove cached .hash sidecars and assembled artifacts"
	@echo "  make setup         - Install dependencies and prepare environment"

setup:
	@echo "Setting up virtual environment and dependencies..."
	@python3 -m venv $(VENV)
	@$(VENV)/bin/pip install --upgrade pip
	@$(VENV)/bin/pip install -r requirements.txt
	@if [ ! -f $(VENV)/bin/ffmpeg ]; then \
		ln -sf "$$($(VENV)/bin/python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())')" $(VENV)/bin/ffmpeg; \
	fi
	@echo "✓ Setup complete."

validate:
	@$(PYTHON) -c "from pipeline.utils import validate_storyboard; sb = validate_storyboard(); print('✓ [VALID] storyboard.json complies with schema/storyboard.schema.json (8-12 shots, all constraints satisfied).')"

keyframes: validate
	@$(PYTHON) -m pipeline.keyframes

narration: validate
	@$(PYTHON) -m pipeline.narration

shots: keyframes
	@$(PYTHON) -m pipeline.shots

music: validate
	@$(PYTHON) -m pipeline.music

radio: validate keyframes narration music
	@echo "Assembling Radio Cut..."
	@$(PYTHON) -c "from pipeline.utils import validate_storyboard; from pipeline.assemble import run_assembly; run_assembly(validate_storyboard(), radio_only=True)"
	@echo "✓ Radio cut ready at outputs/final/radio_cut.mp4"

film: validate keyframes narration shots music
	@echo "Assembling Final Films (16:9 and 9:16)..."
	@$(PYTHON) -m pipeline.assemble
	@echo "✓ Films ready at outputs/final/film_16x9.mp4 and outputs/final/film_9x16.mp4"

clean-cache:
	@echo "Purging cache sidecars and final outputs..."
	@find outputs -name "*.hash" -delete 2>/dev/null || true
	@rm -f outputs/final/*.mp4 outputs/final/*.wav outputs/final/*.srt outputs/final/*.txt 2>/dev/null || true
	@echo "✓ Cache cleared. Raw inputs and storyboard.json preserved."

kaggle-bundle: validate keyframes
	@$(PYTHON) scripts/bundle_kaggle.py

import-kaggle:
	@$(PYTHON) scripts/import_kaggle.py

clean: clean-cache
	@rm -rf outputs/narration/*.wav outputs/keyframes/*.png outputs/shots/*.mp4 2>/dev/null || true
	@echo "✓ Deep clean complete."
