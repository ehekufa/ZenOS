# ZenOS Linux build helpers. The bootable system is Alpine Linux x86_64.
.DEFAULT_GOAL := help

ALPINE_VERSION ?= 3.25
ALPINE_BRANCH ?= $(ALPINE_VERSION)-stable
ISO_MAX_BYTES ?= 750000000
C_OS_BASE_MAX_BYTES ?= 2000000000
PYTHON ?= python3

.PHONY: help alpine-test lde-test test alpine-iso

help:
	@printf '%s\n' \
	  'ZenOS Linux — Alpine x86_64 desktop' \
	  '  make alpine-test  Run ZenOS Alpine helper tests and syntax checks' \
	  '  make lde-test     Run the vendored LDE tests (requires Pillow)' \
	  '  make test         Run both helper and LDE regression suites' \
	  '  make alpine-iso   Build the bootable Alpine ISO (requires Alpine root or Docker)' \
	  '' \
	  'Variables: ALPINE_VERSION=$(ALPINE_VERSION) ALPINE_BRANCH=$(ALPINE_BRANCH) ISO_MAX_BYTES=$(ISO_MAX_BYTES) C_OS_BASE_MAX_BYTES=$(C_OS_BASE_MAX_BYTES)'

alpine-test:
	$(PYTHON) -m unittest discover -s tests -p 'test_alpine_*.py' -v
	$(PYTHON) -m py_compile \
		tools/alpine/prepare-kernel-config.py \
		tools/alpine/emit-build-log-annotations.py \
		tools/alpine/measure-base-size.py \
		tools/alpine/fetch-glibc-apks.py \
		tools/alpine/qemu_dualboot_smoke.py \
		tools/alpine/qemu_smoke.py \
		tools/alpine/c-os-update
	sh -n \
		tools/alpine/build-image.sh \
		tools/alpine/c-os-app-center \
		tools/alpine/c-os-install-root \
		tools/alpine/c-os-installer \
		tools/alpine/c-os-lde-session \
		tools/alpine/c-os-live-session \
		tools/alpine/c-os-packages.sh \
		tools/alpine/c-os-user-session \
		tools/alpine/c-os-sway-session \
		tools/alpine/c-os-launcher \
		tools/alpine/genapkovl-cos.sh \
		tools/alpine/mkimg.zz_c_os.sh \
		vendor/LDE/install.sh

lde-test:
	$(MAKE) -C vendor/LDE test PYTHON='$(PYTHON)'

test: alpine-test lde-test

alpine-iso:
	ALPINE_VERSION='$(ALPINE_VERSION)' \
	ALPINE_BRANCH='$(ALPINE_BRANCH)' \
	ISO_MAX_BYTES='$(ISO_MAX_BYTES)' \
	C_OS_BASE_MAX_BYTES='$(C_OS_BASE_MAX_BYTES)' \
	./tools/alpine/build-image.sh
