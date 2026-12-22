"""Design parameters. All dimensions in mm (model size).

Coordinate system (TODO: say where the origin is):
  -Y = front of the model (matches the viewer's front view),  +Z = up,
  +X = the model's own left (the right-hand side of the picture in the front view)
"""

import memlimit  # noqa: F401  hard per-process memory cap (CAD_MEM_GB, default 12)

NAME = "TODO project name"           # titles (assembly manual)
SLUG = "model"                      # file names (exports/<SLUG>.step)

# ---------------------------------------------------------------- scale
# Scale model: set the ratio (e.g. 1 / 16). Not a scale model: leave 1.
SCALE = 1


def scaled(real_mm):
    """Real dimension (mm) -> model dimension. Only for looks and proportions:
    screws, walls, clearances, bearings and bought parts keep their real size (never scaled)."""
    return real_mm * SCALE


# ---------------------------------------------------------------- printing
# Bambu Lab A1 mini, PETG, 0.4 mm nozzle (see CLAUDE.md "Manufacturing").
PRINT_BED = (180.0, 180.0, 180.0)   # build volume x, y, z
PRINT_MARGIN = 5.0                  # keep this far from the build volume limits
PRINT_MAX = tuple(v - PRINT_MARGIN for v in PRINT_BED)
PRINT_LINE_W = 0.42                 # extrusion width; walls = multiples of this
PRINT_LAYER = 0.2
PRINT_CLEARANCE = dict(sliding=0.2, tight=0.1)   # per side, for mating parts
PRINT_MAX_OVERHANG = 45.0           # deg from vertical, without supports
PRINT_MAX_BRIDGE = 15.0             # mm, longest unsupported bridge line (tools/slice.py flags longer)

# Slicer (tools/slice.py, Bambu Studio CLI): printer, plate, base process per nozzle; the filament
# preset per filament is colors.FILAMENTS["preset"]. One plate file per filament + nozzle.
PRINT_SLICER = dict(
    printer="Bambu Lab A1 mini {n} nozzle",
    bed="High Temp Plate",               # Bambu Smooth PEI (Bambu Studio calls it High Temp Plate)
    process={0.2: "0.10mm Standard @BBL A1M 0.2 nozzle", 0.4: "0.20mm Standard @BBL A1M",
             0.6: "0.30mm Standard @BBL A1M 0.6 nozzle", 0.8: "0.40mm Standard @BBL A1M 0.8 nozzle"},
    nozzle=0.4,                          # default; PRINT_NOZZLE_FOR overrides per piece
)
# Print settings per piece (Bambu process keys, set per object in the plate 3MF on top of the base
# process). mass.py's estimate for a piece without slicer data uses the same walls / infill.
PRINT_PROFILES = {
    "sturdy":   dict(wall_loops=4, top_shell_layers=6, bottom_shell_layers=5, sparse_infill_density="25%"),
    "standard": dict(wall_loops=3, top_shell_layers=5, bottom_shell_layers=4, sparse_infill_density="15%"),
    "decor":    dict(wall_loops=2, top_shell_layers=4, bottom_shell_layers=3, sparse_infill_density="8%"),
}
# printed piece -> profile (prefix match like colors.FILAMENT_FOR); anything else: "standard"
PRINT_PROFILE_FOR = {}
# pieces printed with tree supports, on top of their profile (exact names; note why for each one)
PRINT_SUPPORT_FOR = ()
PRINT_SUPPORT = dict(enable_support=1, support_type="tree(auto)", support_threshold_angle=30)
# printed piece -> nozzle mm, if not PRINT_SLICER["nozzle"] (own plate file <filament>_<nozzle>.3mf)
PRINT_NOZZLE_FOR = {}
# fixed plates per filament key (or <filament>_<nozzle> file): {key: {plate name: [pieces]}} (each
# arranged on its own plate); the rest of that filament's pieces are auto-arranged onto further plates
PRINT_PLATES = {}

# weight estimate (mass.py) for pieces the slicer hasn't weighed (sliced.json, tools/slice.py):
# solid skin (the profile's walls x line width) + sparse core at the profile's infill
PETG_DENSITY = 1.27        # g/cm^3
TPU_DENSITY = 1.21         # g/cm^3, Spectrum S-Flex 90A
PLA_DENSITY = 1.32         # g/cm^3, Bambu PLA Matte
PRINT_MASS_FACTOR = 0.93   # slicer / geometry: flow ratio, gaps between lines (calibrated on earlier prints)

# ---------------------------------------------------------------- hardware: all M2
# Hole sizes tested by the user on this printer in PETG.
M2_TAP_D = 1.75       # pilot hole, M2 screw self-taps into the plastic (1.6 cracked it)
M2_TAP_CHAMFER = 0.4  # 45° chamfer at the pilot's entry (Ø2.55) - the screw catches there to start tapping
M2_CLEAR_D = 2.2      # through / clearance hole for M2
# Stainless A2 / 304, hex drive, ISO 7380 button head; counterbores instead of countersinks.
M2_BUTTON = dict(d=3.5, k=1.1)   # ISO 7380 M2 head: diameter, height
