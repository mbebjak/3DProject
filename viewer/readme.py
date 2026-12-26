"""Short texts for a project's card on the start page, from the README.md of its repo. Standard library + git only.

    python readme.py [model repo]      # print them

about: the first sentence of the README's first paragraph. progress: the bold text of its line "**Status: ...**".
None = the README has no such text.
"""
import re
import subprocess
import sys
from pathlib import Path

import fingerprint as fp

NOT_PROSE = re.compile(r"#|!\[|\[!\[|[-+*] |\d+\. |\||>|<|```|\*[^*]|\*\*Status")     # heading, picture, list, table, quote, HTML, code, caption


def plain(text):
    """One line without Markdown marks, starting with a capital."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", " ".join(text.split()))
    text = re.sub(r"\*\*|`", "", text)
    return text[:1].upper() + text[1:]


def parse(text):
    prose = [b for b in map(str.strip, re.split(r"\n\s*\n", text)) if b and not NOT_PROSE.match(b)]
    status = re.search(r"^\*\*Status:\s*(.+?)\*\*", text, re.S | re.M)
    return dict(about=re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", plain(prose[0]))[0] if prose else None,
                progress=plain(status[1]) if status else None)


def texts(repo, committed=True):
    """From the README in HEAD, or the file as it is now."""
    try:
        return parse(fp.git(repo, "show", "HEAD:README.md") if committed else (Path(repo) / "README.md").read_text())
    except (subprocess.CalledProcessError, FileNotFoundError):
        return parse("")


if __name__ == "__main__":
    for k, v in texts(sys.argv[1] if len(sys.argv) > 1 else ".", committed=False).items():
        print(f"{k}: {v}")
