# 3D project template

Template for a 3D-printed model designed in code with [build123d](https://github.com/gumyr/build123d) and
printed on a Bambu Lab A1 mini: build / weight / slicing pipeline, checks, viewer, assembly manual.

Start a new project (`<Name>` = its folder):

1. `cp -r 3DProject <Name> && cd <Name> && git init -b main`
2. Fill in every `TODO` (`grep -rn TODO . --exclude-dir=.venv`): `params.py`, `CLAUDE.md`, `PLAN.md`.
3. Replace this README with the project's own (keep the commands below).
4. Run the setup, then add parts: `parts/<name>.py`, listed in `build.PARTS` (contract: `build.py`).

```sh
uv venv --python 3.12 .venv && uv pip install -r requirements.txt
.venv/bin/python tools/patch_viewer.py                   # once: Onshape-style mouse and keys
.venv/bin/python -m ocp_viewer --tree_width 400          # viewer, http://localhost:3939/viewer
.venv/bin/python build.py                                # build, export, weigh, show
.venv/bin/python tools/check_all.py                      # fit / clearance checks
.venv/bin/python tools/slice.py                          # print plates, grams, printability
```

Design and manufacturing rules: [CLAUDE.md](CLAUDE.md).
