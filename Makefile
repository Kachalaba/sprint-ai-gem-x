.PHONY: format lint test typecheck setup-gemx dev-gemx benchmark-gemx

setup-gemx:
	bash scripts/setup-gemx-macos.sh

dev-gemx:
	bash scripts/sprint-ai-gemx-run.sh

benchmark-gemx:
	.venv/bin/python scripts/benchmark-gemx-live.py --duration 20

format:
	isort .
	black .

lint:
	ruff check .
	black --check .
	isort --check-only .
	mypy video_analysis --ignore-missing-imports --no-strict-optional

typecheck:
	mypy video_analysis --ignore-missing-imports --no-strict-optional

test:
	pytest
