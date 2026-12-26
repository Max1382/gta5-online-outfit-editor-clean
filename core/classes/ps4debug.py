"""ps4debug-NG client for identification, read-only inspection, and guarded getter RPCs."""

import ipaddress
import re
import socket
import struct
import threading
import time


PACKET_MAGIC = 0xFFAABBCC
CMD_VERSION = 0xBD000001
CMD_FW_VERSION = 0xBD000500
CMD_BRANDING = 0xBD000501
CMD_PROC_LIST = 0xBDAA0001
CMD_PROC_READ = 0xBDAA0002
CMD_PROC_WRITE = 0xBDAA0003
CMD_PROC_MAPS = 0xBDAA0004
CMD_PROC_INSTALL_RPC = 0xBDAA0005
CMD_PROC_CALL = 0xBDAA0006
CMD_PROC_INFO = 0xBDAA000A
CMD_PROC_ALLOC = 0xBDAA000B
CMD_CONSOLE_NOTIFY = 0xBDDD0004
CMD_SUCCESS = 0x80000000
PS4DEBUG_PORT = 744
MAX_PROCESSES = 512
MAX_GAME_CANDIDATES = 24
MAX_PROCESS_MAPS = 32768
PROC_MAP_ENTRY = struct.Struct('<32sQQQH')
GTA_157_EU_PROBE_ADDRESS = 0xECF4B0
GTA_157_EU_PROBE_BYTES = bytes.fromhex('55 48 89 E5 53 50 48 89 FB 48 8B 43 10 8B 38 8B')
# JDM-RTM's checked GTA V EU 1.57 stat_save handler. Calling it after a native
# saved-outfit slot write asks GTA to commit its current stat/save state.
GTA_157_STAT_SAVE_ADDRESS = 0xECF0E0
GTA_157_STAT_SAVE_BYTES = bytes.fromhex('55 48 89 E5 53 50 48 89 FB 48 8B 43 10 8B 48 18')
# Matched against the adjacent CUSA00411 1.57 STATS::STAT_SAVE_PENDING_OR_REQUESTED
# handler in the bundled ELF. JDM waits for this native to clear around STAT_SAVE.
GTA_157_STAT_SAVE_PENDING_ADDRESS = 0xECF1A0
GTA_157_STAT_SAVE_PENDING_BYTES = bytes.fromhex(
    '55 48 89 E5 41 56 53 49 89 FE 48 8D 1D CF B2 AF 02'
)
GTA_157_GLOBAL_TABLE_CANDIDATE = 0x420CFB8
# This is GTAV_DESPAWN_GLOBAL_INDEX in the generated CUSA00411 1.57 globals
# header. It is live gameplay state, not a constant-zero version canary.
GTA_157_DESPAWN_GLOBAL_ID = 4_521_040
# Keep the old name for compatibility with older diagnostic scripts. Never
# use this global's value as a sanity check.
GTA_157_SANITY_GLOBAL_ID = GTA_157_DESPAWN_GLOBAL_ID
GTA_157_CREATOR_TYPE_GLOBAL_ID = 4_718_592
GTA_157_CREATOR_SUBTYPE_GLOBAL_ID = 4_718_594
GTA_157_LOAD_JOB_FLAG_GLOBAL_ID = 1_926_841
GTA_157_LOAD_JOB_ID_GLOBAL_ID = 1_926_843
MAX_REMOTE_READ = 0x10000
MAX_NOTIFICATION_BYTES = 512
MAX_REMOTE_WRITE = 0x1000
RPC_SCRATCH_SIZE = 0x1000
RPC_ARGS_OFFSET = 0x100
RPC_MAX_NATIVE_ARGS = 8

# GTA V Legacy PS4 CUSA00411 v1.57 native entrypoints. Exact 16-byte signatures were
# checked against exports/CUSA00411_1.57_eboot.elf; live reads must match before any RPC call.
GTA_157_PED_NATIVES = {
    'PLAYER_PED_ID': (0xEAB000, bytes.fromhex('55 48 89 E5 53 50 48 89 FB 48 8D 05 F8 D6 7C 02')),
    'IS_PED_MALE': (0xE90D90, bytes.fromhex('55 48 89 E5 41 57 41 56 53 50 49 89 FE 49 8B 46')),
    'GET_PED_DRAWABLE_VARIATION': (0xE95DB0, bytes.fromhex('55 48 89 E5 41 57 41 56 41 54 53 49 89 FE 49 8B')),
    'GET_PED_TEXTURE_VARIATION': (0xE95E50, bytes.fromhex('55 48 89 E5 41 57 41 56 41 54 53 49 89 FE 49 8B')),
    'GET_PED_PROP_INDEX': (0xE973F0, bytes.fromhex('55 48 89 E5 41 57 41 56 41 54 53 49 89 FF 49 8B')),
    'GET_PED_PROP_TEXTURE_INDEX': (0xE97660, bytes.fromhex('55 48 89 E5 41 57 41 56 41 54 53 49 89 FF 49 8B')),
}
GTA_157_COMPONENTS = (
    (0, 'Face'), (1, 'Mask'), (2, 'Hair'), (3, 'Torso'), (4, 'Legs'), (5, 'Bag'),
    (6, 'Shoes'), (7, 'Accessory'), (8, 'Undershirt'), (9, 'Armor'), (10, 'Decals'), (11, 'Top'),
)
GTA_157_PROPS = ((0, 'Hat'), (1, 'Glasses'), (2, 'Earrings'), (6, 'Watch'), (7, 'Bracelet'))

# GTA V PS4 1.57 native saved-outfit arrays, sourced from the local Arise/JDM 1.57
# outfit editor offsets. The names and component/prop arrays live in GTA process memory;
# they are distinct from any Max Menu profile on the console filesystem.
GTA_157_OUTFIT_NAMES_BASE = 0x22971F338
GTA_157_OUTFIT_CLOTH_DRAW_BASE = GTA_157_OUTFIT_NAMES_BASE - 0x2310
GTA_157_OUTFIT_CLOTH_TEX_BASE = GTA_157_OUTFIT_NAMES_BASE - 0x1A80
GTA_157_OUTFIT_CLOTH_STRIDE = 0x68
GTA_157_OUTFIT_PROP_DRAW_BASE = GTA_157_OUTFIT_NAMES_BASE - 0x11F8
GTA_157_OUTFIT_PROP_TEX_BASE = GTA_157_OUTFIT_NAMES_BASE - 0xB60
GTA_157_OUTFIT_PROP_STRIDE = 0x50
GTA_157_OUTFIT_NAME_SIZE = 0x40
GTA_157_OUTFIT_SLOT_COUNT = 20
GTA_157_OUTFIT_CLOTH_FIELDS = (
    (1, 'Mask', 0x00), (2, 'Hair', 0x08), (3, 'Torso', 0x10),
    (4, 'Legs', 0x18), (5, 'Bag', 0x20), (6, 'Shoes', 0x28),
    (7, 'Accessory', 0x30), (8, 'Undershirt', 0x38), (9, 'Armor', 0x40),
    (10, 'Decals', 0x48), (11, 'Top', 0x50),
)
GTA_157_OUTFIT_PROP_FIELDS = (
    (12, 0, 'Hat', 0x00), (13, 1, 'Glasses', 0x08),
    (14, 2, 'Earrings', 0x10), (15, 6, 'Watch', 0x30),
    (16, 7, 'Bracelet', 0x38),
)

_RPC_SESSION_LOCK = threading.RLock()
_RPC_SESSIONS = {}
_JOB_COPY_MAILBOX_CACHE = {}
JOB_COPY_MAILBOX_MARKER = b'MAX1382_UGC_COPY_MAILBOX_V1\0'.ljust(32, b'\0')
JOB_COPY_MAILBOX_SIZE = 376
JOB_COPY_MAILBOX_ABI = 1
JOB_COPY_STATUS_NAMES = {0: 'idle', 1: 'pending', 2: 'running', 3: 'done', 4: 'failed'}


class PS4DebugError(Exception):
    """The PS4 debug service returned a response we could not use."""


def _recv_exact(connection: socket.socket, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = connection.recv(size - len(chunks))
        if not chunk:
            raise PS4DebugError('The PS4 closed the debug connection early.')
        chunks.extend(chunk)
    return bytes(chunks)


def _request(connection: socket.socket, command: int, body: bytes = b'') -> None:
    header = struct.pack('<III', PACKET_MAGIC, command, len(body))
    connection.sendall(header + body)


def _read_length_prefixed(connection: socket.socket, limit: int) -> bytes:
    (length,) = struct.unpack('<I', _recv_exact(connection, 4))
    if length > limit:
        raise PS4DebugError('The PS4 returned an unexpectedly large response.')
    return _recv_exact(connection, length)


def _read_process_info(connection: socket.socket, pid: int) -> dict:
    _request(connection, CMD_PROC_INFO, struct.pack('<I', pid))
    (status,) = struct.unpack('<I', _recv_exact(connection, 4))
    if status != CMD_SUCCESS:
        raise PS4DebugError('The PS4 could not identify a running game process.')

    response = _recv_exact(connection, 188)
    response_pid = struct.unpack_from('<I', response)[0]
    name = response[4:44].split(b'\0', 1)[0].decode('utf-8', 'replace')
    path = response[44:108].split(b'\0', 1)[0].decode('utf-8', 'replace')
    title_id = response[108:124].split(b'\0', 1)[0].decode('ascii', 'replace')
    return {'pid': response_pid, 'name': name, 'path': path, 'title_id': title_id}


def _read_process_memory(connection: socket.socket, pid: int, address: int, size: int) -> bytes:
    """Read a small bounded range from the target process; never writes memory."""
    if pid <= 0 or address < 0x10000 or not 0 < size <= MAX_REMOTE_READ:
        raise PS4DebugError('The requested PS4 process read is outside the allowed bounds.')
    if address + size >= 0x0000800000000000:
        raise PS4DebugError('The requested PS4 process read is outside user address space.')

    body = struct.pack('<IQI', pid, address, size)
    _request(connection, CMD_PROC_READ, body)
    (status,) = struct.unpack('<I', _recv_exact(connection, 4))
    if status != CMD_SUCCESS:
        raise PS4DebugError('The PS4 could not read the game executable header.')
    return _recv_exact(connection, size)


class _NativeReadSession:
    """JDM-style ps4debug RPC channel for invoking verified read-only GTA natives.

    The PS4 allocates one RPC stub and one scratch page per live GTA PID; the session is
    reused so repeated outfit reads do not allocate another pair each time.
    """

    def __init__(self, host: str, pid: int):
        self.host = host
        self.pid = pid
        self.socket = socket.create_connection((host, PS4DEBUG_PORT), timeout=5)
        self.socket.settimeout(15)
        try:
            _request(self.socket, CMD_VERSION)
            _read_length_prefixed(self.socket, 64)
            _request(self.socket, CMD_PROC_INSTALL_RPC, struct.pack('<I', pid))
            self._check_status('install RPC stub')
            self.rpc_stub = struct.unpack('<Q', _recv_exact(self.socket, 8))[0]
            if not self.rpc_stub:
                raise PS4DebugError('ps4debug-NG returned a null RPC stub.')
            _request(self.socket, CMD_PROC_ALLOC, struct.pack('<II', pid, RPC_SCRATCH_SIZE))
            self._check_status('allocate RPC scratch page')
            self.scratch = struct.unpack('<Q', _recv_exact(self.socket, 8))[0]
            if not self.scratch:
                raise PS4DebugError('ps4debug-NG returned a null RPC scratch address.')
        except Exception:
            self.close()
            raise

    def close(self):
        try:
            self.socket.close()
        except OSError:
            pass

    def _check_status(self, operation: str):
        (status,) = struct.unpack('<I', _recv_exact(self.socket, 4))
        if status != CMD_SUCCESS:
            raise PS4DebugError(f'ps4debug-NG could not {operation}.')

    def write(self, address: int, payload: bytes):
        if not 0 < len(payload) <= MAX_REMOTE_WRITE or address < 0x10000:
            raise PS4DebugError('RPC scratch write was outside its bounded range.')
        body = struct.pack('<IQI', self.pid, address, len(payload))
        _request(self.socket, CMD_PROC_WRITE, body)
        self._check_status('prepare native-call arguments')
        self.socket.sendall(payload)
        self._check_status('write native-call arguments')

    def call(self, function: int, *args: int):
        if len(args) > 6:
            raise PS4DebugError('A native RPC call has too many arguments.')
        padded = tuple(int(value) & 0xFFFFFFFFFFFFFFFF for value in args) + (0,) * (6 - len(args))
        body = struct.pack('<IQQ6Q', self.pid, self.rpc_stub, function, *padded)
        self.socket.sendall(struct.pack('<III', PACKET_MAGIC, CMD_PROC_CALL, len(body)) + body)
        self._check_status('execute the native read')
        result = _recv_exact(self.socket, 12)
        return struct.unpack_from('<Q', result, 4)[0]

    def native(self, function: int, *args: int) -> int:
        if len(args) > RPC_MAX_NATIVE_ARGS:
            raise PS4DebugError('A GTA native call has too many arguments.')
        args_address = self.scratch + RPC_ARGS_OFFSET
        block = bytearray(RPC_ARGS_OFFSET + RPC_MAX_NATIVE_ARGS * 8)
        struct.pack_into('<Q', block, 0x00, args_address)  # NativeArg_s return-value pointer
        struct.pack_into('<I', block, 0x08, len(args))
        struct.pack_into('<Q', block, 0x10, args_address)  # NativeArg_s argument-array pointer
        for index, value in enumerate(args):
            struct.pack_into('<Q', block, RPC_ARGS_OFFSET + index * 8, int(value) & 0xFFFFFFFFFFFFFFFF)
        self.write(self.scratch, bytes(block))
        self.call(function, self.scratch)
        returned = _read_process_memory(self.socket, self.pid, args_address, 8)
        return struct.unpack('<Q', returned)[0]

    def notify(self, message: str):
        payload = message.encode('utf-8') + b'\0'
        if len(payload) > MAX_NOTIFICATION_BYTES:
            raise PS4DebugError('The PS4 outfit popup text exceeds ps4debug-NG’s size limit.')
        _request(self.socket, CMD_CONSOLE_NOTIFY, struct.pack('<II', 222, len(payload)))
        self.socket.sendall(payload)
        self._check_status('show the PS4 outfit popup')


def _read_process_maps(connection: socket.socket, pid: int) -> list[dict]:
    """Read bounded process-map metadata; does not read or change mapped memory."""
    _request(connection, CMD_PROC_MAPS, struct.pack('<I', pid))
    (status,) = struct.unpack('<I', _recv_exact(connection, 4))
    if status != CMD_SUCCESS:
        raise PS4DebugError('The PS4 could not return the game process map.')

    (count,) = struct.unpack('<I', _recv_exact(connection, 4))
    if count > MAX_PROCESS_MAPS:
        raise PS4DebugError(f'The PS4 returned {count} process-map entries, over the {MAX_PROCESS_MAPS}-entry safety limit.')

    raw_entries = _recv_exact(connection, count * PROC_MAP_ENTRY.size)
    maps = []
    for index in range(count):
        offset = index * PROC_MAP_ENTRY.size
        raw_name, start, end, file_offset, protection = PROC_MAP_ENTRY.unpack_from(raw_entries, offset)
        name = raw_name.split(b'\0', 1)[0].decode('utf-8', 'replace')
        maps.append({
            'name': name,
            'start': start,
            'end': end,
            'file_offset': file_offset,
            'protection': protection,
        })
    return maps


def _probe_game_code(connection: socket.socket, pid: int, title_id: str) -> dict:
    """Compare 16 known GTA V 1.57 EU code bytes from the user's JDM log."""
    if title_id != 'CUSA00411':
        return {'profile': 'GTA V 1.57 EU', 'status': 'not-applicable'}

    observed = _read_process_memory(connection, pid, GTA_157_EU_PROBE_ADDRESS, len(GTA_157_EU_PROBE_BYTES))
    return {
        'profile': 'GTA V 1.57 EU',
        'address': f'0x{GTA_157_EU_PROBE_ADDRESS:X}',
        'signature_matches': observed == GTA_157_EU_PROBE_BYTES,
    }


def inspect_console(host: str) -> dict:
    """Read ps4debug-NG version, firmware, branding, and game process metadata."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise PS4DebugError('Enter the PS4 IPv4 address, such as 192.168.0.85.') from None

    if address.version != 4 or not address.is_private or address.is_loopback:
        raise PS4DebugError('Use the PS4 private IPv4 address on your local network.')

    with socket.create_connection((str(address), PS4DEBUG_PORT), timeout=3) as connection:
        connection.settimeout(3)

        _request(connection, CMD_VERSION)
        server_version = _read_length_prefixed(connection, 64).decode('ascii', 'replace')

        _request(connection, CMD_FW_VERSION)
        (firmware_number,) = struct.unpack('<H', _recv_exact(connection, 2))

        _request(connection, CMD_BRANDING)
        branding_data = _read_length_prefixed(connection, 256).split(b'\0', 1)[0]
        branding = branding_data.decode('utf-8', 'replace')

        _request(connection, CMD_PROC_LIST)
        (status,) = struct.unpack('<I', _recv_exact(connection, 4))
        if status != CMD_SUCCESS:
            raise PS4DebugError('The PS4 debug service could not list running processes.')
        (count,) = struct.unpack('<I', _recv_exact(connection, 4))
        if count > MAX_PROCESSES:
            raise PS4DebugError('The PS4 returned an unexpected process-list size.')

        raw_entries = _recv_exact(connection, count * 36)
        candidates = []
        for index in range(count):
            offset = index * 36
            name = raw_entries[offset:offset + 32].split(b'\0', 1)[0].decode('utf-8', 'replace')
            (pid,) = struct.unpack_from('<i', raw_entries, offset + 32)
            normalized_name = name.lower()
            if pid > 0 and ('eboot' in normalized_name or 'gta' in normalized_name):
                candidates.append((name, pid))

        game_processes = []
        for name, pid in candidates[:MAX_GAME_CANDIDATES]:
            try:
                info = _read_process_info(connection, pid)
            except PS4DebugError:
                continue
            if info['title_id'].startswith('CUSA') or 'gta' in name.lower():
                try:
                    info['code_probe'] = _probe_game_code(connection, pid, info['title_id'])
                except PS4DebugError:
                    info['code_probe'] = {'profile': 'GTA V 1.57 EU', 'status': 'unavailable'}
                game_processes.append(info)

    firmware = f'{firmware_number // 100}.{firmware_number % 100:02d}'
    return {
        'host': str(address),
        'port': PS4DEBUG_PORT,
        'server_version': server_version,
        'branding': branding,
        'firmware': firmware,
        'game_processes': game_processes,
    }


def _creator_job_copy_mailbox_target(host: str) -> tuple[dict, int]:
    """Locate the PRX mailbox in a loaded CUSA00411 game process, without changing memory."""
    console = inspect_console(host)
    process = next((item for item in console['game_processes']
                    if item['title_id'] == 'CUSA00411'), None)
    if process is None or process.get('code_probe', {}).get('signature_matches') is not True:
        raise PS4DebugError('Open GTA V EU CUSA00411 v1.57 and pass its live code-signature check first.')
    pid = int(process['pid'])
    cache_key = (console['host'], pid)
    cached = _JOB_COPY_MAILBOX_CACHE.get(cache_key)
    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(20)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        if cached is not None:
            raw = _read_process_memory(connection, pid, cached, JOB_COPY_MAILBOX_SIZE)
            if raw[:32] == JOB_COPY_MAILBOX_MARKER:
                abi, size = struct.unpack_from('<II', raw, 32)
                if abi == JOB_COPY_MAILBOX_ABI and size == JOB_COPY_MAILBOX_SIZE:
                    return process, cached
            _JOB_COPY_MAILBOX_CACHE.pop(cache_key, None)

        maps = _read_process_maps(connection, pid)
        named = [item for item in maps if item['protection'] & 1 and
                 ('gtav_menu' in item['name'].lower() or 'max1382' in item['name'].lower())]
        candidates = named
        if not candidates:
            # ps4debug-NG builds differ in map labels. Limit fallback probing to small writable
            # regions and 128 MiB total so an absent plugin marker cannot trigger a whole-game scan.
            candidates = [item for item in maps if item['protection'] & 3 == 3 and
                          0 < item['end'] - item['start'] <= 8 * 1024 * 1024]
            candidates.sort(key=lambda item: item['end'] - item['start'])
            remaining = 128 * 1024 * 1024
        else:
            remaining = 2 * 1024 * 1024 * 1024
        for region in candidates:
            start, end = int(region['start']), int(region['end'])
            if not named:
                if remaining <= 0:
                    break
                end = min(end, start + remaining)
                remaining -= end - start
            cursor = start
            tail = b''
            while cursor < end:
                amount = min(MAX_REMOTE_READ, end - cursor)
                block = _read_process_memory(connection, pid, cursor, amount)
                combined = tail + block
                search_from = 0
                while True:
                    found = combined.find(JOB_COPY_MAILBOX_MARKER, search_from)
                    if found < 0:
                        break
                    address = cursor - len(tail) + found
                    raw = _read_process_memory(connection, pid, address, JOB_COPY_MAILBOX_SIZE)
                    if raw[:32] == JOB_COPY_MAILBOX_MARKER:
                        abi, size = struct.unpack_from('<II', raw, 32)
                        if abi == JOB_COPY_MAILBOX_ABI and size == JOB_COPY_MAILBOX_SIZE:
                            _JOB_COPY_MAILBOX_CACHE[cache_key] = address
                            return process, address
                    search_from = found + 1
                tail = combined[-(len(JOB_COPY_MAILBOX_MARKER) - 1):]
                cursor += amount
    raise PS4DebugError('The Max Hub job-copy PRX mailbox was not found. Load the updated gtav_menu.prx and restart GTA V.')


def read_creator_job_copy_status(host: str) -> dict:
    """Read the standalone PRX job-copy status mailbox; does not write game memory."""
    process, address = _creator_job_copy_mailbox_target(host)
    with socket.create_connection((host, PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(10)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        raw = _read_process_memory(connection, int(process['pid']), address, JOB_COPY_MAILBOX_SIZE)
    request_sequence, ack_sequence = struct.unpack_from('<QQ', raw, 40)
    status, flags = struct.unpack_from('<II', raw, 56)
    source_id = raw[96:136].split(b'\0', 1)[0].decode('ascii', 'replace')
    name = raw[136:208].split(b'\0', 1)[0].decode('utf-8', 'replace')
    new_id = raw[208:248].split(b'\0', 1)[0].decode('ascii', 'replace')
    result = raw[248:376].split(b'\0', 1)[0].decode('utf-8', 'replace')
    return {'pid': int(process['pid']), 'status': JOB_COPY_STATUS_NAMES.get(status, 'unknown'),
            'status_code': status, 'flags': flags, 'request_sequence': request_sequence,
            'ack_sequence': ack_sequence, 'source_id': source_id, 'name': name,
            'new_id': new_id, 'result': result, 'read_only': True}


def submit_creator_job_copy(host: str, content_id: str, name: str = '') -> dict:
    """Queue one public job ID for the PRX game-thread UGC copier; never modifies the source."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{22}', content_id or ''):
        raise PS4DebugError('Enter a 22-character Rockstar job ID.')
    encoded_name = (name or '').encode('utf-8')
    if len(encoded_name) > 63 or b'\0' in encoded_name:
        raise PS4DebugError('The copy title must fit in 63 UTF-8 bytes and contain no NUL.')
    process, address = _creator_job_copy_mailbox_target(host)
    with socket.create_connection((host, PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(15)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        pid = int(process['pid'])
        raw = _read_process_memory(connection, pid, address, JOB_COPY_MAILBOX_SIZE)
        request_sequence, ack_sequence = struct.unpack_from('<QQ', raw, 40)
        status = struct.unpack_from('<I', raw, 56)[0]
        if status in (1, 2) or request_sequence != ack_sequence:
            raise PS4DebugError('A job-copy request is already pending or running on the PS4.')
        sequence = (request_sequence + 1) & 0xFFFFFFFFFFFFFFFF or 1
        source = content_id.encode('ascii').ljust(40, b'\0')
        title = encoded_name.ljust(72, b'\0')
        clear_new_id = bytes(40)
        clear_result = bytes(128)
        # Write request body first and sequence last, so the game-thread consumer never sees a
        # partially populated request. This is the only PS4 memory mutation in this operation.
        body = struct.pack('<I8i40s72s40s128s', 0, *([-2] * 8), source, title,
                           clear_new_id, clear_result)
        _write_process_memory(connection, pid, address + 60, body)
        _write_process_memory(connection, pid, address + 40, struct.pack('<Q', sequence))
    return {'pid': pid, 'request_sequence': sequence, 'source_id': content_id,
            'name': name, 'queued': True, 'result': 'queued for the GTA game thread'}


def _saved_outfit_target(host: str):
    """Open a signature-checked CUSA00411 1.57 process and validate outfit-array maps."""
    console = inspect_console(host)
    process = next((item for item in console['game_processes']
                    if item['title_id'] == 'CUSA00411'), None)
    if process is None or process.get('code_probe', {}).get('signature_matches') is not True:
        raise PS4DebugError('Open GTA V EU CUSA00411 v1.57 and pass its live code-signature check first.')

    pid = process['pid']
    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(20)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        maps = _read_process_maps(connection, pid)
        regions = (
            ('names', GTA_157_OUTFIT_NAMES_BASE, GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_NAME_SIZE),
            ('clothes drawable', GTA_157_OUTFIT_CLOTH_DRAW_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_CLOTH_STRIDE),
            ('clothes texture', GTA_157_OUTFIT_CLOTH_TEX_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_CLOTH_STRIDE),
            ('props drawable', GTA_157_OUTFIT_PROP_DRAW_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_PROP_STRIDE),
            ('props texture', GTA_157_OUTFIT_PROP_TEX_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_PROP_STRIDE),
        )
        for label, start, size in regions:
            region = next((item for item in maps
                           if item['start'] <= start and start + size <= item['end']), None)
            if region is None or not region['protection'] & 1:
                raise PS4DebugError(
                    f'The GTA saved-outfit {label} array at 0x{start:X} is not in a readable map; no memory was changed.'
                )
        return console, process, maps


def _save_gta_stats(host: str, pid: int, maps: list[dict]) -> None:
    """Force and wait for the checked 1.57 GTA stat save after an outfit-slot edit."""
    address = GTA_157_STAT_SAVE_ADDRESS
    pending_address = GTA_157_STAT_SAVE_PENDING_ADDRESS
    for label, native_address in (('stat_save', address),
                                  ('stat_save_pending_or_requested', pending_address)):
        region = next((item for item in maps
                       if item['start'] <= native_address < item['end'] and item['protection'] & 4), None)
        if region is None:
            raise PS4DebugError(
                f'GTA {label} is not in an executable CUSA00411 v1.57 map; the outfit was not committed.'
            )
    with socket.create_connection((host, PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(15)
        observed_save = _read_process_memory(connection, pid, address, len(GTA_157_STAT_SAVE_BYTES))
        observed_pending = _read_process_memory(
            connection, pid, pending_address, len(GTA_157_STAT_SAVE_PENDING_BYTES)
        )
    if observed_save != GTA_157_STAT_SAVE_BYTES:
        raise PS4DebugError('GTA stat_save signature mismatch at 0xECF0E0; the outfit was not committed.')
    if observed_pending != GTA_157_STAT_SAVE_PENDING_BYTES:
        raise PS4DebugError(
            'GTA stat_save_pending_or_requested signature mismatch at 0xECF1A0; the outfit was not committed.'
        )

    key = (host, pid)
    with _RPC_SESSION_LOCK:
        for old_key in [item for item in _RPC_SESSIONS if item[0] == host and item[1] != pid]:
            _RPC_SESSIONS.pop(old_key).close()
        session = _RPC_SESSIONS.get(key)
        if session is None or session.socket.fileno() < 0:
            session = _NativeReadSession(host, pid)
            _RPC_SESSIONS[key] = session
        try:
            # Do not overlap an existing wardrobe/stat save. This matches JDM's
            # Save-after-write sequence and prevents a queued save from racing the slot write.
            deadline = time.monotonic() + 15.0
            while session.native(pending_address) & 0xFF:
                if time.monotonic() >= deadline:
                    raise PS4DebugError('GTA already had a pending save that did not finish within 15 seconds.')
                time.sleep(0.1)
            # JDM's 1.8.11 save-after-write path uses STAT_SAVE(0, true, 3, false)
            # to force GTA to commit changes. The previous false argument could
            # report success while leaving the native outfit slot only in the
            # current process memory, so use the force flag for saved outfits.
            result = session.native(address, 0, 1, 3, 0)
            if result & 0xFF == 0:
                raise PS4DebugError('GTA stat_save returned false; the outfit slot is in memory but GTA did not confirm a save.')

            # Let the game process the request and wait for any reported pending
            # state to return to idle. If it completes synchronously, accept the
            # native's true return after a short settling window.
            deadline = time.monotonic() + 15.0
            settle_until = time.monotonic() + 0.5
            saw_pending = False
            while True:
                pending = bool(session.native(pending_address) & 0xFF)
                saw_pending = saw_pending or pending
                now = time.monotonic()
                if not pending and (saw_pending or now >= settle_until):
                    break
                if now >= deadline:
                    raise PS4DebugError('GTA accepted the save request but did not finish saving within 15 seconds.')
                time.sleep(0.1)
        except Exception:
            session.close()
            _RPC_SESSIONS.pop(key, None)
            raise


def _read_saved_outfit_slots_from_connection(connection: socket.socket, pid: int) -> list[dict]:
    names = _read_process_memory(
        connection, pid, GTA_157_OUTFIT_NAMES_BASE,
        GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_NAME_SIZE,
    )
    clothes_draw = _read_process_memory(
        connection, pid, GTA_157_OUTFIT_CLOTH_DRAW_BASE,
        GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_CLOTH_STRIDE,
    )
    clothes_tex = _read_process_memory(
        connection, pid, GTA_157_OUTFIT_CLOTH_TEX_BASE,
        GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_CLOTH_STRIDE,
    )
    props_draw = _read_process_memory(
        connection, pid, GTA_157_OUTFIT_PROP_DRAW_BASE,
        GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_PROP_STRIDE,
    )
    props_tex = _read_process_memory(
        connection, pid, GTA_157_OUTFIT_PROP_TEX_BASE,
        GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_PROP_STRIDE,
    )

    slots = []
    for slot in range(GTA_157_OUTFIT_SLOT_COUNT):
        name_start = slot * GTA_157_OUTFIT_NAME_SIZE
        raw_name = names[name_start:name_start + GTA_157_OUTFIT_NAME_SIZE].split(b'\0', 1)[0]
        name = raw_name.decode('utf-8', 'replace')
        cloth_start = slot * GTA_157_OUTFIT_CLOTH_STRIDE
        prop_start = slot * GTA_157_OUTFIT_PROP_STRIDE
        components = [{'id': 0, 'name': 'Face', 'drawable': None, 'texture': None,
                       'stored': False}]
        for component_id, label, field in GTA_157_OUTFIT_CLOTH_FIELDS:
            drawable = struct.unpack_from('<i', clothes_draw, cloth_start + field)[0]
            texture = struct.unpack_from('<i', clothes_tex, cloth_start + field)[0]
            if not -1 <= drawable <= 32767 or not -1 <= texture <= 32767:
                raise PS4DebugError(
                    f'The GTA outfit {slot + 1} {label} fields are outside the expected 1.57 range; no write was attempted.'
                )
            components.append({'id': component_id, 'name': label,
                               'drawable': drawable, 'texture': texture, 'stored': True})
        props = []
        for component_id, prop_id, label, field in GTA_157_OUTFIT_PROP_FIELDS:
            drawable = struct.unpack_from('<i', props_draw, prop_start + field)[0]
            texture = struct.unpack_from('<i', props_tex, prop_start + field)[0]
            if not -1 <= drawable <= 32767 or not -1 <= texture <= 32767:
                raise PS4DebugError(
                    f'The GTA outfit {slot + 1} {label} fields are outside the expected 1.57 range; no write was attempted.'
                )
            props.append({'id': prop_id, 'component_id': component_id, 'name': label,
                          'drawable': drawable, 'texture': texture})
        pairs = [(item['drawable'], item['texture']) for item in components[1:]]
        pairs.extend((item['drawable'], item['texture']) for item in props)
        has_values = any((drawable not in (0, -1) or texture not in (0, -1))
                         for drawable, texture in pairs)
        occupied = bool(name) or has_values
        values = {str(item['id']): {'drawable': item['drawable'], 'texture': item['texture']}
                  for item in components if item['stored']}
        values.update({str(item['component_id']): {'drawable': item['drawable'], 'texture': item['texture']}
                       for item in props})
        slots.append({'slot': slot + 1, 'name': name, 'occupied': occupied,
                      'values': values, 'components': components, 'props': props})
    return slots


def inspect_saved_outfits(host: str) -> dict:
    """Read GTA's native 20 saved-outfit slots from the signature-checked PS4 process."""
    console, process, _maps = _saved_outfit_target(host)
    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(20)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        slots = _read_saved_outfit_slots_from_connection(connection, process['pid'])
    return {'success': True, 'host': console['host'], 'pid': process['pid'],
            'title_id': process['title_id'], 'profile': 'GTA V CUSA00411 1.57',
            'slot_capacity': GTA_157_OUTFIT_SLOT_COUNT, 'slots': slots,
            'occupied_count': sum(1 for item in slots if item['occupied']),
            'source': 'signature-checked GTA process memory; Arise/JDM PS4 1.57 outfit arrays',
            'read_only': True}


def _write_process_memory(connection: socket.socket, pid: int, address: int, payload: bytes) -> None:
    """Write a bounded payload using ps4debug-NG's acknowledged process-write command."""
    if pid <= 0 or address < 0x10000 or not 0 < len(payload) <= MAX_REMOTE_WRITE:
        raise PS4DebugError('The requested GTA outfit write is outside the allowed bounds.')
    if address + len(payload) >= 0x0000800000000000:
        raise PS4DebugError('The requested GTA outfit write is outside user address space.')
    _request(connection, CMD_PROC_WRITE, struct.pack('<IQI', pid, address, len(payload)))
    (status,) = struct.unpack('<I', _recv_exact(connection, 4))
    if status != CMD_SUCCESS:
        raise PS4DebugError('ps4debug-NG refused the GTA outfit-slot write request.')
    connection.sendall(payload)
    (status,) = struct.unpack('<I', _recv_exact(connection, 4))
    if status != CMD_SUCCESS:
        raise PS4DebugError('ps4debug-NG did not acknowledge the GTA outfit-slot write.')


def save_native_outfit(host: str, name: str, values: dict, expected_pid: int | None = None,
                       target_slot: int | None = None) -> dict:
    """Save a complete appearance into an empty, optionally selected GTA-native outfit slot."""
    if target_slot is not None and (isinstance(target_slot, bool) or not isinstance(target_slot, int)
                                    or not 1 <= target_slot <= GTA_157_OUTFIT_SLOT_COUNT):
        raise PS4DebugError('Choose a GTA outfit slot from 1 to 20.')
    if not isinstance(name, str):
        raise PS4DebugError('Outfit name must be text.')
    name_bytes = name.strip().encode('utf-8')
    if not name_bytes or len(name_bytes) >= GTA_157_OUTFIT_NAME_SIZE:
        raise PS4DebugError('Enter an outfit name from 1 to 63 UTF-8 bytes.')
    if not isinstance(values, dict):
        raise PS4DebugError('Provide all clothing and prop pairs for the GTA outfit.')
    parsed = {0: (0, 0)}  # GTA saved-outfit arrays do not contain the face component.
    for component_id in range(1, 17):
        pair = values.get(str(component_id), values.get(component_id))
        if (not isinstance(pair, dict) or isinstance(pair.get('drawable'), bool)
                or not isinstance(pair.get('drawable'), int)
                or isinstance(pair.get('texture'), bool) or not isinstance(pair.get('texture'), int)):
            raise PS4DebugError(f'Outfit component {component_id} needs integer drawable and texture values.')
        drawable, texture = pair['drawable'], pair['texture']
        if component_id == 0:
            # Face is not part of GTA's saved-outfit arrays.
            parsed[component_id] = (drawable, texture)
            continue
        if component_id < 12:
            normal_pair = 0 <= drawable <= 32767 and 0 <= texture <= 32767
            clear_pair = drawable == -1 and texture == -1
            legacy_empty_pair = drawable == -1 and texture == 0
            if not (normal_pair or clear_pair or legacy_empty_pair):
                raise PS4DebugError(
                    f'GTA clothing component {component_id} must use drawable/texture 0..32767, '
                    'or -1/-1 (empty), or -1/0 (legacy empty).'
                )
        if component_id >= 12 and (not -1 <= drawable <= 32767 or not -1 <= texture <= 32767
                                   or (drawable == -1) != (texture == -1)):
            raise PS4DebugError(f'GTA prop {component_id} must use nonnegative values or -1/-1.')
        parsed[component_id] = (drawable, texture)

    console, process, maps = _saved_outfit_target(host)
    pid = process['pid']
    if expected_pid is not None and expected_pid != pid:
        raise PS4DebugError('GTA restarted since the appearance read. Read the character again before saving.')
    # Every targeted slot range must be readable and writable before any write begins.
    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(20)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        for label, start, size in (
            ('names', GTA_157_OUTFIT_NAMES_BASE, GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_NAME_SIZE),
            ('clothes drawable', GTA_157_OUTFIT_CLOTH_DRAW_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_CLOTH_STRIDE),
            ('clothes texture', GTA_157_OUTFIT_CLOTH_TEX_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_CLOTH_STRIDE),
            ('props drawable', GTA_157_OUTFIT_PROP_DRAW_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_PROP_STRIDE),
            ('props texture', GTA_157_OUTFIT_PROP_TEX_BASE,
             GTA_157_OUTFIT_SLOT_COUNT * GTA_157_OUTFIT_PROP_STRIDE),
        ):
            region = next((item for item in maps
                           if item['start'] <= start and start + size <= item['end']), None)
            if region is None or region['protection'] & 3 != 3:
                raise PS4DebugError(
                    f'The GTA saved-outfit {label} array is not in a readable/writable map; no memory was changed.'
                )
        current_slots = _read_saved_outfit_slots_from_connection(connection, pid)
        target = (current_slots[target_slot - 1] if target_slot is not None
                  else next((item for item in current_slots if not item['occupied']), None))
        if target is None:
            raise PS4DebugError('All 20 GTA outfit slots are occupied. No outfit was overwritten; free a GTA slot first.')
        if target['occupied']:
            raise PS4DebugError(
                f'GTA outfit slot {target["slot"]} is already occupied. Use the guarded replace action for that slot.'
            )
        slot_index = target['slot'] - 1
        # Read and preserve each complete per-slot block so padding/unknown fields survive.
        name_address = GTA_157_OUTFIT_NAMES_BASE + slot_index * GTA_157_OUTFIT_NAME_SIZE
        cloth_draw_address = GTA_157_OUTFIT_CLOTH_DRAW_BASE + slot_index * GTA_157_OUTFIT_CLOTH_STRIDE
        cloth_tex_address = GTA_157_OUTFIT_CLOTH_TEX_BASE + slot_index * GTA_157_OUTFIT_CLOTH_STRIDE
        prop_draw_address = GTA_157_OUTFIT_PROP_DRAW_BASE + slot_index * GTA_157_OUTFIT_PROP_STRIDE
        prop_tex_address = GTA_157_OUTFIT_PROP_TEX_BASE + slot_index * GTA_157_OUTFIT_PROP_STRIDE
        blocks = [
            (name_address, _read_process_memory(connection, pid, name_address, GTA_157_OUTFIT_NAME_SIZE)),
            (cloth_draw_address, _read_process_memory(connection, pid, cloth_draw_address, GTA_157_OUTFIT_CLOTH_STRIDE)),
            (cloth_tex_address, _read_process_memory(connection, pid, cloth_tex_address, GTA_157_OUTFIT_CLOTH_STRIDE)),
            (prop_draw_address, _read_process_memory(connection, pid, prop_draw_address, GTA_157_OUTFIT_PROP_STRIDE)),
            (prop_tex_address, _read_process_memory(connection, pid, prop_tex_address, GTA_157_OUTFIT_PROP_STRIDE)),
        ]
        updated = [bytearray(data) for _, data in blocks]
        updated[0][:] = name_bytes + b'\0' * (GTA_157_OUTFIT_NAME_SIZE - len(name_bytes))
        for component_id, _label, field in GTA_157_OUTFIT_CLOTH_FIELDS:
            drawable, texture = parsed[component_id]
            struct.pack_into('<i', updated[1], field, drawable)
            struct.pack_into('<i', updated[2], field, texture)
        for component_id, _prop_id, _label, field in GTA_157_OUTFIT_PROP_FIELDS:
            drawable, texture = parsed[component_id]
            struct.pack_into('<i', updated[3], field, drawable)
            struct.pack_into('<i', updated[4], field, texture)

        written = []
        try:
            for (address, original), data in zip(blocks, updated):
                _write_process_memory(connection, pid, address, bytes(data))
                written.append((address, original))
            readback = _read_saved_outfit_slots_from_connection(connection, pid)[slot_index]
            if readback['name'] != name_bytes.decode('utf-8', 'replace'):
                raise PS4DebugError('GTA did not retain the outfit name in its native slot; the prior slot data is being restored.')
            for component_id in range(1, 17):
                want = parsed[component_id]
                got = readback['values'][str(component_id)]
                if (got['drawable'], got['texture']) != want:
                    raise PS4DebugError('GTA read-back did not match the requested outfit; the prior slot data is being restored.')
            _save_gta_stats(console['host'], pid, maps)
        except Exception:
            rollback_errors = []
            for address, original in reversed(written):
                try:
                    _write_process_memory(connection, pid, address, original)
                except Exception as rollback_error:
                    rollback_errors.append(str(rollback_error))
            if rollback_errors:
                raise PS4DebugError(
                    'Outfit slot write failed and rollback was incomplete: ' + '; '.join(rollback_errors)
                )
            raise

    return {'success': True, 'host': console['host'], 'pid': pid,
            'title_id': process['title_id'], 'slot': slot_index + 1, 'name': name_bytes.decode('utf-8', 'replace'),
            'stored_in': 'GTA V native saved-outfit slot', 'applied_to_ped': False,
            'read_back_verified': True, 'gta_stat_save_returned_true': True,
            'face_component_stored': False}


def update_native_outfit_prop(host: str, slot: int, expected_name: str, prop_component_id: int,
                              expected_drawable: int, expected_texture: int,
                              drawable: int, texture: int,
                              expected_pid: int | None = None) -> dict:
    """Compare-and-swap one GTA-native saved prop, preserving every other outfit field."""
    if isinstance(slot, bool) or not isinstance(slot, int) or not 1 <= slot <= GTA_157_OUTFIT_SLOT_COUNT:
        raise PS4DebugError('Choose a GTA outfit slot from 1 to 20.')
    if prop_component_id not in {item[0] for item in GTA_157_OUTFIT_PROP_FIELDS}:
        raise PS4DebugError('The requested component is not a stored GTA outfit prop.')
    if (not isinstance(expected_name, str) or not expected_name.strip()
            or any(isinstance(v, bool) or not isinstance(v, int)
                   for v in (expected_drawable, expected_texture, drawable, texture))):
        raise PS4DebugError('Provide the exact slot name and integer old/new prop values.')
    if not -1 <= drawable <= 32767 or not -1 <= texture <= 32767 or (drawable == -1) != (texture == -1):
        raise PS4DebugError('GTA props must use nonnegative drawable/texture values or -1/-1.')

    console, process, maps = _saved_outfit_target(host)
    pid = process['pid']
    if expected_pid is not None and expected_pid != pid:
        raise PS4DebugError('GTA restarted since the slot read. Read the slot again before saving.')
    prop = next(item for item in GTA_157_OUTFIT_PROP_FIELDS if item[0] == prop_component_id)
    _component_id, _prop_id, label, field = prop
    slot_index = slot - 1
    draw_address = GTA_157_OUTFIT_PROP_DRAW_BASE + slot_index * GTA_157_OUTFIT_PROP_STRIDE + field
    tex_address = GTA_157_OUTFIT_PROP_TEX_BASE + slot_index * GTA_157_OUTFIT_PROP_STRIDE + field
    name_address = GTA_157_OUTFIT_NAMES_BASE + slot_index * GTA_157_OUTFIT_NAME_SIZE
    for address, size, label_map in ((name_address, GTA_157_OUTFIT_NAME_SIZE, 'name'),
                                     (draw_address, 4, f'{label} drawable'),
                                     (tex_address, 4, f'{label} texture')):
        region = next((item for item in maps
                       if item['start'] <= address and address + size <= item['end']), None)
        if region is None or region['protection'] & 3 != 3:
            raise PS4DebugError(f'The native GTA outfit {label_map} is not in a readable/writable map; no memory was changed.')

    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(20)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        slots = _read_saved_outfit_slots_from_connection(connection, pid)
        current = slots[slot_index]
        current_prop = current['values'][str(prop_component_id)]
        if current['name'] != expected_name or (current_prop['drawable'], current_prop['texture']) != (
                expected_drawable, expected_texture):
            raise PS4DebugError('GTA slot changed since it was read. No memory was changed; read the slot again.')

        original_draw = _read_process_memory(connection, pid, draw_address, 4)
        original_tex = _read_process_memory(connection, pid, tex_address, 4)
        written = []
        try:
            _write_process_memory(connection, pid, draw_address, struct.pack('<i', drawable))
            written.append((draw_address, original_draw))
            _write_process_memory(connection, pid, tex_address, struct.pack('<i', texture))
            written.append((tex_address, original_tex))
            readback = _read_saved_outfit_slots_from_connection(connection, pid)[slot_index]
            got = readback['values'][str(prop_component_id)]
            if readback['name'] != expected_name or (got['drawable'], got['texture']) != (drawable, texture):
                raise PS4DebugError('GTA native slot read-back did not match; restoring the prior prop values.')
        except Exception:
            rollback_errors = []
            for address, original in reversed(written):
                try:
                    _write_process_memory(connection, pid, address, original)
                except Exception as rollback_error:
                    rollback_errors.append(str(rollback_error))
            if rollback_errors:
                raise PS4DebugError('The prop update failed and rollback was incomplete: ' + '; '.join(rollback_errors))
            raise

    return {'success': True, 'host': console['host'], 'pid': pid, 'title_id': process['title_id'],
            'slot': slot, 'name': expected_name, 'component_id': prop_component_id, 'component': label,
            'drawable': drawable, 'texture': texture, 'stored_in': 'GTA V native saved-outfit slot',
            'read_back_verified': True, 'other_outfit_fields_changed': False}


def replace_native_outfit_values(host: str, slot: int, expected_name: str, expected_values: dict,
                                 values: dict, expected_pid: int | None = None,
                                 name: str | None = None) -> dict:
    """Replace name and clothing/prop values in one native slot after an exact fresh read."""
    if isinstance(slot, bool) or not isinstance(slot, int) or not 1 <= slot <= GTA_157_OUTFIT_SLOT_COUNT:
        raise PS4DebugError('Choose a GTA outfit slot from 1 to 20.')
    if not isinstance(expected_name, str) or not expected_name.strip():
        raise PS4DebugError('The exact saved GTA outfit name is required.')
    replacement_name = expected_name if name is None else name.strip() if isinstance(name, str) else ''
    name_bytes = replacement_name.encode('utf-8')
    if not name_bytes or len(name_bytes) >= GTA_157_OUTFIT_NAME_SIZE:
        raise PS4DebugError('Enter an outfit name from 1 to 63 UTF-8 bytes.')

    def parse_values(data: dict, label: str) -> dict[int, tuple[int, int]]:
        if not isinstance(data, dict):
            raise PS4DebugError(f'{label} outfit values are missing.')
        parsed = {}
        for component_id in range(1, 17):
            pair = data.get(str(component_id), data.get(component_id))
            if (not isinstance(pair, dict) or isinstance(pair.get('drawable'), bool)
                    or not isinstance(pair.get('drawable'), int)
                    or isinstance(pair.get('texture'), bool) or not isinstance(pair.get('texture'), int)):
                raise PS4DebugError(f'{label} outfit component {component_id} needs integer drawable/texture values.')
            drawable, texture = pair['drawable'], pair['texture']
            if component_id < 12:
                # GTA native saved outfits can legitimately store an absent hair/drawable
                # as -1/0. Preserve that exact pair when reading and replacing a slot.
                normal_pair = 0 <= drawable <= 32767 and 0 <= texture <= 32767
                clear_pair = drawable == -1 and texture == -1
                legacy_empty_pair = drawable == -1 and texture == 0
                if not (normal_pair or clear_pair or legacy_empty_pair):
                    raise PS4DebugError(
                        f'GTA clothing component {component_id} must use drawable/texture 0..32767, '
                        'or -1/-1 (empty), or -1/0 (legacy empty).'
                    )
            elif not -1 <= drawable <= 32767 or not -1 <= texture <= 32767 or (drawable == -1) != (texture == -1):
                raise PS4DebugError(f'GTA prop {component_id} must use nonnegative values or -1/-1.')
            parsed[component_id] = (drawable, texture)
        return parsed

    expected = parse_values(expected_values, 'Expected')
    replacement = parse_values(values, 'Replacement')
    console, process, maps = _saved_outfit_target(host)
    pid = process['pid']
    if expected_pid is not None and expected_pid != pid:
        raise PS4DebugError('GTA restarted since the slot read. Read the slot again before saving.')

    slot_index = slot - 1
    ranges = (
        ('name', GTA_157_OUTFIT_NAMES_BASE + slot_index * GTA_157_OUTFIT_NAME_SIZE, GTA_157_OUTFIT_NAME_SIZE),
        ('clothing drawables', GTA_157_OUTFIT_CLOTH_DRAW_BASE + slot_index * GTA_157_OUTFIT_CLOTH_STRIDE,
         GTA_157_OUTFIT_CLOTH_STRIDE),
        ('clothing textures', GTA_157_OUTFIT_CLOTH_TEX_BASE + slot_index * GTA_157_OUTFIT_CLOTH_STRIDE,
         GTA_157_OUTFIT_CLOTH_STRIDE),
        ('prop drawables', GTA_157_OUTFIT_PROP_DRAW_BASE + slot_index * GTA_157_OUTFIT_PROP_STRIDE,
         GTA_157_OUTFIT_PROP_STRIDE),
        ('prop textures', GTA_157_OUTFIT_PROP_TEX_BASE + slot_index * GTA_157_OUTFIT_PROP_STRIDE,
         GTA_157_OUTFIT_PROP_STRIDE),
    )
    blocks = []
    for label, address, size in ranges:
        region = next((item for item in maps if item['start'] <= address and address + size <= item['end']), None)
        if region is None or region['protection'] & 3 != 3:
            raise PS4DebugError(f'The native GTA outfit {label} are not in a readable/writable map; no memory was changed.')

    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(20)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        current = _read_saved_outfit_slots_from_connection(connection, pid)[slot_index]
        if current['name'] != expected_name:
            raise PS4DebugError('GTA slot name changed since it was read. No memory was changed; read the slot again.')
        for component_id, wanted in expected.items():
            got = current['values'][str(component_id)]
            if (got['drawable'], got['texture']) != wanted:
                raise PS4DebugError(f'GTA outfit component {component_id} changed since it was read. No memory was changed.')

        for label, address, size in ranges:
            blocks.append((address, _read_process_memory(connection, pid, address, size)))
        updated = [bytearray(data) for _, data in blocks]
        updated[0][:] = name_bytes + b'\0' * (GTA_157_OUTFIT_NAME_SIZE - len(name_bytes))
        for component_id, _label, field in GTA_157_OUTFIT_CLOTH_FIELDS:
            draw, tex = replacement[component_id]
            struct.pack_into('<i', updated[1], field, draw)
            struct.pack_into('<i', updated[2], field, tex)
        for component_id, _prop_id, _label, field in GTA_157_OUTFIT_PROP_FIELDS:
            draw, tex = replacement[component_id]
            struct.pack_into('<i', updated[3], field, draw)
            struct.pack_into('<i', updated[4], field, tex)

        written = []
        try:
            for (address, original), data in zip(blocks, updated):
                _write_process_memory(connection, pid, address, bytes(data))
                written.append((address, original))
            readback = _read_saved_outfit_slots_from_connection(connection, pid)[slot_index]
            if readback['name'] != replacement_name or any(
                    (readback['values'][str(component_id)]['drawable'],
                     readback['values'][str(component_id)]['texture']) != replacement[component_id]
                    for component_id in range(1, 17)):
                raise PS4DebugError('GTA native slot read-back did not match; restoring the prior outfit values.')
            _save_gta_stats(console['host'], pid, maps)
        except Exception:
            rollback_errors = []
            for address, original in reversed(written):
                try:
                    _write_process_memory(connection, pid, address, original)
                except Exception as rollback_error:
                    rollback_errors.append(str(rollback_error))
            if rollback_errors:
                raise PS4DebugError('The outfit update failed and rollback was incomplete: ' + '; '.join(rollback_errors))
            raise

    return {'success': True, 'host': console['host'], 'pid': pid, 'title_id': process['title_id'],
            'slot': slot, 'name': replacement_name, 'stored_in': 'GTA V native saved-outfit slot',
            'read_back_verified': True, 'gta_stat_save_returned_true': True,
            'other_outfit_fields_changed': False,
            'values': {str(key): {'drawable': pair[0], 'texture': pair[1]} for key, pair in replacement.items()}}


def send_console_notification(host: str, message: str) -> None:
    """Show a short PS4 system notification through ps4debug-NG."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise PS4DebugError('Enter the PS4 IPv4 address, such as 192.168.0.85.') from None
    if address.version != 4 or not address.is_private or address.is_loopback:
        raise PS4DebugError('Use the PS4 private IPv4 address on this local network.')
    if not isinstance(message, str) or not message.strip():
        raise PS4DebugError('Notification text cannot be empty.')
    payload = message.strip().encode('utf-8') + b'\0'
    if len(payload) > MAX_NOTIFICATION_BYTES:
        raise PS4DebugError(f'Notification text must be {MAX_NOTIFICATION_BYTES - 1} UTF-8 bytes or fewer.')

    with socket.create_connection((str(address), PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(15)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        body = struct.pack('<II', 222, len(payload))
        _request(connection, CMD_CONSOLE_NOTIFY, body)
        connection.sendall(payload)
        try:
            (status,) = struct.unpack('<I', _recv_exact(connection, 4))
        except TimeoutError:
            raise TimeoutError(
                'ps4debug-NG did not acknowledge the popup. It may still have appeared; check the PS4 before retrying.'
            ) from None
        if status != CMD_SUCCESS:
            raise PS4DebugError('ps4debug-NG refused the PS4 notification request.')


def inspect_game_maps(host: str) -> dict:
    """Return selected read-only memory-map ranges for the running EU GTA process."""
    console = inspect_console(host)
    process = next((item for item in console['game_processes'] if item['title_id'] == 'CUSA00411'), None)
    if process is None:
        raise PS4DebugError('Open GTA V CUSA00411 before requesting its process map.')
    if process.get('code_probe', {}).get('signature_matches') is not True:
        raise PS4DebugError('The GTA V 1.57 EU code signature did not match; process-map inspection is disabled for this build.')

    address = ipaddress.ip_address(console['host'])
    with socket.create_connection((str(address), PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(30)
        maps = _read_process_maps(connection, process['pid'])

    selected = []
    for entry in maps:
        name = entry['name']
        covers_global_candidate = entry['start'] <= GTA_157_GLOBAL_TABLE_CANDIDATE < entry['end']
        covers_code_probe = entry['start'] <= GTA_157_EU_PROBE_ADDRESS < entry['end']
        if 'eboot' not in name.lower() and not covers_global_candidate and not covers_code_probe:
            continue
        protection = entry['protection']
        selected.append({
            'name': name or '(unnamed)',
            'start': f"0x{entry['start']:X}",
            'end': f"0x{entry['end']:X}",
            'size': entry['end'] - entry['start'],
            'protection': f"0x{protection:X}",
            'readable': bool(protection & 1),
            'writable': bool(protection & 2),
            'executable': bool(protection & 4),
            'contains_global_table_candidate': covers_global_candidate,
            'contains_code_probe': covers_code_probe,
        })

    return {
        'host': console['host'],
        'port': PS4DEBUG_PORT,
        'pid': process['pid'],
        'title_id': process['title_id'],
        'region_count': len(maps),
        'map_entry_size': PROC_MAP_ENTRY.size,
        'candidate_global_table_address': f'0x{GTA_157_GLOBAL_TABLE_CANDIDATE:X}',
        'regions': selected,
        'read_only': True,
    }


def _signed_i32(value: int) -> int:
    return struct.unpack('<i', struct.pack('<I', value & 0xFFFFFFFF))[0]


def inspect_player_outfit(host: str, show_popup: bool = True) -> dict:
    """Read the live player ped's component and prop variations via verified 1.57 natives.

    No clothing native is invoked. ps4debug installs a small RPC stub and allocates a bounded
    scratch page once per GTA PID so the documented native handlers can return their read values.
    All function addresses and signatures are checked against the local 1.57 ELF profile before
    the first native call; the RPC session is cached for subsequent reads in this app process.
    """
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise PS4DebugError('Enter the PS4 IPv4 address, such as 192.168.0.85.') from None
    if address.version != 4 or not address.is_private or address.is_loopback:
        raise PS4DebugError('Use the PS4 private IPv4 address on your local network.')

    console = inspect_console(str(address))
    process = next((item for item in console['game_processes'] if item['title_id'] == 'CUSA00411'), None)
    if process is None or process.get('code_probe', {}).get('signature_matches') is not True:
        raise PS4DebugError('Open GTA V EU CUSA00411 v1.57 and pass its live code-signature check first.')

    pid = process['pid']
    with socket.create_connection((str(address), PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(30)
        maps = _read_process_maps(connection, pid)
        for name, (native_address, expected) in GTA_157_PED_NATIVES.items():
            region = next((item for item in maps
                           if item['start'] <= native_address < item['end'] and item['protection'] & 4), None)
            if region is None:
                raise PS4DebugError(f'{name} is not in an executable CUSA00411 v1.57 map; no native was called.')
            observed = _read_process_memory(connection, pid, native_address, len(expected))
            if observed != expected:
                raise PS4DebugError(f'{name} signature mismatch at 0x{native_address:X}; no native was called.')

    host_key = str(address)
    with _RPC_SESSION_LOCK:
        # If GTA restarted, discard a cached channel for its old process before allocating for the
        # new PID. The old game's RPC allocation disappears with that process.
        for key in [key for key in _RPC_SESSIONS if key[0] == host_key and key[1] != pid]:
            _RPC_SESSIONS.pop(key).close()
        key = (host_key, pid)
        session = _RPC_SESSIONS.get(key)
        if session is None or session.socket.fileno() < 0:
            session = _NativeReadSession(host_key, pid)
            _RPC_SESSIONS[key] = session

        try:
            handler = lambda name: GTA_157_PED_NATIVES[name][0]
            ped = session.native(handler('PLAYER_PED_ID')) & 0xFFFFFFFF
            if ped == 0 or ped > 0x7FFFFFFF:
                raise PS4DebugError(f'PLAYER_PED_ID returned an invalid handle ({ped}).')
            gender = 'Male' if session.native(handler('IS_PED_MALE'), ped) & 0xFF else 'Female'
            components = []
            for component_id, name in GTA_157_COMPONENTS:
                drawable = _signed_i32(session.native(handler('GET_PED_DRAWABLE_VARIATION'), ped, component_id))
                texture = _signed_i32(session.native(handler('GET_PED_TEXTURE_VARIATION'), ped, component_id))
                if not 0 <= drawable <= 32767 or not 0 <= texture <= 32767:
                    raise PS4DebugError(f'{name} returned an out-of-range drawable/texture; readout stopped.')
                components.append({'id': component_id, 'name': name, 'drawable': drawable, 'texture': texture})

            props = []
            for prop_id, name in GTA_157_PROPS:
                drawable = _signed_i32(session.native(handler('GET_PED_PROP_INDEX'), ped, prop_id))
                texture = -1 if drawable == -1 else _signed_i32(
                    session.native(handler('GET_PED_PROP_TEXTURE_INDEX'), ped, prop_id)
                )
                if drawable < -1 or drawable > 32767 or texture < -1 or texture > 32767:
                    raise PS4DebugError(f'{name} returned an out-of-range prop value; readout stopped.')
                props.append({'id': prop_id, 'name': name, 'drawable': drawable, 'texture': texture})
            popup_parts = [f"{item['name']} {item['drawable']}/{item['texture']}" for item in components]
            popup_parts.extend(
                f"{item['name']} " + ('none' if item['drawable'] < 0 else f"{item['drawable']}/{item['texture']}")
                for item in props
            )
            popup_message = f"Max 1382 Hub · {gender}\n" + ' | '.join(popup_parts)
            if show_popup:
                session.notify(popup_message)
        except Exception:
            # Do not silently reuse a session after a failed RPC or an invalid native result.
            session.close()
            _RPC_SESSIONS.pop((host_key, pid), None)
            raise

    return {
        'host': host_key,
        'port': PS4DEBUG_PORT,
        'pid': pid,
        'title_id': process['title_id'],
        'firmware': console['firmware'],
        'ped_handle': ped,
        'gender': gender,
        'components': components,
        'props': props,
        'ps4_popup_message': popup_message,
        'read_only_game_values': True,
        'ps4debug_rpc_used': True,
        'temporary_rpc_memory': True,
    }


def inspect_creator_state(host: str) -> dict:
    """Read candidate Creator globals for the signature-matched CUSA00411 1.57 build.

    The type/subtype globals are cross-build candidates validated against the live LTS
    screen in this session. The job-ID global is adjacent to the PS4-bytecode-matched
    load flag, but still needs a direct PS4 code reference before it is used for writes.
    This function is strictly read-only.
    """
    console = inspect_console(host)
    process = next((item for item in console['game_processes'] if item['title_id'] == 'CUSA00411'), None)
    if process is None or process.get('code_probe', {}).get('signature_matches') is not True:
        raise PS4DebugError('Open GTA V CUSA00411 1.57 EU and pass the live code-signature check first.')

    with socket.create_connection((console['host'], PS4DEBUG_PORT), timeout=5) as connection:
        connection.settimeout(30)
        _request(connection, CMD_VERSION)
        _read_length_prefixed(connection, 64)
        pid = process['pid']
        maps = _read_process_maps(connection, pid)

        def mapped(address: int, size: int) -> bool:
            return any(item['start'] <= address and address + size <= item['end']
                       and item['protection'] & 1 for item in maps)

        if not mapped(GTA_157_GLOBAL_TABLE_CANDIDATE, 64 * 8):
            raise PS4DebugError('The CUSA00411 1.57 global table is not in a readable process map.')
        blocks = struct.unpack('<64Q', _read_process_memory(
            connection, pid, GTA_157_GLOBAL_TABLE_CANDIDATE, 64 * 8
        ))

        def global_address(global_id: int, size: int) -> int:
            block = (global_id >> 18) & 0x3F
            slot = global_id & 0x3FFFF
            base = blocks[block]
            if not base:
                raise PS4DebugError(f'Global block {block} is unallocated.')
            address = base + 8 * slot
            if not mapped(address, size):
                raise PS4DebugError(f'Candidate global {global_id} is not readable.')
            return address

        despawn_global_address = global_address(GTA_157_DESPAWN_GLOBAL_ID, 8)
        type_address = global_address(GTA_157_CREATOR_TYPE_GLOBAL_ID, 8)
        subtype_address = global_address(GTA_157_CREATOR_SUBTYPE_GLOBAL_ID, 8)
        flag_address = global_address(GTA_157_LOAD_JOB_FLAG_GLOBAL_ID, 8)
        id_address = global_address(GTA_157_LOAD_JOB_ID_GLOBAL_ID, 32)

        despawn_global = _read_process_memory(connection, pid, despawn_global_address, 8)
        creator_type = struct.unpack('<i', _read_process_memory(connection, pid, type_address, 4))[0]
        creator_subtype = struct.unpack('<i', _read_process_memory(connection, pid, subtype_address, 4))[0]
        load_flag = struct.unpack('<i', _read_process_memory(connection, pid, flag_address, 4))[0]
        load_id_bytes = _read_process_memory(connection, pid, id_address, 32)

    raw_id = load_id_bytes.split(b'\0', 1)[0]
    load_id = raw_id.decode('ascii', 'replace')
    load_id_well_formed = (
        len(raw_id) == 22
        and all(char.isascii() and (char.isalnum() or char in '_-') for char in load_id)
    )
    creator_name = 'LTS' if creator_type == 0 and creator_subtype == 5 else (
        'Outside a recognized LTS state' if creator_type == -1 else 'Other/unrecognized Creator state'
    )
    return {
        'host': console['host'],
        'port': PS4DEBUG_PORT,
        'firmware': console['firmware'],
        'pid': pid,
        'title_id': process['title_id'],
        'globals_base': f'0x{GTA_157_GLOBAL_TABLE_CANDIDATE:X}',
        'despawn_global_id': GTA_157_DESPAWN_GLOBAL_ID,
        'despawn_global_bytes': despawn_global.hex(' '),
        'creator_type': creator_type,
        'creator_subtype': creator_subtype,
        'creator_state': creator_name,
        'load_flag_candidate': load_flag,
        'load_id_candidate': load_id,
        'load_id_candidate_raw_hex': load_id_bytes.hex(' '),
        'load_id_candidate_all_zero': not any(load_id_bytes),
        'load_id_well_formed': load_id_well_formed,
        'load_id_global_id': GTA_157_LOAD_JOB_ID_GLOBAL_ID,
        'load_id_mapping_verified': False,
        'read_only': True,
        'note': 'Candidate state only. The load ID has no direct PS4 bytecode reference; no write was performed.',
    }
