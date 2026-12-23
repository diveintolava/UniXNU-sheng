"""Verify the 16 GiB lab installation before publishing any images."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tomllib

work = Path(os.environ['WORK_DIR'])
boot = work / 'boot/boot-16gb.img'
with boot.open('rb') as stream:
    header = stream.read(44)
if not (0 < boot.stat().st_size <= 201326592 and header[:8] == b'ANDROID!'
        and struct.unpack_from('<I', header, 40)[0] == 4 and header[12:16] == bytes(4)):
    raise SystemExit('Invalid embedded boot image or boot_b size exceeded')
if b'sheng-root-partition\0' not in (work / 'kernel/kernel.macho').read_bytes():
    raise SystemExit('Missing partition selector in kernel')
config = tomllib.loads(subprocess.check_output(
    ['mtype', '-i', str(work / 'payload/payload.img'), '::/EFI/UniXNU/unixnu.toml'], text=True))
entries = {e['id']: e for e in config['entry']}
if config['boot']['default'] != 'xnu' or entries['install']['confirm_args'] != ['data-reset=1 aks-data-identity=2']:
    raise SystemExit('Unexpected default or installation menu')
for name in ('xnu', 'install'):
    args = entries[name]['args'].split()
    selectors = [a for a in args if a.split('=')[0] in ('sheng-root-partition', 'root-part', 'data-reset')]
    if selectors != ['sheng-root-partition=unixnu'] or 'data-persist=2' not in args:
        raise SystemExit(f'Unexpected partition or Data settings for {name}')
if os.environ['BUILD_ROOT'] == 'true':
    root = work / 'userdata/userdata-root.img'
    report = json.loads(root.with_suffix('.json').read_text())
    if (report['partition'] != 'unixnu' or report['userdata_bytes'] != 256 << 30
            or report['image_bytes'] != root.stat().st_size
            or root.stat().st_size + (4 << 20) > 11794799 * 4096
            or [w['name'] for w in report['windows']] != ['OS', 'SystemOS', 'App']
            or [o['name'] for o in report['objects']] != ['OS.vroot', 'SystemOS.vroot', 'App.vroot']):
        raise SystemExit('Unexpected root image layout')
