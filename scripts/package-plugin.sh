#!/usr/bin/env bash
set -Eeuo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
cd -- "$root"
test -f dist/index.js || { echo 'run pnpm build first' >&2; exit 1; }

mkdir -p release
version=$(node -p "require('./package.json').version")
python3 - "$root" "release/decky-neural-rendering-v$version.zip" <<'PY'
from pathlib import Path
import sys, zipfile
root, output = map(Path, sys.argv[1:])
include = ('dist/index.js', 'engines.json', 'py_modules/dnr.py', 'py_modules/dnr_library.py', 'main.py', 'plugin.json', 'package.json', 'README.md', 'LICENSE', 'THIRD_PARTY.md')
files = []
for item in include:
    path = root / item
    files.extend(path.rglob('*') if path.is_dir() else [path])
for path in files:
    if path.is_symlink() or path.name.casefold() in {'nvngx_dlssnr.dll', 'dlssnr.bin'}:
        sys.exit(f'Refusing to package {path}')
with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
    for path in sorted(files):
        if not path.is_dir() and '__pycache__' not in path.parts:
            archive.write(path, Path('decky-neural-rendering') / path.relative_to(root))
print(output)
PY
