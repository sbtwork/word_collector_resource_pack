#!/usr/bin/env python3
"""Build the block 2 download zip (levels 51–100).

The zip matches the installer in english_word_game: one root folder
block_02/, block_manifest.json, and media paths cutouts_webp/<id>.webp
and audio/<id>.mp3. Does not edit catalog/catalog_v1.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

MAP_SHA = "8177b5bdc5160256749c8cd5d41c5a7644bc3ba149ff80c31d4a5698f77f0e6a"
COLANDER_SHA = "218f28a8fc9799b15fc381ddbb3355968e9e89ccf44a13ec4dc112ebc1588684"
PINCUSHION_SHA = "89a8949ca33858f8def57f97af4d1fb200c5bb6cb7770a9b15ae070ab4d3bc24"

PIC_ORDER = [
    "wave_pack/cutouts_webp",
    "expert2_pack/cutouts_webp",
    "expert_pack/cutouts_webp",
    "intermediate2_pack/cutouts_webp",
    "intermediate_pack/cutouts_webp",
    "beginner_pack2/cutouts_webp",
    "beginner_pack/cutouts_webp",
    "batch4/cutouts_webp",
    "letter_fill/cutouts_webp",
]

# Kokoro af_heart folders. batch3/audio is the old gTTS set and is never used.
AUDIO_BY_DIFF = {
    "beginner": [
        "intermediate_pack/audio",
        "audio",
        "beginner_pack/audio",
        "beginner_pack2/audio",
        "master10k/audio_beginner",
        "master10k/audio_medium",
        "master10k/audio_expert",
        "expert_pack/audio",
    ],
    "medium": [
        "intermediate_pack/audio",
        "master10k/audio_medium",
        "master10k/audio_beginner",
        "master10k/audio_expert",
        "audio",
        "beginner_pack/audio",
        "beginner_pack2/audio",
        "expert_pack/audio",
    ],
    "expert": [
        "intermediate_pack/audio",
        "master10k/audio_expert",
        "master10k/audio_medium",
        "master10k/audio_beginner",
        "audio",
        "beginner_pack/audio",
        "beginner_pack2/audio",
        "expert_pack/audio",
    ],
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def csv_cell(value: str) -> str:
    if any(char in value for char in ",\"\n"):
        return '"' + value.replace('"', '""') + '"'
    return value


def find_picture(flash: Path, word_id: str) -> Path | None:
    for folder in PIC_ORDER:
        path = flash / folder / f"{word_id}.webp"
        if path.is_file():
            return path
    png = flash / "cutouts" / f"{word_id}.png"
    if png.is_file():
        return png
    return None


def find_audio(flash: Path, clips: Path | None, word_id: str, difficulty: str) -> Path | None:
    if clips is not None:
        extra = clips / f"{word_id}.mp3"
        if extra.is_file():
            return extra
    order = AUDIO_BY_DIFF.get(difficulty, AUDIO_BY_DIFF["medium"])
    for folder in order:
        path = flash / folder / f"{word_id}.mp3"
        if path.is_file():
            return path
    return None


def convert_png(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.check_call(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vf",
            "scale=512:512:force_original_aspect_ratio=decrease,"
            "pad=512:512:(ow-iw)/2:(oh-ih)/2:color=0x00000000",
            "-c:v",
            "libwebp",
            "-quality",
            "90",
            "-pix_fmt",
            "yuva420p",
            str(dest),
        ]
    )


def level_words(level_map: dict) -> list[tuple[int, str]]:
    selected = [level for level in level_map["levels"] if 51 <= level["level"] <= 100]
    numbers = [level["level"] for level in selected]
    if numbers != list(range(51, 101)):
        raise SystemExit(f"levels 51–100 are not contiguous: {numbers[:3]}…{numbers[-3:]}")
    words: list[tuple[int, str]] = []
    seen: dict[str, int] = {}
    for level in selected:
        if level.get("block") != 2:
            raise SystemExit(f"level {level['level']} is not block 2")
        ids = level["words"]
        if len(ids) != 20:
            raise SystemExit(f"level {level['level']} has {len(ids)} words, expected 20")
        for word_id in ids:
            if word_id in seen:
                raise SystemExit(f"{word_id} is in levels {seen[word_id]} and {level['level']}")
            seen[word_id] = level["level"]
            words.append((level["level"], word_id))
    if len(words) != 1000:
        raise SystemExit(f"expected 1000 words, found {len(words)}")
    return words


def build(args: argparse.Namespace) -> int:
    flash = Path(args.flash_cards)
    level_map_path = Path(args.level_map)
    out = Path(args.out)
    clips = Path(args.clips) if args.clips else None
    legacy = Path(args.legacy) if args.legacy else None
    map_bytes = level_map_path.read_bytes()
    map_sha = sha256_bytes(map_bytes)
    if map_sha != MAP_SHA:
        raise SystemExit(f"level map sha256 is {map_sha}, expected {MAP_SHA}")
    level_map = json.loads(map_bytes)
    if level_map.get("map_version") != "drawable-dec08":
        raise SystemExit("level map version is not drawable-dec08")
    words = level_words(level_map)
    if clips is not None:
        for name, expected in (("colander", COLANDER_SHA), ("pincushion", PINCUSHION_SHA)):
            path = clips / f"{name}.mp3"
            if not path.is_file():
                raise SystemExit(f"missing supplied clip {path}")
            digest = sha256_file(path)
            if digest != expected:
                raise SystemExit(f"{name}.mp3 sha256 is {digest}, expected {expected}")

    staging = Path(args.staging) / "block_02"
    if staging.exists():
        import shutil

        shutil.rmtree(staging.parent)
    (staging / "cutouts_webp").mkdir(parents=True)
    (staging / "audio").mkdir()

    missing_pictures: list[tuple[int, str]] = []
    missing_clips: list[tuple[int, str]] = []
    converted: list[tuple[int, str, str]] = []
    included: list[tuple[int, str, dict]] = []
    for level, word_id in words:
        meta = level_map["words"][word_id]
        picture = find_picture(flash, word_id)
        audio = find_audio(flash, clips, word_id, meta.get("difficulty", ""))
        if picture is None:
            missing_pictures.append((level, word_id))
        if audio is None:
            missing_clips.append((level, word_id))
        if picture is None or audio is None:
            continue
        dest_picture = staging / "cutouts_webp" / f"{word_id}.webp"
        if picture.suffix.lower() == ".png":
            convert_png(picture, dest_picture)
            converted.append((level, word_id, str(picture)))
        else:
            dest_picture.write_bytes(picture.read_bytes())
        (staging / "audio" / f"{word_id}.mp3").write_bytes(audio.read_bytes())
        included.append((level, word_id, meta))

    manifest_words = []
    looks: dict[str, list[str]] = {}
    csv_rows = [("word", "display_word", "picture")]
    audio_manifest: dict[str, str] = {}
    for _level, word_id, meta in included:
        picture_rel = f"cutouts_webp/{word_id}.webp"
        audio_rel = f"audio/{word_id}.mp3"
        picture_sha = sha256_file(staging / picture_rel)
        audio_sha = sha256_file(staging / audio_rel)
        entry = {
            "id": word_id,
            "picture": picture_rel,
            "picture_sha256": picture_sha,
            "audio": audio_rel,
            "audio_sha256": audio_sha,
        }
        if legacy is not None:
            legacy_picture = legacy / "cutouts_webp" / f"{word_id}.webp"
            legacy_audio = legacy / "audio" / f"{word_id}.mp3"
            if (
                legacy_picture.is_file()
                and legacy_audio.is_file()
                and sha256_file(legacy_picture) == picture_sha
                and sha256_file(legacy_audio) == audio_sha
            ):
                entry["also_in"] = ["intermediate-v1"]
        manifest_words.append(entry)
        if meta.get("looks_like"):
            looks[word_id] = list(meta["looks_like"])
        csv_rows.append((word_id, meta["text"], picture_rel))
        audio_manifest[word_id] = audio_rel

    manifest = {
        "block": 2,
        "version": 1,
        "map_version": "drawable-dec08",
        "levels": [51, 100],
        "words": manifest_words,
    }
    manifest_text = json.dumps(manifest, indent=1) + "\n"
    (staging / "block_manifest.json").write_text(manifest_text)
    (staging / "looks_like.json").write_text(json.dumps(looks, indent=1) + "\n")
    (staging / "audio_manifest.json").write_text(json.dumps(audio_manifest, indent=1) + "\n")
    (staging / "words.csv").write_text(
        "\n".join(",".join(csv_cell(cell) for cell in row) for row in csv_rows) + "\n"
    )

    for entry in manifest_words:
        if sha256_file(staging / entry["picture"]) != entry["picture_sha256"]:
            raise SystemExit(f"picture hash drifted for {entry['id']}")
        if sha256_file(staging / entry["audio"]) != entry["audio_sha256"]:
            raise SystemExit(f"audio hash drifted for {entry['id']}")

    out.mkdir(parents=True, exist_ok=True)
    zip_path = out / "block_02_v1.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                archive.write(path, "block_02/" + path.relative_to(staging).as_posix())
    verify_zip(zip_path, manifest_text)

    manifest_sha = sha256_bytes(manifest_text.encode())
    zip_sha = sha256_file(zip_path)
    (out / "block_manifest.json").write_text(manifest_text)
    (out / "block_manifest.json.sha256").write_text(
        f"sha256 {manifest_sha}\nbytes {len(manifest_text.encode())}\n"
    )
    (out / "block_02_v1.zip.sha256").write_text(
        f"sha256 {zip_sha}\nbytes {zip_path.stat().st_size}\n"
    )
    file_count = sum(1 for path in staging.rglob("*") if path.is_file())
    lines = [
        f"flash_cards {args.flash_cards_sha}",
        f"map_sha256 {map_sha}",
        "levels 51-100 each have 20 words; 1000 unique; no extras; every level block=2",
        f"included {len(included)}",
        f"zip_bytes {zip_path.stat().st_size}",
        f"zip_sha256 {zip_sha}",
        f"manifest_sha256 {manifest_sha}",
        f"file_count_in_zip {file_count}",
        "MISSING_PICTURES",
        format_pairs(missing_pictures),
        "MISSING_CLIPS",
        format_pairs(missing_clips),
        "PNG_CONVERTED_TO_WEBP",
        "\n".join(f"level {level}: {word_id} from {source}" for level, word_id, source in converted)
        or "(none)",
    ]
    report = "\n".join(lines) + "\n"
    (out / "report.txt").write_text(report)
    print(report)
    if missing_pictures or missing_clips:
        return 2
    if len(included) != 1000:
        raise SystemExit(f"included {len(included)}, expected 1000")
    return 0


def format_pairs(pairs: list[tuple[int, str]]) -> str:
    if not pairs:
        return "(none)"
    return "\n".join(f"level {level}: {word_id}" for level, word_id in pairs)


def verify_zip(zip_path: Path, manifest_text: str) -> None:
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        if any(not name.startswith("block_02/") or ".." in name for name in names):
            raise SystemExit("zip contains a path outside block_02/")
        packed = archive.read("block_02/block_manifest.json")
        if packed != manifest_text.encode():
            raise SystemExit("zip manifest bytes differ from the written manifest")
        manifest = json.loads(packed)
        if manifest["levels"] != [51, 100] or len(manifest["words"]) == 0:
            raise SystemExit("zip manifest levels are wrong")
        seen: set[str] = set()
        for word in manifest["words"]:
            if word["id"] in seen:
                raise SystemExit(f"repeated manifest id {word['id']}")
            seen.add(word["id"])
            for kind in ("picture", "audio"):
                digest = sha256_bytes(archive.read("block_02/" + word[kind]))
                if digest != word[kind + "_sha256"]:
                    raise SystemExit(f"{kind} hash mismatch for {word['id']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--level-map", required=True)
    parser.add_argument("--flash-cards", required=True)
    parser.add_argument("--flash-cards-sha", default="39ba631067c7bbe63eceba70bc0e5b05b34ac6cf")
    parser.add_argument("--clips", help="Directory with colander.mp3 and pincushion.mp3")
    parser.add_argument("--legacy", help="Old intermediate_pack used only for also_in")
    parser.add_argument("--out", required=True)
    parser.add_argument("--staging", default="/tmp/block02_build")
    args = parser.parse_args()
    raise SystemExit(build(args))


if __name__ == "__main__":
    main()
