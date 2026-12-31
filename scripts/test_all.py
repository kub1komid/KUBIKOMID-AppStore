"""Run each native regression test once, isolating test processes."""
from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
tests=sorted((root/'tests').glob('test_*.py'))
for p in tests:
    print('===',p.name,'===',flush=True)
    subprocess.run([sys.executable,str(p)],cwd=root,check=True)
print(f'PASS: {len(tests)} test modules.',flush=True)
