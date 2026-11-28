"""Export every sprite record and enemy battle animation from the ROMs.

Run from the repo root: python scripts/hd/extract_rom_sprites.py
Sheets go to local/hd/rom_sprites/<rom>/, with a catalog.json listing them.

Broken Seal sheets can be redrawn like any other: put the redrawn sheet in
local/hd/x4 under the same path below rom_sprites, for example
local/hd/x4/broken_seal/battle/sprite_400/page_000.png, and run
"hd_sprites.py pack". The Lost Age sheets are for reference only: that game
does not load HD packs yet, so "pack" skips them.
"""
from dataclasses import dataclass
from hashlib import sha1
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import battle_sprites as bs
import hd_sprites as hd
import rom_sprites as rs


@dataclass(frozen=True)
class RomLayout:
    name: str
    digest: str
    records: int
    count: int
    palette: int
    sprite_assets: int
    asset_table: int
    enemy_table: int
    enemy_count: int
    colour_tables: int
    composites: tuple


LAYOUTS = (
    RomLayout("broken_seal", rs.SHA1, rs.RECORDS, bs.RECORD_COUNT, rs.PALETTE,
              0x12FA0, 0x320000, 0x0C7420, 0xAC, bs.COLOUR_TABLES, (0x1DC, 0x1E3)),
    RomLayout("lost_age", "b500663220cb9bf56b9f8e8c0c544f1d6fa3a824",
              0x300000, 716, 0x017B10, 0x02E91C, 0x680000, 0x130D0C,
              0x183, 0x0203A8, (0x231, 0x243, 0x245, 0x247, 0x249, 0x277, 0x27E)),
)


def write_sheets(root, rom, layout, name, sprite, width, height, frames, extra):
    """Pages of 8 frames. The manifest says which ROM and how the frames were
    decoded, so "hd_sprites.py pack" can decode them again the same way."""
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    ids = list(frames)
    page_size = hd.COLUMNS * hd.ROWS
    extra = dict(extra, rom=layout.digest)
    for first in range(0, len(ids), page_size):
        hd.write_page(rom, directory, f"page_{first // page_size:03d}", sprite,
                      ids[first:first + page_size], frames, width, height,
                      palette=layout.palette, extra=extra)
    return {"sprite": sprite, "size": [width, height], "frames": len(ids),
            "sheets": (len(ids) + page_size - 1) // page_size, "folder": name}


def extract(rom, layout, source):
    root = hd.HD / "rom_sprites" / layout.name
    root.mkdir(parents=True, exist_ok=True)
    report = {"rom": source.name, "sha1": layout.digest, "record_slots": layout.count,
              "records": [], "battle": [], "empty": [], "unresolved": []}
    listed = dict(bs.assets(rom, layout.sprite_assets))
    for sprite in range(layout.count):
        at = layout.records + sprite * 20
        width, height = rom[at:at + 2]
        codec, table = rom[at + 10], rs.u32(rom, at + 12)
        if not width or not height:
            report["empty"].append(sprite)
            continue
        if not table and sprite in listed:
            continue  # frames come from the separate asset table below
        try:
            width, height, codec, frames, errors = bs.record_frames(
                rom, sprite, layout.records, layout.count)
        except ValueError:
            report["unresolved"].append({"sprite": sprite, "codec": codec,
                                         "table": hex(table)})
            continue
        if errors or not frames:
            report["unresolved"].append({"sprite": sprite, "codec": codec,
                                         "errors": errors, "decoded": len(frames)})
        if frames:
            entry = write_sheets(root, rom, layout, f"records/sprite_{sprite:03d}",
                                 sprite, width, height, frames, {"codec": codec})
            report["records"].append(dict(entry, codec=codec))

    variants = {}
    for i in range(layout.enemy_count):
        row = layout.enemy_table + i * 8
        sprite = rs.u16(rom, row)
        variant = rom[row + 3] >> 1 & 15
        if variant:
            for part in range(2 if sprite in layout.composites else 1):
                variants.setdefault(sprite + part, set()).add(variant if variant <= 5 else 1)
    for sprite, asset in sorted(listed.items()):
        width, height, frames = bs.frames(rom, sprite, asset, layout.records, layout.asset_table)
        name = f"battle/sprite_{sprite:03d}"
        for variant in [0, *sorted(variants.get(sprite, ()))]:
            folder = f"{name}_colour_{variant}" if variant else name
            entry = write_sheets(root, rom, layout, folder, sprite, width, height,
                                 bs.recolour(rom, frames, variant, layout.colour_tables),
                                 {"battle_asset": asset, "variant": variant})
            report["battle"].append(dict(entry, asset=asset, variant=variant))
    report["separate_enemy_loaders"] = sorted({
        rs.u16(rom, layout.enemy_table + i * 8) for i in range(layout.enemy_count)
    } - listed.keys() - {0})
    (root / "catalog.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    entries = report["records"] + report["battle"]
    print(f"{layout.name}: {len(report['records'])} sprite records, "
          f"{len(report['battle'])} battle sets including variants, "
          f"{sum(entry['sheets'] for entry in entries)} sheets, "
          f"{len(report['unresolved'])} unresolved entries")


def main():
    available = {}
    for path in sorted(Path("ROMs").glob("*.gba")):
        rom = path.read_bytes()
        available.setdefault(sha1(rom).hexdigest(), (rom, path))
    if rs.SHA1 not in available:
        raise SystemExit("Missing the Broken Seal USA/Europe ROM in ROMs/")
    for layout in LAYOUTS:
        if layout.digest not in available:
            print(f"No {layout.name} USA/Europe ROM in ROMs/, skipped")
            continue
        extract(available[layout.digest][0], layout, available[layout.digest][1])


if __name__ == "__main__":
    main()
