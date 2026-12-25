PY ?= python3
BACKEND = backend

.PHONY: setup data test check eval eval-locked api web mcp

setup:            ## install Python packages (free, open source)
	$(PY) -m pip install -r requirements.txt

data:             ## generate all synthetic data (seeded, repeatable)
	cd $(BACKEND) && $(PY) -m daftar.gen

test check:       ## contract checks + property tests
	cd $(BACKEND) && $(PY) -m pytest -q tests

eval:             ## dev-set scorecard (writes evals/results/), fails if a score drops > 2 points
	cd $(BACKEND) && $(PY) -m daftar.evals.run --split dev --gate

eval-locked:      ## locked test set: run only at milestones
	cd $(BACKEND) && $(PY) -m daftar.evals.run --split locked

api:              ## backend on http://localhost:8000
	cd $(BACKEND) && $(PY) -m uvicorn daftar.api.app:app --reload --port 8000

web:              ## frontend on http://localhost:3000
	cd web && npm install && npm run dev

mcp:              ## mock ERP over MCP on :8101 (wms 8102, crm 8103, mail 8104, einvoice 8105)
	cd $(BACKEND) && $(PY) -m daftar.mcp_servers.servers erp
