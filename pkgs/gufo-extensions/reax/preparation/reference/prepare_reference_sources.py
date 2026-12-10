#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify/extract exact upstream Transformers source; install no dependencies.

Use the existing pinned Torch environment. `--wheel` allows entirely offline
operation. The wheel is software source only; this does not acquire model bytes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,default=Path(__file__).with_name('reference-sources.json'))
    p.add_argument('--wheel',type=Path)
    p.add_argument('--destination',type=Path,required=True)
    a=p.parse_args();pins=json.loads(a.manifest.read_text());wheel=pins['transformers_wheel']
    path=a.wheel or a.destination.parent/wheel['filename']
    if not path.exists():
        path.parent.mkdir(parents=True,exist_ok=True)
        with urllib.request.urlopen(wheel['url']) as src,path.open('wb') as dst:
            while block:=src.read(1024*1024):dst.write(block)
    if sha(path)!=wheel['sha256']:raise SystemExit('wheel SHA256 does not match pinned source')
    a.destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(path) as archive:
        # Refuse path escapes, even though the archive is already hash-verified.
        for member in archive.infolist():
            if not (a.destination/member.filename).resolve().is_relative_to(a.destination.resolve()):
                raise SystemExit('unsafe wheel member')
        archive.extractall(a.destination)
    for relative,expected in pins['transformers_files'].items():
        if sha(a.destination/relative)!=expected:raise SystemExit(f'extracted source mismatch: {relative}')
    print(json.dumps({'wheel_sha256':sha(path),'destination':str(a.destination),'version':wheel['version'],
                      'dependencies_installed':False,'verified_files':len(pins['transformers_files'])}))

if __name__=='__main__':main()
