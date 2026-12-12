.PHONY: run gui demo test build appimage clean install

PYTHON ?= .venv/bin/python

run:
	./run.sh gui

gui: run

demo:
	./run.sh --repo "$${DISTROHOPPER_DEMO_HOME:-$$HOME/.local/share/distrohopper-demo}" demo

test:
	$(PYTHON) -m pytest -q

build:
	$(PYTHON) -m compileall -q distrohopper

appimage:
	./build-appimage.sh

install:
	$(PYTHON) -m pip install -e ".[gui]"

clean:
	rm -rf build dist .build-venv .pytest_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
