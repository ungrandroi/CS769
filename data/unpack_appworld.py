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
        restore = []
        for entry in bundle['members']:
            name = Path(entry['file'])
            if name.is_absolute() or '..' in name.parts or name.parts[0] != 'AppWorld':
                raise ValueError('Unexpected archive member path')
            check(Path(temporary) / name, entry)
            target = data / name
            if target.exists():
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
                if digest == entry['sha256']:
                    check(target, entry)
                    continue
                if digest not in entry.get('previous_sha256', []):
                    raise ValueError(f'Existing file differs from published versions: {name}')
            restore.append(entry)
        for entry in restore:
            target = data / entry['file']
            target.parent.mkdir(parents=True, exist_ok=True)
            staging = target.with_suffix(target.suffix + '.tmp')
            shutil.copyfile(Path(temporary) / entry['file'], staging)
            staging.replace(target)
    print('Verified and restored 50 AppWorld trajectories under data/AppWorld/.')


if __name__ == '__main__':
    main()
