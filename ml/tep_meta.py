"""Asset structure of the Tennessee Eastman Process (TEP) benchmark plant.

The variable list follows Downs & Vogel (1993), "A plant-wide industrial process
control problem", Computers & Chemical Engineering 17(3):245-255. The public
data sets have 52 columns: XMEAS(1..41) followed by XMV(1..11). The order here
is the column order of those files, which matters: ml/ reads columns by index.
"""
from __future__ import annotations

TEP_CELLS = [
    {"id": "C3A", "name": "Reaction section", "line": "L3"},
    {"id": "C3B", "name": "Separation section", "line": "L3"},
    {"id": "C3C", "name": "Online analysers", "line": "L3"},
]

TEP_UNITS = [
    {"id": "U-FEED", "name": "Feed system (streams 1-4)", "type": "Feed system", "cell": "C3A"},
    {"id": "U-RX", "name": "Reactor", "type": "Exothermic two-phase reactor", "cell": "C3A"},
    {"id": "U-COND", "name": "Condenser", "type": "Condenser", "cell": "C3A"},
    {"id": "U-SEP", "name": "Vapour-liquid separator", "type": "Separator", "cell": "C3B"},
    {"id": "U-COMP", "name": "Recycle compressor", "type": "Compressor", "cell": "C3B"},
    {"id": "U-STRIP", "name": "Product stripper", "type": "Stripper", "cell": "C3B"},
    {"id": "U-AN6", "name": "Reactor feed analyser (stream 6)", "type": "Gas chromatograph", "cell": "C3C"},
    {"id": "U-AN9", "name": "Purge gas analyser (stream 9)", "type": "Gas chromatograph", "cell": "C3C"},
    {"id": "U-AN11", "name": "Product analyser (stream 11)", "type": "Gas chromatograph", "cell": "C3C"},
]

# (tag, description, unit, asset)
_XMEAS = [
    ("XMEAS(1)", "A feed (stream 1)", "kscmh", "U-FEED"),
    ("XMEAS(2)", "D feed (stream 2)", "kg/h", "U-FEED"),
    ("XMEAS(3)", "E feed (stream 3)", "kg/h", "U-FEED"),
    ("XMEAS(4)", "A and C feed (stream 4)", "kscmh", "U-FEED"),
    ("XMEAS(5)", "Recycle flow (stream 8)", "kscmh", "U-COMP"),
    ("XMEAS(6)", "Reactor feed rate (stream 6)", "kscmh", "U-RX"),
    ("XMEAS(7)", "Reactor pressure", "kPa gauge", "U-RX"),
    ("XMEAS(8)", "Reactor level", "%", "U-RX"),
    ("XMEAS(9)", "Reactor temperature", "degC", "U-RX"),
    ("XMEAS(10)", "Purge rate (stream 9)", "kscmh", "U-SEP"),
    ("XMEAS(11)", "Product separator temperature", "degC", "U-SEP"),
    ("XMEAS(12)", "Product separator level", "%", "U-SEP"),
    ("XMEAS(13)", "Product separator pressure", "kPa gauge", "U-SEP"),
    ("XMEAS(14)", "Product separator underflow (stream 10)", "m3/h", "U-SEP"),
    ("XMEAS(15)", "Stripper level", "%", "U-STRIP"),
    ("XMEAS(16)", "Stripper pressure", "kPa gauge", "U-STRIP"),
    ("XMEAS(17)", "Stripper underflow (stream 11)", "m3/h", "U-STRIP"),
    ("XMEAS(18)", "Stripper temperature", "degC", "U-STRIP"),
    ("XMEAS(19)", "Stripper steam flow", "kg/h", "U-STRIP"),
    ("XMEAS(20)", "Compressor work", "kW", "U-COMP"),
    ("XMEAS(21)", "Reactor cooling water outlet temperature", "degC", "U-RX"),
    ("XMEAS(22)", "Separator cooling water outlet temperature", "degC", "U-COND"),
]
_XMEAS += [(f"XMEAS({23 + i})", f"Reactor feed component {c} (stream 6)", "mol%", "U-AN6")
           for i, c in enumerate("ABCDEF")]
_XMEAS += [(f"XMEAS({29 + i})", f"Purge gas component {c} (stream 9)", "mol%", "U-AN9")
           for i, c in enumerate("ABCDEFGH")]
_XMEAS += [(f"XMEAS({37 + i})", f"Product component {c} (stream 11)", "mol%", "U-AN11")
           for i, c in enumerate("DEFGH")]

_XMV = [
    ("XMV(1)", "D feed flow valve", "%", "U-FEED"),
    ("XMV(2)", "E feed flow valve", "%", "U-FEED"),
    ("XMV(3)", "A feed flow valve", "%", "U-FEED"),
    ("XMV(4)", "A and C feed flow valve", "%", "U-FEED"),
    ("XMV(5)", "Compressor recycle valve", "%", "U-COMP"),
    ("XMV(6)", "Purge valve", "%", "U-SEP"),
    ("XMV(7)", "Separator pot liquid flow valve", "%", "U-SEP"),
    ("XMV(8)", "Stripper liquid product flow valve", "%", "U-STRIP"),
    ("XMV(9)", "Stripper steam valve", "%", "U-STRIP"),
    ("XMV(10)", "Reactor cooling water flow valve", "%", "U-RX"),
    ("XMV(11)", "Condenser cooling water flow valve", "%", "U-COND"),
]

TEP_VARIABLES = []
for idx, (tag, desc, unit, asset) in enumerate(_XMEAS + _XMV):
    TEP_VARIABLES.append({
        "id": f"TEP-{tag.replace('(', '').replace(')', '')}",   # e.g. TEP-XMEAS9
        "tag": tag, "name": desc, "unit": unit, "unit_id": asset,
        "kind": "manipulated" if tag.startswith("XMV") else "measured",
        "column": idx,
    })

assert len(TEP_VARIABLES) == 52

# Fault descriptions (IDV 1-21), Downs & Vogel (1993) / Chiang et al. (2001)
TEP_FAULTS = {
    1: ("A/C feed ratio, B composition constant (stream 4)", "Step"),
    2: ("B composition, A/C ratio constant (stream 4)", "Step"),
    3: ("D feed temperature (stream 2)", "Step"),
    4: ("Reactor cooling water inlet temperature", "Step"),
    5: ("Condenser cooling water inlet temperature", "Step"),
    6: ("A feed loss (stream 1)", "Step"),
    7: ("C header pressure loss, reduced availability (stream 4)", "Step"),
    8: ("A, B, C feed composition (stream 4)", "Random variation"),
    9: ("D feed temperature (stream 2)", "Random variation"),
    10: ("C feed temperature (stream 4)", "Random variation"),
    11: ("Reactor cooling water inlet temperature", "Random variation"),
    12: ("Condenser cooling water inlet temperature", "Random variation"),
    13: ("Reaction kinetics", "Slow drift"),
    14: ("Reactor cooling water valve", "Sticking"),
    15: ("Condenser cooling water valve", "Sticking"),
    16: ("Unknown", "Unknown"),
    17: ("Unknown", "Unknown"),
    18: ("Unknown", "Unknown"),
    19: ("Unknown", "Unknown"),
    20: ("Unknown", "Unknown"),
    21: ("Valve for stream 4 fixed at steady-state position", "Constant position"),
}
