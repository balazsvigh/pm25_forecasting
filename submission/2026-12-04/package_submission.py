#!/usr/bin/env python3
"""Build the reviewed hand-in ZIP from a clean Git revision; stdlib only."""
import argparse
import hashlib
import importlib.util
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVIDENCE = (
    'results/weather_comparison_20261008/comparison/report.md',
    'results/weather_comparison_20261008/comparison/comparison.json',
    'results/objective_experiment_runs_20261010/comparison/report.md',
    'operational/functional_audit_20261023.json',
    'operational/public_demo_audit_20261204.json',
    'operational/live_forecast_example_20261204.json',
    'website/hosted/deployment.json',
    'GIT_HISTORY.md',
)

def git(*args):
    return subprocess.check_output(['git', '-C', str(ROOT), *args], text=True).strip()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=HERE / 'csomag_W2_vegleges')
    args = parser.parse_args()
    out = args.output.resolve()
    if out == ROOT or out == HERE or ROOT.is_relative_to(out):
        parser.error('Output must not contain project or document sources')
    if out.exists():
        parser.error('Output exists; choose a fresh --output directory to preserve it')
    if git('status', '--porcelain', '--untracked-files=normal'):
        parser.error('Commit reviewed changes first; the bundle must match a clean revision')
    documents = ('dokumentacio.html', 'Vigh_Balazs_PM25_Atlas.pdf', 'UTMUTATO.txt',
                 'bemutato.py', 'ellenorzes.json', 'bongeszos_ellenorzes.txt', 'funkcionalis_ellenorzes.txt')
    for name in documents:
        if not (HERE / name).is_file():
            parser.error('Required document missing: ' + name)
    out.mkdir(parents=True)
    for name in documents:
        shutil.copy2(HERE / name, out / name)
    shutil.copytree(HERE / 'kepek', out / 'kepek')
    for name in EVIDENCE:
        destination = out / 'bizonyitekok' / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, destination)
    spec = importlib.util.spec_from_file_location('pm25_site_build', ROOT / 'website/build.py')
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    builder.build(output=out / 'demo')
    # Self-contained Worker contains the frozen inference export, not original
    # training tensors/checkpoints or production environment credentials.
    live_worker=ROOT/'website/hosted/dist/server/index.js'
    if not live_worker.is_file():parser.error('Build the live Worker first using the trusted local runtime export')
    (out/'live/dist/server').mkdir(parents=True)
    (out/'live/scripts').mkdir()
    shutil.copy2(live_worker,out/'live/dist/server/index.js')
    shutil.copy2(ROOT/'website/hosted/scripts/serve.mjs',out/'live/scripts/serve.mjs')
    (out/'live/package.json').write_text('{"type":"module","private":true}\n')
    # All refs retain the actual existing history; no backdating or remote push.
    subprocess.run(['git', '-C', str(ROOT), 'bundle', 'create', str(out / 'pm25_forecasting.bundle'), '--all'], check=True)
    subprocess.run(['git', '-C', str(ROOT), 'bundle', 'verify', str(out / 'pm25_forecasting.bundle')], check=True, capture_output=True)
    manifest = {'submission_date': '2026-12-04', 'author': 'Vigh Balázs',
                'course': 'Alkalmazott mesterséges intelligencia a gyakorlatban',
                'task_id': 'W2', 'task_title': 'Levegőminőség-előrejelző',
                'git_head': git('rev-parse', 'HEAD'), 'history': 'Git bundle --all',
                'demo': 'Historical only; 8 stations, 24 saved forecasts; no live API',
                'live_demo': 'Node22+; self-contained frozen inference; live EEA/weather; loopback only; ephemeral in-memory storage',
                'excluded': ['credentials', 'training arrays', 'original PyTorch checkpoints', 'virtual environments'],
                'evidence_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in EVIDENCE}}
    (out / 'csomag_jegyzek.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    files = sorted(path for path in out.rglob('*') if path.is_file())
    (out / 'SHA256SUMS.txt').write_text(''.join(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.relative_to(out).as_posix()}\n' for path in files), encoding='utf-8')
    archive = out.parent / 'W2_Levegominoseg_Elorejelzo_Vigh_Balazs_VEGLEGES.zip'
    if archive.exists():
        parser.error('Archive already exists; preserve it or choose another output parent')
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED) as z:
        for path in sorted(out.rglob('*')):
            if path.is_file():
                z.write(path, 'PM25_Atlas/' + path.relative_to(out).as_posix())
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise RuntimeError('ZIP integrity check failed')
    print(archive)
    print('Git revision:', manifest['git_head'])
    print('ZIP SHA256:', hashlib.sha256(archive.read_bytes()).hexdigest())

if __name__ == '__main__':
    main()
