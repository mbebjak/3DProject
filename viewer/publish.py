"""Build a model repo and publish its 3D model for the phone app. Run with the model repo's own Python, before git push:

    .venv/bin/python ../3DProject/viewer/publish.py             # commit first; pushes to the `models` branch of 3DProject
    .venv/bin/python ../3DProject/viewer/publish.py --local     # only into app/models/, to try the app on this computer
Options: [model repo] (default: this folder), --force (export although the published model is current),
--check (only say whether it is current: exit code 0 = yes, 1 = no; needs no packages), --failed (mark the latest build
as failed, keep the last model), --text (only the description and status from README.md, see readme.py; done by itself when
the published model is current), --photos (build photos and videos, see media.py: makes clean copies and lists what
is new; publishes nothing until it is run again with --reviewed, after somebody looked at the new ones), --remote URL (default: this 3DProject's origin).

The `models` branch always has one commit: <slug>/model.json, <slug>/<fingerprint>.glb and photo (+ the previous ones, for
phones that still have the old model.json) and index.json for the start screen.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fingerprint as fp
import media
import readme

HOME = Path(__file__).resolve().parents[1]
BRANCH = "models"
INDEX_KEYS = ("slug", "title", "commit", "built", "status", "glb_bytes", "photo", "about", "progress")
NOTICE = """# 3D models

Written by `viewer/publish.py`; this branch is replaced with every build.

Copyright (c) Michal Bebjak. All rights reserved. The MIT licence of the main branch covers the code, not these models.
"""


def read(path):
    return json.loads(path.read_text()) if path.exists() else None


def write(path, data):
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


def checkout(remote, folder):
    """The models branch in a new repo at folder; returns its commit ("" = no such branch yet)."""
    fp.git(folder, "init", "-q")
    head = fp.git(folder, "ls-remote", remote, f"refs/heads/{BRANCH}").split()
    if not head:
        return ""
    fp.git(folder, "fetch", "-q", "--depth=1", remote, head[0])
    fp.git(folder, "checkout", "-q", "FETCH_HEAD")
    return head[0]


def place(folder, slug, new):
    """Put an export (folder new) into the models tree and refresh index.json."""
    dest = folder / slug
    dest.mkdir(parents=True, exist_ok=True)
    old, info = read(dest / "model.json"), read(new / "model.json")
    files = [info[k] for k in ("glb", "photo") if info.get(k)]
    before = [old[k] for k in ("glb", "photo") if old.get(k)] if old else []
    if old and old["glb"] == info["glb"] and isinstance(old.get("previous"), list):      # the same model again: what was before it stays
        before += old["previous"]
    info["previous"] = sorted({f for f in before if f not in files and (dest / f).exists()})
    for f in [*dest.glob("*.glb"), *dest.glob("*.webp")]:
        if f.name not in (*files, *info["previous"]):
            f.unlink()
    for f in files:
        shutil.copy(new / f, dest)
    write(dest / "model.json", info)
    index(folder)


def index(folder):
    infos = [read(f) for f in sorted(folder.glob("*/model.json"))]
    write(folder / "index.json", dict(schema=1, projects=[{k: i.get(k) for k in INDEX_KEYS} for i in infos]))
    (folder / "README.md").write_text(NOTICE)


def push(remote, change, message, tries=5):
    """Apply change(folder) to a fresh copy of the branch and push it as one parentless commit; again if someone was faster."""
    for n in range(tries):
        with tempfile.TemporaryDirectory() as tmp:
            old = checkout(remote, tmp)
            if change(Path(tmp)) is False:
                return False
            fp.git(tmp, "add", "-A")
            tree = fp.git(tmp, "write-tree").strip()
            commit = fp.git(tmp, "-c", "user.name=3D model publisher", "-c", "user.email=publisher@localhost", "commit-tree", tree, "-m", message).strip()
            r = subprocess.run(["git", "-C", tmp, "push", "-q", f"--force-with-lease=refs/heads/{BRANCH}:{old}", remote, f"{commit}:refs/heads/{BRANCH}"],
                               capture_output=True, text=True)
            if r.returncode == 0:
                return True
            if not any(w in r.stderr for w in ("stale info", "rejected", "cannot lock ref")):
                raise SystemExit(f"push failed: {r.stderr.strip()}")
        time.sleep(1 + n)
    raise SystemExit(f"push failed {tries} times, others kept publishing: {r.stderr.strip()}")


def put_texts(folder, slug, texts):
    """Description and status of a published model; False = not published yet or nothing new."""
    info = read(folder / slug / "model.json")
    if info is None or info == info | texts:
        return False
    write(folder / slug / "model.json", info | texts)
    index(folder)


def put_photos(folder, slug, clean, items):
    """Replace the project's build photos: <slug>/build.json + <slug>/build/."""
    dest = folder / slug / "build"
    dest.mkdir(parents=True, exist_ok=True)
    names = {i[k] for i in items for k in ("file", "small")}
    for f in dest.iterdir():
        if f.name not in names:
            f.unlink()
    for n in names:
        shutil.copyfile(clean / n, dest / n)
    write(folder / slug / "build.json", items)


def photos(repo, slug, remote, reviewed, local):
    clean, items = media.prepare(repo)
    if local:
        put_photos(HOME / "app" / "models", slug, clean, items)
        print(f"{slug}: {len(items)} build photos / videos, only on this computer")
        return
    old = published(remote, slug, "build.json") or []
    seen = clean / "to_review.json"                         # what was listed: only exactly that can be published
    if reviewed:
        if read(seen) != items:
            raise SystemExit("the photos changed since they were listed: run --photos again and look at the new ones")
        push(remote, lambda folder: put_photos(folder, slug, clean, items), f"{slug} build photos")
        print(f"{slug}: {len(items)} build photos / videos published")
        return
    write(seen, items)
    have, now = {i["file"] for i in old}, {i["file"] for i in items}
    for i in items:
        if i["file"] not in have:
            look = i["file"].replace(".mp4", "_review.webp")
            print(f"NEW      {i['date']} {i['text']}: {clean / look}" + (f" (frames of {i['file']})" if look != i["file"] else ""))
        elif i not in old:
            print(f"CAPTION  {i['date']} {i['text']}")
    for i in old:
        if i["file"] not in now:
            print(f"REMOVED  {i['date']} {i['text']}")
    print(f"{slug}: nothing new" if items == old else
          "Nothing is published yet. Look at every NEW picture (faces, addresses, labels, screens, reflections), then: publish.py --photos --reviewed")


def published(remote, slug, name="model.json"):
    with tempfile.TemporaryDirectory() as tmp:
        checkout(remote, tmp)
        return read(Path(tmp) / slug / name)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("repo", nargs="?", default=".")
    for o in ("--local", "--force", "--check", "--failed", "--text", "--photos", "--reviewed"):
        a.add_argument(o, action="store_true")
    a.add_argument("--remote")
    a = a.parse_args()
    repo, slug = Path(a.repo).resolve(), fp.slug(a.repo)
    remote = a.remote or fp.git(HOME, "remote", "get-url", "origin").strip()
    if a.failed:
        commit = fp.git(repo, "rev-parse", "HEAD").strip()[:7]

        def mark(folder):
            info = read(folder / slug / "model.json")
            if info is None:                                # never published: nothing to keep
                return False
            write(folder / slug / "model.json", info | dict(status="failed", failed_commit=commit))
            index(folder)
        print(f"{slug}: marked as failed" if push(remote, mark, f"{slug} build failed") else f"{slug}: no model published yet")
        return
    if a.photos:
        photos(repo, slug, remote, a.reviewed, a.local)
        return
    texts = readme.texts(repo, committed=not a.local)
    if a.text:
        new = (put_texts(HOME / "app" / "models", slug, texts) if a.local else
               push(remote, lambda folder: put_texts(folder, slug, texts), f"{slug} texts")) is not False
        print(f"{slug}: description and status {'updated' if new else 'unchanged'}")
        return
    if not a.local:
        if not a.check and (dirty := fp.uncommitted(repo)):
            raise SystemExit("commit these first, the model must belong to a commit:\n  " + "\n  ".join(dirty))
        if not a.force:
            now = published(remote, slug)
            current = bool(now) and now["fingerprint"] == fp.fingerprint(repo) and now["status"] == "ok"
            if current and now != now | texts:
                if a.check:
                    print(f"{slug}: the published description and status are not current")
                    raise SystemExit(1)
                push(remote, lambda folder: put_texts(folder, slug, texts), f"{slug} texts")
                print(f"{slug}: description and status updated")
            if a.check or current:
                print(f"{slug}: the published model is {'current' if current else 'not current'}")
                raise SystemExit(0 if current else 1)
    from export import export
    with tempfile.TemporaryDirectory() as tmp:
        info = export(repo, tmp)
        if a.local:
            place(HOME / "app" / "models", slug, Path(tmp))
            print(f"try it: python3 -m http.server -d {HOME / 'app'} 8080, then http://localhost:8080/#{slug}")
        else:
            push(remote, lambda folder: place(folder, slug, Path(tmp)), f"{slug} {info['commit']}")
            print(f"{slug}: published, commit {info['commit']}")


if __name__ == "__main__":
    main()
