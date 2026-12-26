"""Build photos and videos of a model repo, cleaned for the public app. Used by publish.py --photos.

Originals: <model repo>/build_photos/2026-12-28 first hull print.jpg - git-ignored, never published: they hold GPS and phone data.
The name gives the date and the caption; " (2)" at the end tells files with the same caption apart, "[sound]" keeps a video's sound.
Clean copies: <model repo>/.cache/build_photos/, named after a hash of the original:
    <id>.webp / <id>.mp4    rebuilt from the pixels / re-encoded, no metadata
    <id>_s.webp             small picture for the list
    <id>_review.webp        video only, not published: frames over its whole length, to look for faces, addresses, ...
Every clean file is checked again before it is used: anything besides picture and sound data stops the run.
"""
import hashlib
import io
import json
import re
import subprocess
from pathlib import Path

FOLDER = "build_photos"
VERSION = 1                                                 # raise it when the cleaning changes: everything is then made again
PHOTO, SMALL, VIDEO = 1600, 480, 720                        # long side, long side, short side in pixels
MAX_MB = 50                                                 # GitHub warns above it
PHOTOS, VIDEOS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}, {".mp4", ".mov", ".webm", ".mkv", ".3gp"}
NAME = re.compile(r"(\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01]))[ _]+(.*\S)")
TAGS = {"major_brand", "minor_version", "compatible_brands", "language", "handler_name", "vendor_id", "encoder"}     # written by ffmpeg itself
EMPTY = b"\0\0\0=udta\0\0\x005meta\0\0\0\0\0\0\0!hdlr\0\0\0\0\0\0\0\0mdirappl" + bytes(12) + b"\x08ilst"      # ffmpeg's list of tags with nothing in it


def run(*cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f"{cmd[0]} failed: {r.stderr.strip()[-800:]}")
    return r.stdout


def save_photo(im, side, path):
    """Only the pixels go on: turned upright, in sRGB, in a new image that knows nothing of the old file."""
    from PIL import Image, ImageCms, ImageOps
    icc = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im)
    if icc and im.mode == "RGB":
        im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)), ImageCms.createProfile("sRGB"))
    im = im.convert("RGB")
    im.thumbnail((side, side), Image.LANCZOS)
    im = Image.frombytes("RGB", im.size, im.tobytes())
    im.save(path, "WEBP", quality=82)
    return im.size


def probe(path):
    return json.loads(run("ffprobe", "-v", "error", "-show_format", "-show_streams", "-show_chapters", "-of", "json", str(path)))


def check_photo(path):
    data, at, chunks = path.read_bytes(), 12, set()
    while at + 8 <= len(data):
        chunks.add(data[at:at + 4])
        n = int.from_bytes(data[at + 4:at + 8], "little")
        at += 8 + n + n % 2
    if data[:4] != b"RIFF" or at != len(data) or chunks != {b"VP8 "}:
        raise SystemExit(f"{path.name}: more than a picture in the clean file: {sorted(chunks)}")


def check_video(path, sound):
    p, data = probe(path), path.read_bytes()
    kinds = [s["codec_type"] for s in p["streams"]]
    tags = set(p["format"].get("tags", {})).union(*(s.get("tags", {}) for s in p["streams"]))
    at, boxes = 0, {}
    while at + 8 <= len(data):
        n = int.from_bytes(data[at:at + 4], "big")
        n = int.from_bytes(data[at + 8:at + 16], "big") if n == 1 else n or len(data) - at
        if n < 8:
            break
        boxes[data[at + 4:at + 8]] = data[at:at + n]
        at += n
    left = [w for w in (b"udta", b"meta", b"loci", b"\xa9xyz", b"uuid") if w in boxes.get(b"moov", b"").replace(EMPTY, b"", 1)]
    if kinds not in (["video"], ["video", "audio"] if sound else ["video"]) or p["chapters"] or tags - TAGS or left \
            or at != len(data) or set(boxes) - {b"ftyp", b"moov", b"free", b"mdat"}:
        raise SystemExit(f"{path.name}: more than picture and sound in the clean file: {kinds} {sorted(tags - TAGS)} {left} {sorted(boxes)}")


def frames(src, vf, path):
    """One picture made of a video by an ffmpeg filter."""
    from PIL import Image
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vf", vf, "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True)
    if r.returncode or not r.stdout:
        raise SystemExit(f"{src.name}: no frame: {r.stderr.decode()[-400:]}")
    return save_photo(Image.open(io.BytesIO(r.stdout)), 1600 if path.stem.endswith("review") else SMALL, path)


def clean_photo(src, out, key):
    from PIL import Image
    if src.suffix.lower() in (".heic", ".heif"):
        try:
            import pillow_heif
        except ImportError:
            raise SystemExit(f"{src.name}: HEIC needs `uv pip install pillow-heif`, or export the photo as JPG")
        pillow_heif.register_heif_opener()
    with Image.open(src) as im:
        size = save_photo(im, PHOTO, out / f"{key}.webp")
        save_photo(im, SMALL, out / f"{key}_s.webp")
    return size


def clean_video(src, out, key, sound):
    dest = out / f"{key}.mp4"
    has_sound = sound and any(s["codec_type"] == "audio" for s in probe(src)["streams"])
    scale = f"scale='if(gt(iw,ih),-2,min({VIDEO},trunc(iw/2)*2))':'if(gt(iw,ih),min({VIDEO},trunc(ih/2)*2),-2)'"
    run("ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", *(["-map", "0:a:0", "-c:a", "aac", "-b:a", "96k"] if has_sound else ["-an"]),
        "-sn", "-dn", "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-vf", scale, "-fpsmax", "30", "-c:v", "libx264", "-crf", "26",
        "-preset", "slow", "-pix_fmt", "yuv420p", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", "-movflags", "+faststart", str(dest))
    seconds = float(probe(dest)["format"]["duration"])
    frames(dest, "thumbnail=30", out / f"{key}_s.webp")
    frames(dest, f"fps={24 / max(seconds, 12):.4f},scale=400:-2,tile=6x4", out / f"{key}_review.webp")
    v = probe(dest)["streams"][0]
    return v["width"], v["height"]


def prepare(repo):
    """Clean everything in build_photos/ that is not clean yet; returns (folder of the clean files, items for build.json, newest first)."""
    folder, out = Path(repo) / FOLDER, Path(repo) / ".cache" / FOLDER
    if not folder.is_dir():
        raise SystemExit(f"no {folder}")
    files = sorted(f for f in folder.iterdir() if f.is_file() and not f.name.startswith("."))
    wrong = [f.name for f in files if f.suffix.lower() not in PHOTOS | VIDEOS or not NAME.fullmatch(f.stem)]
    if wrong:
        raise SystemExit("name these like `2026-12-28 first hull print.jpg` (photo or video), the name becomes date and caption:\n  " + "\n  ".join(wrong))
    out.mkdir(parents=True, exist_ok=True)
    items = {}
    for f in files:
        date, text = NAME.fullmatch(f.stem).groups()
        video, sound = f.suffix.lower() in VIDEOS, "[sound]" in text
        text = re.sub(r"\s*\(\d+\)$", "", text.replace("[sound]", "").strip()).strip().replace("_", " ")
        key = hashlib.sha256(f"{VERSION} {sound} ".encode() + f.read_bytes()).hexdigest()[:12]
        names, note = [f"{key}.mp4" if video else f"{key}.webp", f"{key}_s.webp"], out / f"{key}.json"
        if not note.exists() or not all((out / n).exists() for n in names):
            print(f"cleaning {f.name}")
            size = clean_video(f, out, key, sound) if video else clean_photo(f, out, key)
            note.write_text(json.dumps(size))
        for n in names:
            check_video(out / n, sound) if n.endswith(".mp4") else check_photo(out / n)
        size, n = json.loads(note.read_text()), (out / names[0]).stat().st_size
        if n > MAX_MB * 1e6:
            raise SystemExit(f"{f.name}: {n / 1e6:.0f} MB after cleaning, more than {MAX_MB}: cut it shorter")
        items.setdefault(key, dict(file=names[0], small=names[1], width=size[0], height=size[1], bytes=n, date=date, text=text[:1].upper() + text[1:]))
    return out, sorted(items.values(), key=lambda i: i["date"], reverse=True)
