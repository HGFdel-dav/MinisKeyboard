#!/usr/bin/env python3
"""Local CI structure and shell syntax; never submits GitHub jobs."""
from pathlib import Path
import subprocess,tempfile,yaml,json
P=Path(__file__).resolve().parents[1]
workflow=yaml.safe_load((P/'.github/workflows/ci.yml').read_text())
steps=workflow['jobs']['build']['steps']
names=[s['name'] for s in steps]
ordered=['Preflight exact SDK 15.5 dependency toolchain',
 'Fetch and verify explicitly pinned public sources',
 'Build verify and stage complete Rime inputs',
 'Require complete Rime and shared-support inputs',
 'Resolve pinned CocoaPods','Run static and source-contract checks',
 'Run native-required host contracts','Archive iOS app and keyboard extensions']
assert [names.index(s) for s in ordered]==sorted(names.index(s) for s in ordered)
assert workflow['permissions']=={'contents':'read'}
all_runs='\n'.join(s.get('run','') for s in steps)
for required in ('--toolchain-only','--build','--artifact-dir','--apply --replace',
                 'check_rime_input_native.py --require-native','check_rime_lifecycle_native.py --require-native'):
 assert required in all_runs,required
assert 'continue-on-error' not in (P/'.github/workflows/ci.yml').read_text()
assert next(s for s in steps if s['name']=='Upload build diagnostics even on failure')['if']=='always()'
with tempfile.TemporaryDirectory() as d:
 count=0
 for s in steps:
  if 'run' not in s:continue
  p=Path(d)/(str(count)+'.sh');p.write_text(s['run'])
  result=subprocess.run(['bash','-n',str(p)],capture_output=True,text=True)
  assert result.returncode==0,(s['name'],result.stderr)
  count+=1
print(json.dumps({'status':'WORKFLOW_SOURCE_AND_SHELL_SYNTAX_PASS','run_blocks':count,
                  'github_jobs_submitted':0,'toolchain_availability':'NOT_PROVEN'}))
