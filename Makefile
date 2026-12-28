.PHONY: build test test-py sim e2e fmt fmt-check clean

build:
	cmake -B build -DCMAKE_BUILD_TYPE=Release
	cmake --build build --parallel

test: build
	ctest --test-dir build --output-on-failure

test-py:
	python3 -m unittest discover -s tests -p "test_*.py"

sim: build
	./build/port/sim/body_sim build/testpattern.bmp

e2e: build
	python3 tests/e2e_sim.py

fmt:
	find core port -name '*.[ch]' -print0 | xargs -0 clang-format -i

fmt-check:
	find core port -name '*.[ch]' -print0 | xargs -0 clang-format --dry-run --Werror

clean:
	rm -rf build

.PHONY: demo test-runtime test-extensions verify privacy
demo:
	python3 examples/first_signal.py
	python3 examples/reflex_demo.py
	python3 examples/ganglion_demo.py
	python3 examples/signal_budget.py

test-runtime:
	PYTHONPATH=sdk/py:spinal-cord/runtime:. python3 -m unittest discover -s spinal-cord/tests

test-extensions:
	python3 tools/board_matrix.py
	python3 -m unittest discover -s ganglions/cloud
	python3 -m unittest discover -s port/esp32
	python3 -m unittest discover -s port/xiao_s3_lcd147

privacy:
	python3 spinal-cord/check_deployment_privacy.py --generic

verify: test test-py e2e test-runtime test-extensions demo privacy
