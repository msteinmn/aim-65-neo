#!/usr/bin/env python3
"""Parse Quartus II 13.0sp1 reports and fail on timing, latch, or fit regressions."""

import re
import sys
from pathlib import Path

BLD = Path("build/cpld")
STA_RPT = BLD / "AIM65_CPLD.sta.rpt"
MAP_RPT = BLD / "AIM65_CPLD.map.rpt"
FIT_RPT = BLD / "AIM65_CPLD.fit.rpt"

MIN_OSCIN_FMAX_MHZ = 16.0
ALLOWED_LATCHES = {f"addr_high_latch[{i}]" for i in range(8)}
MAX_LES = 570


def parse_quartus_tables(text: str, title_re: str):
    """Yield (title, rows) for every Quartus report table matching title_re."""
    lines = text.splitlines()
    pat = re.compile(rf"^;\s*({title_re})\s*;$")
    i = 0
    while i < len(lines):
        m = pat.match(lines[i].strip())
        if not m:
            i += 1
            continue
        title = m.group(1).strip()
        i += 1
        # Advance to top border +---+
        while i < len(lines) and not lines[i].lstrip().startswith("+---"):
            i += 1
        if i >= len(lines):
            break
        i += 1  # header row
        while i < len(lines) and not lines[i].lstrip().startswith("+---"):
            i += 1
        i += 1  # data rows start after header separator
        rows = []
        while i < len(lines) and not lines[i].lstrip().startswith("+---"):
            s = lines[i].strip()
            if s.startswith(";") and s.endswith(";"):
                cols = [c.strip() for c in s[1:-1].split(";")]
                rows.append(cols)
            i += 1
        yield title, rows


def main() -> int:
    errors = []

    for rpt in (STA_RPT, MAP_RPT, FIT_RPT):
        if not rpt.is_file():
            print(f"[FAIL] Missing Quartus report: {rpt}")
            return 1

    sta_text = STA_RPT.read_text(errors="replace")
    map_text = MAP_RPT.read_text(errors="replace")
    fit_text = FIT_RPT.read_text(errors="replace")

    print("=== CPLD Static Timing & Synthesis Audit ===")

    # 1. Global TimeQuest pass/fail banner
    if re.search(r"timing requirements not met", sta_text, re.IGNORECASE):
        errors.append("TimeQuest reported 'Timing requirements not met'")

    # 2. Fmax Summary
    oscin_fmax = None
    for _, rows in parse_quartus_tables(sta_text, r"(?:Slow Model |Fast Model )?Fmax Summary"):
        for cols in rows:
            if len(cols) >= 3 and cols[2] == "OSCIN":
                m = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*MHz", cols[1])
                if m:
                    oscin_fmax = float(m.group(1))
                    print(f"  [INFO] OSCIN Restricted Fmax : {oscin_fmax:.2f} MHz (min {MIN_OSCIN_FMAX_MHZ:.2f} MHz)")
                    if oscin_fmax < MIN_OSCIN_FMAX_MHZ:
                        errors.append(f"OSCIN Fmax {oscin_fmax:.2f} MHz < {MIN_OSCIN_FMAX_MHZ:.2f} MHz")
    if oscin_fmax is None:
        errors.append("Could not find OSCIN in Fmax Summary")

    # 3. Setup / Hold / Recovery / Removal Slack & TNS
    seen_sections = set()
    for title, rows in parse_quartus_tables(
        sta_text, r"(?:Slow Model |Fast Model )?(?:Setup|Hold|Recovery|Removal) Summary"
    ):
        kind = title.split()[-2]  # Setup / Hold / Recovery / Removal
        seen_sections.add(kind)
        for cols in rows:
            if len(cols) < 3:
                continue
            clk, slack_s, tns_s = cols[0], cols[1], cols[2]
            try:
                slack = float(slack_s)
                tns = float(tns_s)
            except ValueError:
                continue
            status = "OK" if (slack >= 0.0 and tns >= 0.0) else "FAIL"
            print(f"  [{status:4s}] {title:20s} | {clk:12s} | Slack={slack:7.3f} ns | TNS={tns:6.3f}")
            if slack < 0.0 or tns < 0.0:
                errors.append(f"{title} failed for {clk}: slack={slack:.3f} ns, TNS={tns:.3f}")

    for req in ("Setup", "Hold"):
        if req not in seen_sections:
            errors.append(f"Missing '{req} Summary' in {STA_RPT}")

    # 4. Inferred Latch Audit (only addr_high_latch[0..7] allowed, hazard-free)
    found_latches = set()
    for _, rows in parse_quartus_tables(map_text, r"User-Specified and Inferred Latches"):
        for cols in rows:
            if len(cols) < 3 or cols[0].startswith("Number of "):
                continue
            name, enable_sig, hazard_free = cols[0], cols[1], cols[2].lower()
            found_latches.add(name)
            if name not in ALLOWED_LATCHES:
                errors.append(f"Unexpected inferred latch: {name} (enable={enable_sig})")
            if hazard_free != "yes":
                errors.append(f"Latch {name} is NOT free of timing hazards ({hazard_free})")
    missing_latches = ALLOWED_LATCHES - found_latches
    if missing_latches:
        errors.append(f"Expected bank latches missing: {sorted(missing_latches)}")
    else:
        print(f"  [OK  ] Inferred latches      : 8/8 addr_high_latch[0..7], all hazard-free")

    # 5. Fitter Resource Summary
    m_le = re.search(r";\s*Total logic elements\s*;\s*(\d+)\s*/\s*(\d+)\s*\(\s*(\d+)\s*%\s*\)\s*;", fit_text)
    m_pin = re.search(r";\s*Total pins\s*;\s*(\d+)\s*/\s*(\d+)\s*\(\s*(\d+)\s*%\s*\)\s*;", fit_text)
    if m_le:
        used, avail, pct = int(m_le.group(1)), int(m_le.group(2)), int(m_le.group(3))
        print(f"  [OK  ] Logic elements        : {used} / {avail} ({pct}%)")
        if used > MAX_LES:
            errors.append(f"LE usage {used} exceeds {MAX_LES}")
    if m_pin:
        print(f"  [OK  ] Device pins           : {m_pin.group(1)} / {m_pin.group(2)} ({m_pin.group(3)}%)")

    if errors:
        print("\n[FAIL] CPLD timing/synthesis audit failed:")
        for err in errors:
            print(f"  - {err}")
        return 1

    print("[PASS] All TimeQuest timing, latch-hazard, and fitter checks passed!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
