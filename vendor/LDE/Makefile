# LDE — Light Desktop Environment (оболочка ZenOS на Sway/wlroots).
.DEFAULT_GOAL := help

PYTHON ?= python3
PREFIX ?= /usr/local
DESTDIR ?=
DIST ?= dist
VERSION := $(shell $(PYTHON) -c 'import lde; print(lde.__version__)' 2>/dev/null || echo 1.0.0)

.PHONY: help test test-fast lint render preview install dist size clean

help:
	@printf '%s\n' \
	  'LDE $(VERSION) — лёгкая оболочка рабочего стола для ZenOS' \
	  '' \
	  '  make test        Все тесты + проверка синтаксиса + размер зависимостей' \
	  '  make test-fast   Только модульные тесты' \
	  '  make render      Скриншоты интерфейса в build/shots/' \
	  '  make preview     Интерактивное превью в браузере (порт 8088)' \
	  '  make install     Установка в $(PREFIX) (DESTDIR для упаковки)' \
	  '  make dist        Архив с оболочкой в $(DIST)/' \
	  '  make size        Измерить размер зависимостей LDE' \
	  '  make clean       Удалить сгенерированное'

test: test-fast lint size

test-fast:
	$(PYTHON) -m unittest discover -s tests -p 'test_lde_*.py' -v

lint:
	$(PYTHON) -m py_compile \
		lde/*.py lde/render/*.py lde/shell/*.py lde/system/*.py lde/backends/*.py
	sh -n bin/lde-shell bin/lde-preview bin/lde-settings bin/lde-timezone install.sh
	$(PYTHON) tools/check_interface.py

render:
	$(PYTHON) tools/render_shots.py --outdir build/shots

preview:
	$(PYTHON) -m lde.cli --preview

install:
	PREFIX='$(PREFIX)' DESTDIR='$(DESTDIR)' ./install.sh

dist:
	$(PYTHON) tools/make_dist.py --output '$(DIST)/lde-$(VERSION).tar.gz'

size:
	$(PYTHON) tools/measure_size.py

clean:
	rm -rf build dist
	find . -name '__pycache__' -type d -prune -exec rm -rf {} +
