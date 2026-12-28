#!/usr/bin/env bash
set -Eeuo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
cd -- "$root"
test -f dist/index.js || { echo 'run pnpm build first' >&2; exit 1; }

python3 -m compileall -q main.py py_modules

mkdir -p release
version=$(node -p "require('./package.json').version")
if [[ ${GITHUB_REF_TYPE:-} == tag && $GITHUB_REF_NAME != "v$version" ]]; then
    echo "Tag does not match package.json" >&2; exit 1
fi
python3 - "$root" "release/decky-neural-rendering-v$version.zip" <<'PY'
from pathlib import Path
import hashlib, json, shutil, sys, zipfile
root, output = map(Path, sys.argv[1:])
include = (
    'py_modules', 'settings.json', 'dist/index.js', 'engines.json',
    'main.py', 'plugin.json', 'package.json', 'README.md', 'LICENSE', 'THIRD_PARTY.md',
)
files = []
for item in include:
    path = root / item
    files.extend(path.rglob('*') if path.is_dir() else [path])
for path in files:
    if '__pycache__' in path.parts or path.suffix == '.pyc':
        continue
    if path.is_symlink() or path.name.casefold() in {'nvngx_dlssnr.dll', 'dlssnr.bin'}:
        sys.exit(f'Refusing to package {path}')
with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for path in sorted(files):
        if not path.is_dir() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            archive.write(path, Path('decky-neural-rendering') / path.relative_to(root))
# Also provide a stable unversioned alias for Decky's "Install Plugin from URL" latest link.
latest_alias = output.with_name('decky-neural-rendering.zip')
shutil.copyfile(output, latest_alias)
# Keep the release API subset used by the updater available without API quota.
metadata = output.with_name('update.json')
version = json.loads((root / 'package.json').read_text())['version']
metadata.write_text(json.dumps({
    'tag_name': f'v{version}', 'draft': False, 'prerelease': False,
    'assets': [{'name': output.name, 'size': output.stat().st_size,
                'digest': 'sha256:' + hashlib.sha256(output.read_bytes()).hexdigest()}],
}, indent=2) + '\n')
print(output, latest_alias, metadata)
PY
