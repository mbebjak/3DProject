"""Patch the installed ocp_viewer for this project's taste (re-run after reinstalling it).

- Onshape-style mouse: right drag = rotate, middle drag = pan, Ctrl + right drag = pan,
  wheel = zoom, left button = select only (no left-drag rotate). Trackball control mode
  (the viewer's default).
- Onshape view keys: Shift+1..7 = front, back, left, right, top, bottom, iso; F = fit all.
  The viewer's own keys stay: 1 front, 3 back, 4 left, 6 right, 8 top, 2 bottom, 5 iso,
  r fit, R reset, h help.
- Tree nodes named in COLLAPSED (the "hardware" group of M2 screws) start collapsed, whatever
  the collapse mode (the viewer only has a global one).
- Server keeps the last model and replays it to a browser that (re)registers: a reloaded tab,
  a second device (tablet on the LAN, `--host 0.0.0.0`) or a mobile page whose socket was cut
  in the background shows the model at once instead of the logo. (Only one browser gets the
  models at a time - the last one to register / report.)
- Taller object tree in glass mode (fills the window height). Width is a CLI option:
  start the viewer with `--tree_width 400`.

Idempotent; the first run keeps `.orig` copies. `--revert` restores them.
Restart the viewer and reload the browser tab afterwards.
"""

import shutil
import sys
from pathlib import Path

import ocp_viewer

PKG = Path(ocp_viewer.__file__).parent
JS = PKG / "server/static/js/three-cad-viewer.esm.js"
HTML = PKG / "server/templates/viewer.html"
SOCKETS = PKG / "server/sockets.py"
REINSTALL = "uv pip install --no-cache --link-mode copy --reinstall-package ocp-viewer -r requirements.txt"
MARK = "/*ocp-viewer-patch*/"

ONSHAPE_BUTTONS = f"{MARK}this.controls.mouseButtons = {{ LEFT: -1, MIDDLE: MOUSE.PAN, RIGHT: MOUSE.ROTATE }};"

COLLAPSED = ["hardware"]                 # tree nodes that always start collapsed

VIEWS = ["front", "rear", "left", "right", "top", "bottom", "iso"]
SHIFT_VIEW_KEYS = "({" + ", ".join(f'"Digit{i}": "{v}", "Numpad{i}": "{v}"' for i, v in enumerate(VIEWS, 1)) + "})"

PATCHES = {
    JS: [
        # button map on both control types
        ("this.controls = new CADTrackballControls(this.camera, this.domElement);",
         "this.controls = new CADTrackballControls(this.camera, this.domElement);" + ONSHAPE_BUTTONS),
        ("this.controls = new CADOrbitControls(this.camera, this.domElement);",
         "this.controls = new CADOrbitControls(this.camera, this.domElement);" + ONSHAPE_BUTTONS),
        # Ctrl + rotate drag = pan (as Shift already does)
        ('if (mouseAction === MOUSE.ROTATE && KeyMapper.get(event, "shift")) {',
         f'if (mouseAction === MOUSE.ROTATE && (KeyMapper.get(event, "shift") || event.ctrlKey)) {{{MARK}'),
        # Onshape view keys on top of the viewer's own (numpad layout on plain digits, r = fit):
        # Shift+1..7 = front, back, left, right, top, bottom, iso; F = fit. Matched on e.code.
        ("const action = KeyMapper.getActionForKey(e.key);",
         f"const action = (e.shiftKey ? {SHIFT_VIEW_KEYS}[e.code] : e.code === \"KeyF\" ? \"resize\" : null)"
         f" || KeyMapper.getActionForKey(e.key);{MARK}"),
        # holroyd (non-tumbling) rotation starts from the right button for a mouse
        ("        if (event.button !== 0)\n            return;\n"
         "        // Shift key triggers pan instead of rotation (via KeyMapper)\n"
         '        if (KeyMapper.get(event, "shift"))\n',
         f'        if (event.button !== (event.pointerType === "mouse" ? 2 : 0)){MARK}\n            return;\n'
         "        // Shift key triggers pan instead of rotation (via KeyMapper)\n"
         '        if (KeyMapper.get(event, "shift") || event.ctrlKey)\n'),
        # per-node default collapse: names in COLLAPSED stay shut when a level is opened
        ("                node.expanded = node.level < level;\n            }\n",
         "                node.expanded = node.level < level;\n            }\n"
         f"            if ({COLLAPSED!r}.includes(node.name)) node.expanded = false;{MARK}\n"),
    ],
    SOCKETS: [
        # replay the last model to a browser registering (reload / other device)
        ('''                viewer.browser = ws
                print("Info: Browser as viewer client registered")
''',
         '''                viewer.browser = ws
                print("Info: Browser as viewer client registered")
                if getattr(viewer, "last_model", None) is not None:  # ocp-viewer-patch
                    _to_browser(viewer, viewer.last_model)
'''),
        ('''    viewer.log("Received a new model")
''',
         '''    viewer.log("Received a new model")
    viewer.last_model = payload  # ocp-viewer-patch
'''),
    ],
    HTML: [
        ("    </head>",
         "        <style>.tcv_cad_tree_glass { max-height: calc(100vh - 160px) !important; }</style>"
         "<!--ocp-viewer-patch-->\n    </head>"),
    ],
}


def main():
    revert = "--revert" in sys.argv
    for path, patches in PATCHES.items():
        orig = path.with_name(path.name + ".orig")
        if revert:
            if orig.exists():
                shutil.copy2(orig, path)
                print(f"reverted {path.name}")
            continue
        text = path.read_text()
        todo = [(old, new) for old, new in patches if new not in text]     # each patch once
        if not todo:
            print(f"already patched {path.name}")
            continue
        for old, new in todo:
            n = text.count(old)
            if n != 1:
                sys.exit(f"FAIL {path.name}: anchor found {n}x (viewer version changed, or the uv cache holds a copy "
                         f"patched by another project: {REINSTALL}):\n{old}")
            text = text.replace(old, new)
        if not orig.exists():                                          # keep the pristine copy
            shutil.copy2(path, orig)
        path.unlink()        # uv hardlinks venv files to its cache: writing in place would patch every project
        path.write_text(text)
        print(f"patched {path.name} ({len(todo)} new)")


if __name__ == "__main__":
    main()
