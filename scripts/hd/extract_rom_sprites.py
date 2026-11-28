"""Export both USA/Europe ROMs' sprite records and enemy animation assets.

Run from the repo root: python scripts/hd/extract_rom_sprites.py
Output is a reference catalog under local/hd/rom_sprites, separate from packs.
"""
from dataclasses import dataclass
from hashlib import sha1
import json
from pathlib import Path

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
    RomLayout("broken_seal", rs.SHA1, rs.RECORDS, 512, rs.PALETTE,
              0x12FA0, 0x320000, 0x0C7420, 0xAC, 0x0092B8, (0x1DC, 0x1E3)),
    RomLayout("lost_age", "b500663220cb9bf56b9f8e8c0c544f1d6fa3a824",
              0x300000, 716, 0x017B10, 0x02E91C, 0x680000, 0x130D0C,
              0x183, 0x0203A8, (0x231, 0x243, 0x245, 0x247, 0x249, 0x277, 0x27E)),
)


def write_sheets(root, rom, layout, name, sprite, width, height, frames, asset=None):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    ids = list(frames)
    page_size = hd.COLUMNS * hd.ROWS
    for first in range(0, len(ids), page_size):
        hd.write_page(rom, directory, f"page_{first // page_size:03d}", sprite,
                      ids[first:first + page_size], frames, width, height,
                      asset=asset, palette=layout.palette)
    return {"sprite": sprite, "size": [width, height], "frames": len(ids),
            "sheets": (len(ids) + page_size - 1) // page_size, "folder": name}


def record_frames(rom, table, end, width, height, codec):
    frames, errors = {}, []
    size = width * height
    for at in range(table - rs.BASE, end - rs.BASE, 4):
        pointer = rs.u32(rom, at)
        if not rs.is_pointer(rom, pointer):
            break
        index = (at + rs.BASE - table) // 4
        offset = pointer - rs.BASE
        try:
            if codec == 0:
                pixels = bs.decode_pixels(rom, offset, size)
            elif codec == 1:
                pixels = bs.unpack(rom, offset, size)
                if len(pixels) != size:
                    raise ValueError(f"decoded {len(pixels)} palette indices, expected {size}")
            else:
                pixels = rs.decode_frame(rom, offset, width, height)
            frames[index] = pixels
        except ValueError as error:
            errors.append({"frame": index, "error": str(error)})
    return frames, errors


def extract(rom, layout, source):
    root = hd.HD / "rom_sprites" / layout.name
    root.mkdir(parents=True, exist_ok=True)
    report = {"rom": source.name, "sha1": layout.digest, "record_slots": layout.count,
              "records": [], "battle": [], "empty": [], "unresolved": []}
    records, pointers = [], set()
    for sprite in range(layout.count):
        at = layout.records + sprite * 20
        width, height = rom[at:at + 2]
        codec, table = rom[at + 10], rs.u32(rom, at + 12)
        records.append((sprite, width, height, codec, table))
        if table % 4 == 0 and rs.is_pointer(rom, table):
            pointers.add(table)
    ordered = sorted(pointers)
    ends = dict(zip(ordered, ordered[1:]))
    listed = dict(bs.assets(rom, layout.sprite_assets))
    for sprite, width, height, codec, table in records:
        if not width or not height:
            report["empty"].append(sprite)
            continue
        if not table and sprite in listed:
            continue  # frames come from the separate asset table below
        if table not in pointers or codec not in (0, 1, 3):
            report["unresolved"].append({"sprite": sprite, "codec": codec,
                                         "table": hex(table)})
            continue
        frames, errors = record_frames(rom, table, ends.get(table, table + 1024),
                                       width, height, codec)
        if errors or not frames:
            report["unresolved"].append({"sprite": sprite, "codec": codec,
                                         "errors": errors, "decoded": len(frames)})
        if frames:
            entry = write_sheets(root, rom, layout, f"records/sprite_{sprite:03d}",
                                 sprite, width, height, frames)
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
        entry = write_sheets(root, rom, layout, name, sprite, width, height, frames, asset)
        report["battle"].append(dict(entry, asset=asset, variant=0))
        for variant in sorted(variants.get(sprite, ())):
            start = layout.colour_tables + (variant - 1) * 256
            colour_map = rom[start:start + 256]
            recoloured = {i: bytes(pixels).translate(colour_map) for i, pixels in frames.items()}
            entry = write_sheets(root, rom, layout, f"{name}_colour_{variant}",
                                 sprite, width, height, recoloured, asset)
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
    for layout in LAYOUTS:
        if layout.digest not in available:
            raise SystemExit(f"Missing {layout.name} USA/Europe ROM in ROMs/")
        extract(available[layout.digest][0], layout, available[layout.digest][1])


if __name__ == "__main__":
    main()
