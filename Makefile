.PHONY: install dev test lint fmt type check collect render serve bench all clean

install:
	pip install -e .

dev:
	pip install -e ".[dev,api]"

test:
	PYTHONPATH=src pytest --cov=geointel --cov-report=term-missing

lint:
	ruff check src tests

fmt:
	ruff format src tests
	ruff check src tests --fix

type:
	mypy src

check: lint test

collect:
	geointel collect && geointel market

render:
	geointel render

serve:
	geointel serve

bench:
	geointel bench --v1-root ../geointel

all:
	geointel run all

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache dist build *.egg-info
