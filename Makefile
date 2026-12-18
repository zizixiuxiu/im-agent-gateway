.PHONY: install format lint typecheck test serve benchmark check

install:
	uv sync --extra dev

format:
	uv run ruff format src tests

lint:
	uv run ruff check src tests

typecheck:
	uv run mypy src

test:
	uv run pytest --cov=imgw --cov-report=term-missing

benchmark:
	uv run imgw benchmark --config config

serve:
	uv run imgw serve --config config --host 127.0.0.1 --port 8090

check: lint typecheck test benchmark
