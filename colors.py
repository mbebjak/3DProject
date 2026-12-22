"""Display colours (design view) and filaments / materials (as printed) per part or print piece.

All tables match an exact name, else the longest key that is a prefix of it ("cab" covers "cab_front")."""

# design colours: part / print-piece name -> hex
COLORS = {
    "hw": "#d4d8dc",          # M2 stainless screws (parts/hardware.py, hw_<use>)
}
DEFAULT = "#b0b0b0"
ALPHAS = {}                   # see-through parts: name -> 0..1


def _lookup(table, name, default):
    n = name.lower()
    if n in table:
        return table[n]
    keys = [k for k in table if n.startswith(k + "_")]
    return table[max(keys, key=len)] if keys else default


def styled(name: str) -> bool:
    """Whether the colour table names this part (children of bought compounds are styled only then)."""
    return _lookup(COLORS, name, None) is not None


def color_for(name: str) -> str:
    return _lookup(COLORS, name, DEFAULT)


def alpha_for(name: str) -> float:
    return _lookup(ALPHAS, name, 1.0)


# ------------------------------------------------------------------ as printed (viewer Studio mode)
# The viewer's Studio tab (and the README image) shows each part in the filament it is made of; the
# same table groups the printed pieces into print plates (tools/slice.py) and BOM.md "Filaments".
# hex: the maker's colour code where it publishes one; metalness / roughness: look of the surface.
# density: name of a params constant for non-PETG filaments.
# preset: Bambu Studio filament preset (system or the user's own); a "<preset> <n> nozzle" variant is
# used for other nozzles when it exists.
# These are the filaments the user already has presets / experience with; add new ones as chosen.
FILAMENTS = {
    "alu":   dict(name="Spectrum PETG Silver Aluminium", hex="#A1A1A0", metalness=0.45, roughness=0.35,
                  preset="Generic PETG @BBL A1M"),
    "blue":  dict(name="Bambu PETG HF Blue (33600)", hex="#002E96", metalness=0.0, roughness=0.25,
                  preset="Bambu PETG HF @BBL A1M"),
    "black": dict(name="Bambu PETG Basic Black (30105)", hex="#000000", metalness=0.0, roughness=0.3,    # HF Black: discontinued
                  preset="Bambu PETG Basic @BBL A1M 0.4 nozzle"),
    "tpu_black": dict(name="Spectrum S-Flex 90A Black (TPU)", hex="#000000", metalness=0.0, roughness=0.7,
                      density="TPU_DENSITY", preset="Spectrum S-Flex 90A"),
    "pla_red": dict(name="Bambu PLA Matte Scarlet Red (11200)", hex="#DE4343", metalness=0.0, roughness=0.8,
                    density="PLA_DENSITY", preset="Bambu PLA Matte @BBL A1M"),
}
FILAMENT_FOR = {}             # printed piece -> filament key; every printed piece needs one
# Studio looks of non-printed parts: name -> "brass" | "stainless" | "clear" (sheet)
LOOKS = {"hw": "stainless"}


def filament_for(name: str):
    """Filament key of a printed piece, or None."""
    return _lookup(FILAMENT_FOR, name, None)


def profile_for(name: str):
    """Print profile name (params.PRINT_PROFILES) of a printed piece."""
    import params as P
    return _lookup(P.PRINT_PROFILE_FOR, name, "standard")


def nozzle_for(name: str):
    import params as P
    return _lookup(P.PRINT_NOZZLE_FOR, name, P.PRINT_SLICER["nozzle"])


_MAT = {}


def material_for(name: str):
    """bd_materials FinishedMaterial for the Studio look of a part, or None (keeps its colour)."""
    key = _lookup(LOOKS, name, None) or filament_for(name)
    if key is None:
        return None
    if key not in _MAT:
        from bd_materials import metals, plastics
        if key == "brass":
            _MAT[key] = metals.brass()
        elif key == "stainless":
            _MAT[key] = metals.stainless()
        elif key == "clear":
            # see-through tint instead of glass transmission (that renders opaque white against the
            # README picture's transparent background)
            m = plastics.pmma(color="clear", thickness_mm=1.2)
            m.pbr = m.pbr.override(color=(0.75, 0.85, 0.92), transmission=0.0, opacity=0.3,
                                   transparent=True, roughness=0.05)
            _MAT[key] = m
        else:
            f = FILAMENTS[key]
            m = plastics.petg(color=f["hex"])
            m.pbr = m.pbr.override(metalness=f["metalness"], roughness=f["roughness"])
            _MAT[key] = m
    return _MAT[key]
