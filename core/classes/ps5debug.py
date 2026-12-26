"""PS5 GTA outfit-slot reader/writer, anchored by a saved outfit name.

The slot-array spacing was observed against two distinct live outfit slots on
PPSA04263 01.011.001. The same exact app version is accepted for the known regional
GTA V Enhanced title IDs because they are editions of the same PS5 game build. Writes
remain guarded by title/build, marker, slot name, and old-value checks. They update
process memory and verify read-back; they do not invoke GTA's persistent save path.
"""
from __future__ import annotations

import ipaddress
import socket
import struct


PACKET_MAGIC = 0xFFAABBCC
CMD_VERSION = 0xBD000001
CMD_PROC_LIST = 0xBDAA0001
CMD_PROC_READ = 0xBDAA0002
CMD_PROC_WRITE = 0xBDAA0003
CMD_PROC_MAPS = 0xBDAA0004
CMD_PROC_SCAN_AOB = 0xBDAA0501
CMD_FOREGROUND_APP = 0xBDDD0006
CMD_SUCCESS = 0x80000000
PORT = 744
TARGET_VERSION = "01.011.001"
SUPPORTED_TITLE_IDS = frozenset({
    # GTA V Enhanced PS5 regional/digital title IDs. See the game's title-ID catalog.
    "PPSA01721", "PPSA03420", "PPSA03421", "PPSA04263", "PPSA04264", "PPSA04265",
})

SLOT_COUNT = 20
NAME_SIZE = 0x40
CLOTH_STRIDE = 0x68
PROP_STRIDE = 0x50
CLOTH_DRAW_REL = -0x2310
CLOTH_TEX_REL = -0x1A80
PROP_DRAW_REL = -0x11F8
PROP_TEX_REL = -0x0B60
CLOTH_FIELDS = (
    (1, "Mask", 0x00), (2, "Hair", 0x08), (3, "Torso", 0x10),
    (4, "Legs", 0x18), (5, "Bag", 0x20), (6, "Shoes", 0x28),
    (7, "Accessory", 0x30), (8, "Undershirt", 0x38), (9, "Armor", 0x40),
    (10, "Decals", 0x48), (11, "Top", 0x50),
)
PROP_FIELDS = (
    (12, 0, "Hat", 0x00), (13, 1, "Glasses", 0x08),
    (14, 2, "Earrings", 0x10), (15, 6, "Watch", 0x30),
    (16, 7, "Bracelet", 0x38),
)
_VERIFIED_TABLE_BASES: dict[tuple[str, int, str, int, str, str], int] = {}


def supports_build(title_id: object, app_version: object) -> bool:
    """Return whether this exact PS5 title/build has the current slot profile."""
    return (isinstance(title_id, str) and title_id in SUPPORTED_TITLE_IDS
            and isinstance(app_version, str) and app_version == TARGET_VERSION)


class PS5DebugError(Exception):
    """The PS5 debug service or the observed PS5 slot data could not be verified."""


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        part = sock.recv(size - len(chunks))
        if not part:
            raise PS5DebugError("ps5debug-NG closed the connection early.")
        chunks.extend(part)
    return bytes(chunks)


class _Client:
    def __init__(self, host: str, connect_timeout: float = 10):
        try:
            self.host = str(ipaddress.ip_address(host))
        except ValueError as exc:
            raise PS5DebugError("Enter a valid PS5 private IPv4 address.") from exc
        if ipaddress.ip_address(self.host).version != 4 or not ipaddress.ip_address(self.host).is_private:
            raise PS5DebugError("Use the PS5 private IPv4 address on the local network.")
        self.sock = socket.create_connection((self.host, PORT), timeout=connect_timeout)
        self.sock.settimeout(30)

    def close(self) -> None:
        self.sock.close()

    def request(self, command: int, body: bytes = b"") -> None:
        self.sock.sendall(struct.pack("<III", PACKET_MAGIC, command, len(body)) + body)

    def status(self) -> None:
        value = struct.unpack("<I", _recv_exact(self.sock, 4))[0]
        if value != CMD_SUCCESS:
            raise PS5DebugError(f"ps5debug-NG returned status 0x{value:08x}.")

    def foreground(self) -> dict[str, object]:
        self.request(CMD_FOREGROUND_APP)
        self.status()
        pid, title, content, name, version = struct.unpack("<I16s64s40s16s", _recv_exact(self.sock, 140))
        decode = lambda value: value.split(b"\0", 1)[0].decode("utf-8", "replace")
        return {"pid": pid, "title_id": decode(title), "content_id": decode(content),
                "name": decode(name), "app_version": decode(version)}

    def maps(self, pid: int) -> list[dict[str, int | str]]:
        self.request(CMD_PROC_MAPS, struct.pack("<I", pid))
        self.status()
        count = struct.unpack("<I", _recv_exact(self.sock, 4))[0]
        if count > 32768:
            raise PS5DebugError("The PS5 returned an unreasonable process-map count.")
        rows = []
        for _ in range(count):
            name, start, end, offset, prot = struct.unpack("<32sQQQH", _recv_exact(self.sock, 58))
            rows.append({"name": name.split(b"\0", 1)[0].decode("utf-8", "replace"),
                         "start": start, "end": end, "offset": offset, "prot": prot})
        return rows

    def read(self, pid: int, address: int, size: int) -> bytes:
        if size <= 0 or size > 0x10000:
            raise PS5DebugError("PS5 memory read exceeds the bounded read size.")
        self.request(CMD_PROC_READ, struct.pack("<IQI", pid, address, size))
        self.status()
        return _recv_exact(self.sock, size)

    def write(self, pid: int, address: int, data: bytes) -> None:
        if not data or len(data) > 0x1000:
            raise PS5DebugError("PS5 memory write exceeds the bounded write size.")
        self.request(CMD_PROC_WRITE, struct.pack("<IQI", pid, address, len(data)))
        self.status()
        self.sock.sendall(data)
        self.status()

    def scan(self, pid: int, address: int, size: int, pattern: bytes) -> list[int]:
        if not pattern or size <= 0 or size > 0xFFFFFFFF:
            return []
        found = []
        mask = b"\x01" * len(pattern)
        for index in range(1, 17):
            body = struct.pack("<IQIBBI", pid, address, size, index, 0, len(pattern))
            self.request(CMD_PROC_SCAN_AOB, body)
            self.status()
            self.sock.sendall(pattern + mask)
            self.status()
            hit = struct.unpack("<Q", _recv_exact(self.sock, 8))[0]
            self.status()
            if not hit:
                break
            found.append(hit)
        return found


def inspect_saved_outfits(host: str, marker_name: str, marker_slot: int) -> dict:
    """Read 20 candidate PS5 slots after anchoring on an exact saved slot name.

    `marker_slot` is zero-based and must be the actual game slot containing `marker_name`.
    Reads are bounded to a marker scan and the candidate slot arrays. No process writes occur.
    """
    if not isinstance(marker_name, str) or not marker_name or "\0" in marker_name:
        raise PS5DebugError("Enter the exact name of an outfit saved on the PS5.")
    marker = marker_name.encode("utf-8")
    if len(marker) > NAME_SIZE - 1:
        raise PS5DebugError("The marker outfit name must fit in the GTA 63-byte slot-name limit.")
    if isinstance(marker_slot, bool) or not isinstance(marker_slot, int) or not 0 <= marker_slot < SLOT_COUNT:
        raise PS5DebugError("Marker slot must be the zero-based GTA slot number 0–19.")

    client = _Client(host)
    try:
        foreground = client.foreground()
        if not supports_build(foreground["title_id"], foreground["app_version"]):
            raise PS5DebugError(
                f"This PS5 outfit profile supports GTA V Enhanced title IDs "
                f"{', '.join(sorted(SUPPORTED_TITLE_IDS))} at {TARGET_VERSION}; "
                f"found {foreground['title_id']} {foreground['app_version']}."
            )
        pid = int(foreground["pid"])
        cache_key = (client.host, pid, marker_name, marker_slot,
                     str(foreground["title_id"]), str(foreground["app_version"]))
        cached_base = _VERIFIED_TABLE_BASES.get(cache_key)
        exact_hits = []
        if cached_base is not None:
            cached_hit = cached_base + marker_slot * NAME_SIZE
            try:
                if client.read(pid, cached_hit, len(marker)) == marker:
                    exact_hits.append(cached_hit)
                else:
                    _VERIFIED_TABLE_BASES.pop(cache_key, None)
            except PS5DebugError:
                _VERIFIED_TABLE_BASES.pop(cache_key, None)
        if not exact_hits:
            maps = client.maps(pid)
            regions = [m for m in maps if m["name"] == "" and int(m["prot"]) & 1
                       and int(m["end"]) - int(m["start"]) >= 0x1000000]
            regions.sort(key=lambda item: int(item["end"]) - int(item["start"]), reverse=True)
            hits: list[int] = []
            for region in regions[:8]:
                size = int(region["end"]) - int(region["start"])
                hits.extend(client.scan(pid, int(region["start"]), size, marker))
            for hit in dict.fromkeys(hits):
                try:
                    if client.read(pid, hit, len(marker)) == marker:
                        exact_hits.append(hit)
                except PS5DebugError:
                    continue
        if not exact_hits:
            raise PS5DebugError(
                f'The saved outfit name "{marker_name}" was not found in readable GTA memory '
                f'at zero-based slot {marker_slot}. Use the exact name of any saved outfit and '
                "its zero-based slot number, then retry."
            )

        candidates = []
        for hit in exact_hits:
            name_base = hit - marker_slot * NAME_SIZE
            if name_base < 0:
                continue
            try:
                names = client.read(pid, name_base, SLOT_COUNT * NAME_SIZE)
                if names[marker_slot * NAME_SIZE:(marker_slot + 1) * NAME_SIZE].split(b"\0", 1)[0] != marker:
                    continue
                name_rows = []
                name_table_ok = True
                for slot in range(SLOT_COUNT):
                    raw = names[slot * NAME_SIZE:(slot + 1) * NAME_SIZE].split(b"\0", 1)[0]
                    if any(byte < 0x20 for byte in raw):
                        name_table_ok = False
                        break
                    name_rows.append(raw.decode("utf-8", "replace"))
                if not name_table_ok:
                    continue
                cd = client.read(pid, name_base + CLOTH_DRAW_REL, SLOT_COUNT * CLOTH_STRIDE)
                ct = client.read(pid, name_base + CLOTH_TEX_REL, SLOT_COUNT * CLOTH_STRIDE)
                pd = client.read(pid, name_base + PROP_DRAW_REL, SLOT_COUNT * PROP_STRIDE)
                pt = client.read(pid, name_base + PROP_TEX_REL, SLOT_COUNT * PROP_STRIDE)
            except PS5DebugError:
                continue

            slots = []
            usable = True
            for slot in range(SLOT_COUNT):
                cloth_start = slot * CLOTH_STRIDE
                prop_start = slot * PROP_STRIDE
                components = [{"id": 0, "name": "Face", "drawable": None,
                               "texture": None, "stored": False}]
                values = {}
                non_default = 0
                for component_id, label, field in CLOTH_FIELDS:
                    drawable = struct.unpack_from("<i", cd, cloth_start + field)[0]
                    texture = struct.unpack_from("<i", ct, cloth_start + field)[0]
                    if not -1 <= drawable <= 32767 or not -1 <= texture <= 32767:
                        usable = False
                        break
                    if drawable not in (0, -1) or texture not in (0, -1):
                        non_default += 1
                    components.append({"id": component_id, "name": label,
                                       "drawable": drawable, "texture": texture, "stored": True})
                    values[str(component_id)] = {"drawable": drawable, "texture": texture}
                props = []
                if not usable:
                    break
                for component_id, prop_id, label, field in PROP_FIELDS:
                    drawable = struct.unpack_from("<i", pd, prop_start + field)[0]
                    texture = struct.unpack_from("<i", pt, prop_start + field)[0]
                    if not -1 <= drawable <= 32767 or not -1 <= texture <= 32767:
                        usable = False
                        break
                    if drawable not in (0, -1) or texture not in (0, -1):
                        non_default += 1
                    props.append({"id": prop_id, "component_id": component_id,
                                  "name": label, "drawable": drawable, "texture": texture})
                    values[str(component_id)] = {"drawable": drawable, "texture": texture}
                if not usable:
                    break
                occupied = bool(name_rows[slot]) or non_default > 0
                slots.append({"slot": slot + 1, "slot_index": slot, "name": name_rows[slot],
                              "occupied": occupied, "values": values,
                              "components": components, "props": props})
            if usable and slots[marker_slot]["name"] == marker_name and slots[marker_slot]["occupied"]:
                candidates.append((name_base, slots))

        if not candidates:
            _VERIFIED_TABLE_BASES.pop(cache_key, None)
            raise PS5DebugError(
                "The name was found, but the candidate PS5 clothing arrays did not pass range checks. "
                "No data was written."
            )
        unique = {base: slots for base, slots in candidates}
        if len(unique) != 1:
            _VERIFIED_TABLE_BASES.pop(cache_key, None)
            raise PS5DebugError(
                "The marker matched multiple plausible slot tables. Use a more distinctive outfit name "
                "and specify its exact zero-based slot."
            )
        name_base, slots = next(iter(unique.items()))
        _VERIFIED_TABLE_BASES[cache_key] = name_base
        return {"success": True, "host": client.host, "pid": pid,
                "title_id": foreground["title_id"], "app_version": foreground["app_version"],
                "profile": (f"PS5 {foreground['title_id']} {foreground['app_version']} · "
                            "marker-anchored layout candidate"),
                "slot_capacity": SLOT_COUNT, "slots": slots,
                "occupied_count": sum(1 for item in slots if item["occupied"]),
                "anchor_name": marker_name, "anchor_slot_index": marker_slot,
                "candidate_name_base": hex(name_base), "read_only": True,
                "write_supported": False,
                "mapping_note": ("The initial live slot layout was checked on PPSA04263 "
                                 "01.011.001; this regional build uses the same exact app version. "
                                 "Memory values are range-checked and writes require matching old "
                                 "slot data. GTA save/commit is not verified." )}
    finally:
        client.close()


def replace_saved_outfit_values(host: str, marker_name: str, marker_slot: int,
                                target_slot: int, expected_name: str,
                                expected_values: dict, values: dict,
                                new_name: str | None = None) -> dict:
    """Guarded in-memory update of one existing PS5 outfit record; no save call is made."""
    if isinstance(target_slot, bool) or not isinstance(target_slot, int) or not 0 <= target_slot < SLOT_COUNT:
        raise PS5DebugError("Target slot must be the zero-based GTA slot number 0–19.")
    current = inspect_saved_outfits(host, marker_name, marker_slot)
    row = current["slots"][target_slot]
    if not row["occupied"]:
        raise PS5DebugError("This PS5 test writer only replaces an existing slot. Save a placeholder in GTA first.")
    if not isinstance(expected_name, str) or row["name"] != expected_name:
        raise PS5DebugError("The target slot name changed since the read. Read slots again before applying.")
    if not isinstance(expected_values, dict) or row["values"] != expected_values:
        raise PS5DebugError("The target slot values changed since the read. Read slots again before applying.")
    if not isinstance(values, dict):
        raise PS5DebugError("Send all outfit component values as a JSON object.")

    normalized: dict[int, tuple[int, int]] = {}
    for component_id, _label, _field in CLOTH_FIELDS:
        pair = values.get(str(component_id))
        if not isinstance(pair, dict):
            raise PS5DebugError(f"Missing clothing component {component_id}.")
        drawable, texture = pair.get("drawable"), pair.get("texture")
        if (isinstance(drawable, bool) or not isinstance(drawable, int) or not -1 <= drawable <= 32767
                or isinstance(texture, bool) or not isinstance(texture, int) or not -1 <= texture <= 32767
                or (drawable >= 0 and texture < 0)):
            raise PS5DebugError(f"Component {component_id} must use drawable -1..32767; texture may be -1 only when drawable is -1.")
        normalized[component_id] = (drawable, texture)
    for component_id, _prop_id, _label, _field in PROP_FIELDS:
        pair = values.get(str(component_id))
        if not isinstance(pair, dict):
            raise PS5DebugError(f"Missing prop component {component_id}.")
        drawable, texture = pair.get("drawable"), pair.get("texture")
        if (isinstance(drawable, bool) or not isinstance(drawable, int) or not -1 <= drawable <= 32767
                or isinstance(texture, bool) or not isinstance(texture, int) or not -1 <= texture <= 32767
                or (drawable >= 0 and texture < 0)):
            raise PS5DebugError(f"Prop {component_id} must use drawable -1..32767; texture may be -1 only when drawable is -1.")
        normalized[component_id] = (drawable, texture)

    encoded_name = None
    if new_name is not None:
        if not isinstance(new_name, str) or "\0" in new_name:
            raise PS5DebugError("The outfit name cannot be empty or contain a NUL character.")
        encoded_name = new_name.encode("utf-8")
        if not encoded_name or len(encoded_name) > NAME_SIZE - 1:
            raise PS5DebugError("The GTA outfit name must contain 1–63 UTF-8 bytes.")

    base = int(current["candidate_name_base"], 16)
    pid = int(current["pid"])
    client = _Client(host)
    backups: list[tuple[int, bytes]] = []
    try:
        foreground = client.foreground()
        if (foreground["pid"] != pid
                or not supports_build(foreground["title_id"], foreground["app_version"])):
            raise PS5DebugError("The GTA process changed since the slot read. Read slots again before applying.")
        name_addr = base + target_slot * NAME_SIZE
        raw_name = client.read(pid, name_addr, NAME_SIZE).split(b"\0", 1)[0]
        if raw_name.decode("utf-8", "replace") != expected_name:
            raise PS5DebugError("The target slot name changed during the update; no write was made.")

        blocks: list[tuple[int, bytes]] = []
        cloth_draw_addr = base + CLOTH_DRAW_REL + target_slot * CLOTH_STRIDE
        cloth_tex_addr = base + CLOTH_TEX_REL + target_slot * CLOTH_STRIDE
        prop_draw_addr = base + PROP_DRAW_REL + target_slot * PROP_STRIDE
        prop_tex_addr = base + PROP_TEX_REL + target_slot * PROP_STRIDE
        cloth_draw = bytearray(client.read(pid, cloth_draw_addr, CLOTH_STRIDE))
        cloth_tex = bytearray(client.read(pid, cloth_tex_addr, CLOTH_STRIDE))
        prop_draw = bytearray(client.read(pid, prop_draw_addr, PROP_STRIDE))
        prop_tex = bytearray(client.read(pid, prop_tex_addr, PROP_STRIDE))
        blocks.extend(((cloth_draw_addr, bytes(cloth_draw)), (cloth_tex_addr, bytes(cloth_tex)),
                       (prop_draw_addr, bytes(prop_draw)), (prop_tex_addr, bytes(prop_tex))))
        for component_id, _label, field in CLOTH_FIELDS:
            drawable, texture = normalized[component_id]
            struct.pack_into("<i", cloth_draw, field, drawable)
            struct.pack_into("<i", cloth_tex, field, texture)
        for component_id, _prop_id, _label, field in PROP_FIELDS:
            drawable, texture = normalized[component_id]
            struct.pack_into("<i", prop_draw, field, drawable)
            struct.pack_into("<i", prop_tex, field, texture)
        blocks = [(cloth_draw_addr, bytes(cloth_draw)), (cloth_tex_addr, bytes(cloth_tex)),
                  (prop_draw_addr, bytes(prop_draw)), (prop_tex_addr, bytes(prop_tex))]
        if encoded_name is not None:
            name_payload = encoded_name + b"\0" + bytes(NAME_SIZE - len(encoded_name) - 1)
            blocks.append((name_addr, name_payload))

        try:
            for address, _payload in blocks:
                backups.append((address, client.read(pid, address, len(_payload))))
            for address, payload in blocks:
                client.write(pid, address, payload)
            if any(client.read(pid, address, len(payload)) != payload for address, payload in blocks):
                raise PS5DebugError("PS5 slot write read-back failed.")
        except Exception:
            for address, original in reversed(backups):
                try:
                    client.write(pid, address, original)
                except Exception:
                    pass
            raise
    finally:
        client.close()

    after_marker_name = new_name if new_name is not None and marker_slot == target_slot else marker_name
    after = inspect_saved_outfits(host, after_marker_name, marker_slot)
    after_row = after["slots"][target_slot]
    wanted_name = new_name if new_name is not None else expected_name
    wanted_values = {str(key): {"drawable": pair[0], "texture": pair[1]}
                     for key, pair in normalized.items()}
    if after_row["name"] != wanted_name or after_row["values"] != wanted_values:
        raise PS5DebugError("The PS5 slot changed in memory but the final slot read-back did not match.")
    return {"success": True, "host": current["host"], "pid": pid,
            "title_id": current["title_id"], "app_version": current["app_version"],
            "slot": target_slot + 1, "slot_index": target_slot, "name": wanted_name,
            "anchor_name": after_marker_name, "anchor_slot_index": marker_slot,
            "values": wanted_values, "memory_only": True, "gta_commit_verified": False,
            "message": "PS5 outfit slot updated in live GTA memory and read back. GTA save/commit was not called."}
