# Purpose: Drive the simulator, golden model, checker self-tests and reports.
# Parameters: PYTHON, TEST, SEED, SEEDS, WAVE and VERBOSE control commands.
# Operation: Run each target through the same Python entry point. Simulation
# and vector artifacts remain under ../sim_out.

PYTHON ?= python3
TEST ?= T01
SEED ?= 1
SEEDS ?= 10
WAVE ?= 0
VERBOSE ?= 0

TARGETS := compile run regress golden cov report selfcheck lint trace ci clean code-coverage
OPTIONS := --test $(TEST) --seed $(SEED) --seeds $(SEEDS)
OPTIONS += $(if $(filter 1,$(WAVE)),--wave) $(if $(filter 1,$(VERBOSE)),--verbose)

.PHONY: $(TARGETS)
$(TARGETS):
	$(PYTHON) regress.py $@ $(OPTIONS)
