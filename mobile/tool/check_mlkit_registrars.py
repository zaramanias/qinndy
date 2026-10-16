#!/usr/bin/env python3
"""Inspect final APK DEX, not just R8 seeds. Requires Android SDK dexdump."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

REGISTRARS = (
    'com.google.mlkit.common.internal.CommonComponentRegistrar',
    'com.google.mlkit.vision.text.internal.TextRegistrar',
    'com.google.mlkit.vision.common.internal.VisionCommonRegistrar',
)


def registrar_status(dump, name):
    descriptor = 'L' + name.replace('.', '/') + ';'
    for block in re.split(r'(?m)^Class #', dump):
        if not re.search(r"Class descriptor\s*:\s*'" + re.escape(descriptor) + "'", block):
            continue
        access = re.search(r'Access flags\s*:\s*0x([0-9a-fA-F]+)', block)
        constructor = False
        # Split method records so public/()V cannot accidentally match another method.
        direct = block.split('Direct methods', 1)[-1].split('Virtual methods', 1)[0]
        for method in re.split(r'(?m)^\s*#\d+\s*:', direct):
            flags = re.search(r'access\s*:\s*0x([0-9a-fA-F]+)', method)
            if (re.search(r"name\s*:\s*'<init>'", method)
                    and re.search(r"type\s*:\s*'\(\)V'", method)
                    and flags and int(flags[1], 16) & 1
                    and re.search(r'code\s*-\s*\n\s*registers\s*:', method)):
                constructor = True
        return {'class_public': bool(access and int(access[1], 16) & 1),
                'public_no_arg_constructor': constructor}
    return None


def inspect(apk, dexdump):
    statuses = {name: None for name in REGISTRARS}
    with tempfile.TemporaryDirectory(prefix='qinndy-release-dex-') as folder, zipfile.ZipFile(apk) as archive:
        for name in archive.namelist():
            if not re.fullmatch(r'classes\d*\.dex', name): continue
            target = Path(folder) / name
            target.write_bytes(archive.read(name))
            dump = subprocess.check_output([str(dexdump), str(target)], text=True,
                                           stderr=subprocess.DEVNULL, timeout=60)
            for registrar in REGISTRARS:
                status = registrar_status(dump, registrar)
                if status is not None: statuses[registrar] = status
    ok = all(status and status['class_public'] and status['public_no_arg_constructor']
             for status in statuses.values())
    return {'ok': ok, 'apk_sha256': hashlib.sha256(Path(apk).read_bytes()).hexdigest(),
            'registrars': statuses}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('apk', type=Path)
    parser.add_argument('--dexdump', required=True, type=Path)
    args = parser.parse_args()
    result = inspect(args.apk, args.dexdump)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['ok'] else 1)
