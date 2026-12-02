"""
CPU Core Package for NWasm65-Sim.
Exposes WDC 65C02 and 65C816 implementations along with shared HaltReason enum.
"""

# Import the 65C02 core and its HaltReason definition
from .cpu_65c02 import CPU65C02, HaltReason

# Attempt to import the 65C816 core.
try:
    from .cpu_65c816 import CPU65C816
except ImportError as e:
    # Print the actual error to help debugging if needed
    print(f"DEBUG: Failed to import CPU65C816: {e}", file=__import__('sys').stderr)
    CPU65C816 = None

__all__ = ['CPU65C02', 'CPU65C816', 'HaltReason']
