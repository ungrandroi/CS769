"""Restore the selected AppWorld trajectories using its official bundle format."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile


def check(path, expected):
    if path.stat().st_size != expected['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest() != expected['sha256']:
        raise ValueError(f'File integrity check failed for {path.name}')


def main():
    from appworld.common.constants import PASSWORD, SALT
    from appworld.common.utils import unpack_bundle

    data = Path(__file__).resolve().parent
    manifest = json.loads((data / 'manifest.json').read_text())
    bundle = manifest['appworld_bundle']
    archive = data / bundle['file']
    check(archive, bundle)
    with tempfile.TemporaryDirectory() as temporary:
        unpack_bundle(str(archive), temporary, PASSWORD, SALT)
        for entry in bundle['members']:
            name = Path(entry['file'])
            if name.is_absolute() or '..' in name.parts or name.parts[0] != 'AppWorld':
                raise ValueError('Unexpected archive member path')
            check(Path(temporary) / name, entry)
            target = data / name
            if target.exists():
                check(target, entry)
        for entry in bundle['members']:
            target = data / entry['file']
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            staging = target.with_suffix(target.suffix + '.tmp')
            shutil.copyfile(Path(temporary) / entry['file'], staging)
            staging.replace(target)
    print('Verified and restored 50 AppWorld trajectories under data/AppWorld/.')


if __name__ == '__main__':
    main()
