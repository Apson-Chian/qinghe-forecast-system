PY ?= python3
VENV := $(shell [ -x .venv/bin/python ] && echo .venv/bin/python || echo $(PY))

.PHONY: mock-model mock-app run-model run-app test golden run contracts

run:
	$(VENV) scripts/run_local.py

contracts:
	$(VENV) scripts/export_contracts.py --check

mock-model:
	$(VENV) mocks/mock_model.py

mock-app:
	$(VENV) mocks/mock_app.py

run-model:
	$(VENV) -m uvicorn app.main:app --app-dir services/model --host 0.0.0.0 --port 8001

run-app:
	$(VENV) -m uvicorn app.main:app --app-dir services/app --host 0.0.0.0 --port 8000

test:
	$(VENV) -m pytest services/model/tests -q && $(VENV) -m pytest services/app/tests -q

golden:
	$(VENV) scripts/golden_check.py
