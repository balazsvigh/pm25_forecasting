#!/usr/bin/env python3
"""Export only the deterministic scheduler source; no data, weights or secrets."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT=Path(__file__).resolve().parents[1]
FILES=('.github/workflows/pm25-update.yml','operational/run_hosted.py',
       'operational/scheduled_update.py','tests/test_scheduled_update.py',
       'operational/SCHEDULER.md')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();out=a.output.resolve()
    if out.exists():p.error('Choose a fresh output directory; existing files are preserved')
    if out==ROOT or ROOT.is_relative_to(out):p.error('Output must not contain project sources')
    if subprocess.check_output(['git','-C',str(ROOT),'status','--porcelain'],text=True).strip():p.error('Commit reviewed changes first so the export matches its provenance revision')
    out.mkdir(parents=True)
    hashes={}
    for name in FILES:
        dest=out/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/name,dest);hashes[name]=hashlib.sha256(dest.read_bytes()).hexdigest()
    # Explicit packages make unittest imports portable in minimal runner repos.
    (out/'tests/__init__.py').write_text('')
    (out/'README.md').write_text((ROOT/'operational/SCHEDULER.md').read_text())
    (out/'.gitignore').write_text('__pycache__/\n*.py[cod]\n.env\noperational/runner_logs/\n')
    revision=subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip()
    manifest={'research_revision':revision,'files_sha256':hashes,
              'contains_credentials':False,'contains_model_weights':False,
              'agent_required':False,'cloud_schedule_activated':False,
              'required_repository_visibility':'public','runner_label':'ubuntu-latest',
              'artifact_uploads':False,'actions_caches':False}
    (out/'SOURCE.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(out)

if __name__=='__main__':main()
