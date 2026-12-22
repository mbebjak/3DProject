"""Run all tools/check_*.py in parallel (one process each) and summarise.

    .venv/bin/python tools/check_all.py                    # all checks
    .venv/bin/python tools/check_all.py cab frame          # only check_cab.py, check_frame.py
    .venv/bin/python tools/check_all.py -v                  # also print every check's full output

A check passes when it exits 0 and prints no [FAIL] / [DIFF] line. The output of failing checks
is always printed in full. Slow parts named in WARM are built once first (cached on disk by
diskcache.py), so the checks don't each rebuild them. Exit code 1 if any check fails.
"""
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WARM = []        # part modules whose build() uses diskcache: built once before the checks
BAD = re.compile(r"\[(FAIL|DIFF)\]|SOME CHECKS FAILED")    # besides a non-zero exit code


def run(script):
    t = time.time()
    p = subprocess.run([sys.executable, str(script)], cwd=ROOT, capture_output=True, text=True)
    out = p.stdout + p.stderr
    ok = p.returncode == 0 and not BAD.search(p.stdout)
    last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    return script.stem, ok, time.time() - t, out, p.returncode, last


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    verbose = "-v" in sys.argv
    scripts = sorted((ROOT / "tools").glob("check_*.py"))
    scripts = [s for s in scripts if s.stem != "check_all"]
    if args:
        scripts = [s for s in scripts if s.stem.removeprefix("check_") in args or s.stem in args]
    t0 = time.time()
    if not scripts:
        sys.exit("no matching tools/check_*.py")
    for name in WARM:
        subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, '.'); "
                        f"import parts.{name} as m; m.build()"], cwd=ROOT, check=True, capture_output=True)
    with ThreadPoolExecutor(len(scripts)) as ex:
        results = list(ex.map(run, scripts))
    for name, ok, dt, out, rc, last in results:
        if verbose or not ok:
            print(f"\n===== {name} (exit {rc})\n{out.rstrip()}")
    print()
    for name, ok, dt, out, rc, last in results:
        print(f"{'OK  ' if ok else 'FAIL'} {name:20s} {dt:5.0f} s   {last[:70]}")
    bad = [r[0] for r in results if not r[1]]
    print(f"{'ALL OK' if not bad else 'FAILED: ' + ', '.join(bad)}   "
          f"({time.time() - t0:.0f} s wall)")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
