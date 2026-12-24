"""Fingerprint of a model repo's committed build inputs. Standard library + git only: the GitHub Action runs it before
installing anything, to see whether the published model already belongs to these sources.

    python fingerprint.py [model repo]      # print it
"""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

EXPORT_VERSION = 2          # raise it when the exporter's output changes: every project is then exported again


def git(repo, *args, **kw):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, **kw).stdout


def is_input(path):
    """Whether a file of the repo can change the exported model."""
    if path.startswith(("tools/", "docs/", "reference/photos/")) or path.endswith(".md"):
        return False
    return path.endswith(".py") or path == "requirements.txt" or path.startswith(("reference/", "assets/"))


def settings_text(repo):
    """The committed viewer.py: files whose path it names in quotes (its picture, a tool it uses) are inputs too."""
    try:
        return git(repo, "show", "HEAD:viewer.py")
    except subprocess.CalledProcessError:
        return ""


def fingerprint(repo):
    """Hash of the inputs as committed in HEAD."""
    named = settings_text(repo)
    h = hashlib.sha256(f"export {EXPORT_VERSION}\n".encode())
    for line in git(repo, "ls-tree", "-r", "-z", "HEAD").split("\0"):
        if line:
            meta, path = line.split("\t", 1)
            if is_input(path) or f'"{path}"' in named:
                h.update(f"{meta.split()[2]} {path}\n".encode())
    return h.hexdigest()[:12]


def uncommitted(repo):
    """Build inputs that differ from HEAD (changed, staged, new)."""
    named = settings_text(repo)
    out = git(repo, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    return sorted(e[3:] for e in out.split("\0") if e and (is_input(e[3:]) or f'"{e[3:]}"' in named))


def slug(repo):
    """Project name in links and folders: the GitHub repo's name in lower case (the folder's without a remote)."""
    try:
        name = git(repo, "remote", "get-url", "origin").strip().rstrip("/").removesuffix(".git").split("/")[-1]
    except subprocess.CalledProcessError:
        name = Path(repo).resolve().name
    return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")


if __name__ == "__main__":
    print(fingerprint(sys.argv[1] if len(sys.argv) > 1 else "."))
