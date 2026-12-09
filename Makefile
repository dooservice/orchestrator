.PHONY: help core install clean test lint lint-fix format format-check typecheck imports docs check \
        docker-build docker-push bump bump-patch bump-minor bump-major

.DEFAULT_GOAL := help

UV       := uv
RUFF     := ruff
REGISTRY := ghcr.io
OWNER    := dooservice

ORCH_IMAGE := $(REGISTRY)/$(OWNER)/orchestrator

GREEN  := \033[0;32m
YELLOW := \033[1;33m
CYAN   := \033[0;36m
RED    := \033[0;31m
NC     := \033[0m

CURRENT_CORE    = $(shell grep -m1 'github.com/dooservice/core' pyproject.toml | sed 's/.*tag = "//;s/".*//')
CURRENT_VERSION = $(shell grep '^version' pyproject.toml | sed 's/version = "//;s/"//')

help:
	@echo "$(GREEN)dooservice orchestrator — Development Commands$(NC)\n"
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / \
	    {printf "  $(YELLOW)%-18s$(NC) %s\n", $$1, $$2}' $(MAKEFILE_LIST)
	@echo "\n$(CYAN)Current version: $(CURRENT_VERSION) · core $(CURRENT_CORE)$(NC)"

install: ## Install dependencies
	$(UV) sync

clean: ## Remove caches
	rm -rf .pytest_cache .ruff_cache .mypy_cache
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

test: ## Run tests
	$(UV) run pytest -q -n auto

lint: ## Run ruff linter
	$(UV) run $(RUFF) check src tests tools

lint-fix: ## Auto-fix lint issues
	$(UV) run $(RUFF) check --fix src tests tools

format: ## Format code
	$(UV) run $(RUFF) format src tests tools

format-check: ## Check formatting without changes
	$(UV) run $(RUFF) format --check src tests tools

typecheck: ## Run basedpyright
	$(UV) run basedpyright src tests tools

imports: ## Check the import contracts between modules (pyproject [tool.importlinter])
	$(UV) run lint-imports

docs: ## Rewrite docs/MODULES.md and the generated part of docs/ARCHITECTURE.md from the code
	$(UV) run python -m tools.architecture

check: lint format-check typecheck imports test ## Everything CI runs before a release

serve: ## Run the API server locally
	$(UV) run python -m dooservice_orchestrator serve

migrate: ## Apply pending migrations
	$(UV) run python -m dooservice_orchestrator migrate

core: ## Move every core package to one tag and lock: make core VERSION=3.17.0
	@[ "$(VERSION)" != "" ] || { echo "$(RED)Set VERSION: make core VERSION=3.17.0$(NC)"; exit 1; }
	@git ls-remote --exit-code --tags https://github.com/dooservice/core "refs/tags/$(VERSION)" >/dev/null || { \
	    echo "$(RED)Core $(VERSION) is not tagged; release it first$(NC)"; exit 1; }
	@sed -i '/github.com\/dooservice\/core/s/tag = "[^"]*"/tag = "$(VERSION)"/' pyproject.toml
	@$(UV) lock -q
	@echo "$(GREEN)✓ Core $(CURRENT_CORE) → $(VERSION) in pyproject.toml and uv.lock$(NC)"

baseline: ## Stamp the initial migration on a pre-migration (v1) database
	$(UV) run python -m dooservice_orchestrator baseline

docker-build: ## Build Docker image (VERSION required)
	docker build -f Dockerfile \
	    -t $(ORCH_IMAGE):$(VERSION) \
	    -t $(ORCH_IMAGE):latest .

docker-push: ## Push image to ghcr.io (VERSION required)
	docker push $(ORCH_IMAGE):$(VERSION)
	docker push $(ORCH_IMAGE):latest

bump-patch: ## Bump patch version (1.0.0 → 1.0.1) and release
	@CURRENT=$(CURRENT_VERSION) ; \
	 MAJOR=$$(echo $$CURRENT | cut -d. -f1) ; \
	 MINOR=$$(echo $$CURRENT | cut -d. -f2) ; \
	 PATCH=$$(echo $$CURRENT | cut -d. -f3) ; \
	 NEW="$$MAJOR.$$MINOR.$$((PATCH+1))" ; \
	 echo "$(CYAN)Bumping $$CURRENT → $$NEW$(NC)" ; \
	 $(MAKE) bump VERSION=$$NEW

bump-minor: ## Bump minor version (1.0.0 → 1.1.0) and release
	@CURRENT=$(CURRENT_VERSION) ; \
	 MAJOR=$$(echo $$CURRENT | cut -d. -f1) ; \
	 MINOR=$$(echo $$CURRENT | cut -d. -f2) ; \
	 NEW="$$MAJOR.$$((MINOR+1)).0" ; \
	 echo "$(CYAN)Bumping $$CURRENT → $$NEW$(NC)" ; \
	 $(MAKE) bump VERSION=$$NEW

bump-major: ## Bump major version (1.0.0 → 2.0.0) and release
	@CURRENT=$(CURRENT_VERSION) ; \
	 MAJOR=$$(echo $$CURRENT | cut -d. -f1) ; \
	 NEW="$$((MAJOR+1)).0.0" ; \
	 echo "$(CYAN)Bumping $$CURRENT → $$NEW$(NC)" ; \
	 $(MAKE) bump VERSION=$$NEW

bump: ## Release a specific version: make bump VERSION=1.2.0
	@[ "$(VERSION)" != "" ] || { echo "$(RED)Set VERSION: make bump VERSION=1.2.0$(NC)"; exit 1; }
	@grep -q "## \[$(VERSION)\]" CHANGELOG.md || { \
	    echo "$(RED)Add ## [$(VERSION)] section to CHANGELOG.md before releasing$(NC)"; exit 1; }
	@git fetch -q origin main
	@[ -z "$$(git rev-list origin/main..HEAD)" ] || { \
	    echo "$(RED)Local branch is ahead of origin/main; a release must add nothing but its own bump:$(NC)" ; \
	    git log --oneline origin/main..HEAD ; \
	    echo "$(RED)Push or drop those commits, then release.$(NC)" ; exit 1 ; }
	@git diff --quiet -- . ':!pyproject.toml' && git diff --cached --quiet -- . ':!pyproject.toml' || { \
	    echo "$(RED)There are changes that are not committed; the tag would build without them:$(NC)" ; \
	    git status --short -- . ':!pyproject.toml' ; \
	    echo "$(RED)Commit and push them, then release.$(NC)" ; exit 1 ; }
	@CI=$$(gh run list --workflow ci.yml --commit "$$(git rev-parse HEAD)" --json conclusion -q '[.[].conclusion] | if index("success") then "success" else (.[0] // "none") end') ; \
	 [ "$$CI" = success ] || { \
	    echo "$(RED)CI has not passed on $$(git rev-parse --short HEAD) ($$CI); the release does not run the tests again.$(NC)" ; \
	    echo "$(RED)Run it: gh workflow run ci.yml --ref main$(NC)" ; exit 1 ; }
	sed -i 's/^version = .*/version = "$(VERSION)"/' pyproject.toml
	$(UV) lock -q
	git add pyproject.toml uv.lock
	git diff --cached --quiet || git commit -m "chore: bump orchestrator to $(VERSION)"
	git tag $(VERSION)
	git push origin HEAD:main
	git push origin $(VERSION)
	@echo "$(GREEN)✓ Orchestrator v$(VERSION) tagged — CI will build and push Docker image$(NC)"
