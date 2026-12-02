#include <calypsi/stubs.h>
#include <stdint.h>
#include <aim65neo/monitor.h>

extern uint8_t _InitialDBR;
extern void _neo_exit_restore(int exitCode);

void _Stub_exit(int exitCode) {
  if (_InitialDBR == 0x1Fu) {
    _neo_exit_restore(exitCode);
  }
  neo_warm_start();
}
