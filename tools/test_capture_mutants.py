#!/usr/bin/env python3
"""Run the actual JS test suite against three deliberately broken source copies."""
from pathlib import Path
import subprocess,json
root=Path(__file__).resolve().parents[1]
source=(root/'Packages/HamsterKeyboardKit/Sources/Resources/MinisVoice/minis-capture.js').read_text()
out=root.parent/'local-checks-20261130'/'mutants';out.mkdir(parents=True,exist_ok=True)
changes={
 'late-permission':("if (s.closed) { stream.getTracks().forEach(t => t.stop()); return; }", "if (s.closed) { return; }"),
 'no-watchdog':("if (performance.now() - s.heartbeat > 3000)","if (false)"),
 'late-pcm':("if (s.closed || active !== s) return;", "if (false) return;"),
}
results=[]
for name,(old,new) in changes.items():
    assert source.count(old)==1
    script=out/f'{name}.js';script.write_text(source.replace(old,new))
    with (out/f'{name}.log').open('w') as f:
        r=subprocess.run(['node',str(root/'tools/test_capture_js.cjs'),str(script)],stdout=f,stderr=subprocess.STDOUT,timeout=30)
    results.append({'name':name,'exit':r.returncode,'rejected':r.returncode!=0})
print(json.dumps(results))
assert all(x['rejected'] for x in results), 'test suite accepted a broken capture path'
