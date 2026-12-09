CXX      := c++
CXXFLAGS := -O2 -std=c++17 -Wall -Wextra -Werror -Iinclude
UNAME_S  := $(shell uname -s)

ifeq ($(UNAME_S),Darwin)
  SHLIB := build/libteensy_fpu.dylib
  SHFLAGS := -dynamiclib -fPIC
else
  SHLIB := build/libteensy_fpu.so
  SHFLAGS := -shared -fPIC
endif

.PHONY: all test shlib clean

all: test shlib

build/test_bus_sim: src/fpu_core.cpp test/test_bus_sim.cpp include/fpu_core.h include/bus_iface.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -DNEO_FPU_USE_TRDY_WAIT=0 -o $@ src/fpu_core.cpp test/test_bus_sim.cpp -lm

build/test_bus_sim_trdy: src/fpu_core.cpp test/test_bus_sim.cpp include/fpu_core.h include/bus_iface.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) -DNEO_FPU_USE_TRDY_WAIT=1 -o $@ src/fpu_core.cpp test/test_bus_sim.cpp -lm

$(SHLIB): src/fpu_core.cpp include/fpu_core.h
	@mkdir -p build
	$(CXX) $(CXXFLAGS) $(SHFLAGS) -DNEO_FPU_BUILD_SHARED -o $@ src/fpu_core.cpp -lm

test: build/test_bus_sim build/test_bus_sim_trdy
	./build/test_bus_sim
	./build/test_bus_sim_trdy

shlib: $(SHLIB)

clean:
	rm -rf build
