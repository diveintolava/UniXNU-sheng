"""Stage only the installed volume identity and signed headers for an offline boot update.

A CI-only packed block carries the APFS UUID into UniXNU's kernel configuration.
Never publish the resulting temporary boot image. The owner restores the exact
original Data seed into the new FAT locally before packing boot_b.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import uuid

work = Path(os.environ['WORK_DIR'])
device = Path(__file__).resolve().parents[2]
policies = device / 'scripts/policies/macos-27.3-26C5035r'
seed = work / 'runtime/data.dbr'
metadata = work / 'update.json'


def prepare():
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    encoded = event['inputs'].get('install_profile')
    if not encoded:
        raise SystemExit('Set install_profile for the existing installation')
    profile = json.loads(base64.b64decode(encoded, validate=True))
    identity = str(uuid.UUID(profile['uuid'])).upper()
    print('::add-mask::' + identity)
    for name in ('OS', 'SystemOS', 'App'):
        path = policies / name
        previous = json.loads((path / 'verification.json').read_text())
        for filename in ('manifest.header.bin', 'trusted-key.bin', 'verification.json'):
            value = base64.b64decode(profile['policies'][name][filename], validate=True)
            (path / filename).write_bytes(value)
        current = json.loads((path / 'verification.json').read_text())
        for field in ('volume_uuid', 'image_bytes', 'image_sha256', 'blocks_verified'):
            if current[field] != previous[field]:
                raise SystemExit(f'Incompatible root window {name}: {field}')
    board = device / 'board.toml'
    text = board.read_text()
    tag = '"native-ufs-root=1", "sheng-root-partition=unixnu",'
    if text.count(tag) != 1:
        raise SystemExit('Missing dedicated macOS root selector')
    board.write_text(text.replace(tag, tag + ' "enable-jobs=com.openssh.sshd", "log-bluetooth=3",'))
    seed.parent.mkdir(exist_ok=True, parents=True)
    block = bytearray(4096)
    block[32:36] = b'APSB'
    block[240:256] = uuid.UUID(identity).bytes
    with seed.open('xb') as stream:
        stream.write(struct.pack('<8sIIQQQQ', b'DBRDISK1', 1, 4096, 210 << 30, 1, 0, 4096) + block)
    metadata.write_text(json.dumps(dict(data_volume_uuid=identity,
        build_marker_sha256=hashlib.sha256(seed.read_bytes()).hexdigest())))


def stage():
    info = json.loads(metadata.read_text())
    manifest = json.loads((work / 'package.manifest.json').read_text())
    runtime = manifest['runtime']
    if (runtime['data_volume_uuid'] != info['data_volume_uuid'] or
            runtime['inputs']['data_ramdisk'] != info['build_marker_sha256'] or
            hashlib.sha256(seed.read_bytes()).hexdigest() != info['build_marker_sha256']):
        raise SystemExit('Wrong volume identity or unexpected Data generation')
    fat = work / 'payload/payload.img'
    marker = subprocess.check_output(['mtype', '-i', str(fat), '::/EFI/UniXNU/Payloads/scratch-data.img'])
    if marker != seed.read_bytes():
        raise SystemExit('Unexpected payload seed')
    for arg in ('enable-jobs=com.openssh.sshd', 'log-bluetooth=3'):
        if arg not in manifest['kernel_command_line'].split():
            raise SystemExit('Missing ' + arg)
    # Only export the FAT and manifests. No flashable images with a placeholder seed.
    dest = Path('parts')
    dest.mkdir()
    for path in (fat, work / 'payload/payload.json', work / 'package.manifest.json', metadata):
        path.replace(dest / path.name)
    subprocess.run(['mdel', '-i', str(dest / fat.name), '::/EFI/UniXNU/Payloads/scratch-data.img'], check=True)
    (dest / 'payload.img').rename(dest / 'payload-without-seed.fat')


if __name__ == '__main__':
    {'prepare': prepare, 'stage': stage}[sys.argv[1]]()
