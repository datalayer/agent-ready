# Copyright (c) 2025-2026 Datalayer, Inc.
#
# BSD 3-Clause License

SHELL=/bin/bash

.DEFAULT_GOAL := default

.PHONY: clean build test

default: all ## Default target is all.

help: ## display this help.
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n"} /^[a-zA-Z_-]+:.*?##/ { printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2 } /^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) } ' $(MAKEFILE_LIST)

all: clean dev ## Clean Install and Build

install:
	pip install .

dev:
	pip install ".[test,lint,typing]"

clean: ## remove what the builds make (never the sources: no git clean here)
	rm -rf dist build *.egg-info agent_ready/static tsconfig.tsbuildinfo

install-npm: ## install the web report's dependencies
	npm install

build-npm: ## build the web report into agent_ready/static
	npm run build

build: build-npm ## build the web report, then the sdist and the wheel
	pip install build
	python -m build .

test: ## run the tests
	python -m pytest tests -q

