"""Battle sprite assets and snapshot identities for the Golden Sun USA/Europe ROM."""
import struct

import rom_sprites as rs


def party_objects(snapshot, rom, party_sprites):
    """Yield (OAM slot, sprite ID, frame index) from battle object state."""
    if len(snapshot) != 0x60C00:
        raise ValueError("expected a GBARECOMP_MEM_DUMP snapshot")
    if not rs.u32(snapshot, 0x41F00):  # no battle heap
        return
    # 03001E60 holds the list of linked party draw records in this ROM.
    # Each record points to its body layer and owns an OBJ VRAM grant.
    # The grant identifies OAM even when its copied position has changed.
    address = rs.u32(snapshot, 0x41E60)
    visited = set()
    while 0x02000000 <= address <= 0x02040000 - 44 and address not in visited:
        visited.add(address)
        record = address - 0x02000000
        address = rs.u32(snapshot, record)
        body = rs.u32(snapshot, record + 40)
        if not 0x02000000 <= body <= 0x02040000 - 24:
            continue
        body -= 0x02000000
        sprite = rs.u16(snapshot, body)
        if sprite not in party_sprites:
            continue
        frame = snapshot[body + 22]
        table = rs.u32(rom, rs.RECORDS + sprite * 20 + 12)
        if (not rs.is_pointer(rom, table) or rs.u32(snapshot, body + 8) != table or
                not rs.is_pointer(rom, rs.u32(rom, table - rs.BASE + frame * 4))):
            continue
        owner = rs.u32(snapshot, record + 28)
        if owner >= 96:
            continue
        size, offset = struct.unpack_from("<HH", snapshot, 0x41B10 + owner * 4)
        if size != 0x1000 or offset == 0xFFFF or offset % 32:
            continue
        for slot in range(128):
            start = 0x60800 + slot * 8
            attr0, attr1, attr2 = struct.unpack_from("<HHH", snapshot, start)
            affine = attr0 & 0x100
            if ((not affine and attr0 & 0x200) or attr0 & 0x1000 or
                    (attr0 >> 10 & 3) >= 2 or (attr0 >> 14, attr1 >> 14) != (0, 3) or
                    not attr0 & 0x2000):
                continue
            tile = (attr2 & 0x3FF) | (0x400 if attr2 & 0x8000 else 0)
            if tile == offset // 32:
                yield slot, sprite, frame


def assets(rom, table=0x12FA0):
    for address in range(table, table + 0x400, 4):
        sprite = rs.u16(rom, address + 2)
        if not sprite:
            break
        yield sprite, rs.u16(rom, address)


def unpack_byte_flags(rom, pos, limit):
    """Type 1 of shared_game/rom_unpack.h."""
    output = bytearray()
    while True:
        flags = rom[pos]
        pos += 1
        for bit in range(7, -1, -1):
            if flags & (1 << bit):
                high, low = rom[pos], rom[pos + 1]
                pos += 2
                distance, length = (high & 0xF0) << 4 | low, high & 15
                if not length:
                    if not distance:
                        return output
                    length = rom[pos] + 16
                    pos += 1
                if not 0 < distance <= len(output):
                    raise ValueError("invalid asset copy distance")
                for _ in range(length + 1):
                    output.append(output[-distance])
            else:
                output.append(rom[pos])
                pos += 1
            if len(output) > limit:
                raise ValueError("asset exceeds decompression limit")


def unpack(rom, offset, limit=0x40000):
    if rom[offset] == 1:
        try:
            return unpack_byte_flags(rom, offset + 1, limit)
        except IndexError as error:
            raise ValueError("truncated asset") from error
    if rom[offset] != 0:
        raise ValueError("unsupported battle asset compression")
    pos = offset + 1
    buffer = available = 0
    output = bytearray()

    def bits(count):
        nonlocal pos, buffer, available
        while available < count:
            if pos >= len(rom):
                raise ValueError("truncated battle asset")
            buffer |= rom[pos] << available
            pos += 1
            available += 8
        value = buffer & ((1 << count) - 1)
        buffer >>= count
        available -= count
        return value

    while len(output) <= limit:
        if bits(1):
            output.append(bits(8))
            continue
        for length in range(2, 6):
            if not bits(1):
                break
        else:
            if not bits(1):
                length = 6 + bits(1)
            elif short := bits(2):
                length = short + 7
            elif long := bits(7):
                length = long + 10
            else:
                return output
        if bits(1):
            back = bits(5)
        else:
            written = len(output) - 0x21
            back = 0x20 + bits(written.bit_length() if 0 <= written < 0x800 else 12)
        if back >= len(output):
            raise ValueError("invalid battle asset copy distance")
        for _ in range(length):
            output.append(output[-1 - back])
    raise ValueError("battle asset exceeds EWRAM size")


def decode_pixels(data, offset, size):
    pixels = bytearray(size)
    pos = 0
    while offset < len(data) and pos < size:
        colour = data[offset]
        offset += 1
        if not colour:
            break
        if colour > 0xDF:
            pos += colour - 0xDF
        else:
            pixels[pos] = colour
            pos += 1
    return bytes(pixels)


def party_frames(rom, sprite):
    """Read a party fighter's base artwork from its codec-0 record."""
    record = rs.RECORDS + sprite * 20
    width, height = rom[record:record + 2]
    table = rs.u32(rom, record + 12)
    if rom[record + 10] != 0 or not rs.is_pointer(rom, table):
        raise ValueError(f"invalid party battle sprite {sprite}")
    decoded = {}
    for index in range(256):
        pointer = rs.u32(rom, table - rs.BASE + index * 4)
        if not pointer:
            return width, height, decoded
        if not rs.is_pointer(rom, pointer):
            break
        decoded[index] = decode_pixels(rom, pointer - rs.BASE, width * height)
    raise ValueError(f"invalid frame table for party battle sprite {sprite}")


def frames(rom, sprite, asset, records=rs.RECORDS, asset_table=0x320000):
    record = records + sprite * 20
    width, height = rom[record:record + 2]
    pointer = rs.u32(rom, asset_table + asset * 4)
    if not width or not height or not rs.is_pointer(rom, pointer):
        raise ValueError(f"invalid battle sprite {sprite}")
    data = unpack(rom, pointer - rs.BASE)
    offsets = []
    for at in range(0, len(data) - 3, 4):
        offset = rs.u32(data, at)
        if not offset:
            break
        offsets.append(offset)
    else:
        raise ValueError(f"unterminated frame table for battle sprite {sprite}")
    if any(not at + 4 <= offset <= len(data) for offset in offsets):
        raise ValueError(f"invalid frame offset for battle sprite {sprite}")

    return width, height, {index: decode_pixels(data, offset, width * height)
                           for index, offset in enumerate(offsets)}
