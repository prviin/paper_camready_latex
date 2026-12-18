PAPER ?= sample-manuscript
OUTDIR ?= build
# Use the matching bundler beside this Makefile or installed on PATH.
TOOLS_DIR := $(shell dirname "$(strip $(MAKEFILE_LIST))")
BUNDLER ?= $(shell if test -f "$(TOOLS_DIR)/texbundler.py"; then printf '%s' "$(TOOLS_DIR)/texbundler.py"; else printf '%s' texbundler.py; fi)

.PHONY: all paper bibs src taps clean
all paper bibs:
	@"$(BUNDLER)" --target paper --outdir "$(OUTDIR)" "$(PAPER).tex"

src taps:
	@"$(BUNDLER)" --target $@ --outdir "$(OUTDIR)" "$(PAPER).tex"

clean:
	@echo "Build intermediates are removed automatically. PDFs and submission archives are retained."
