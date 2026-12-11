"""Run: python3 colab/tests/test_notebook.py  -- rebuilds the notebook in memory, validates structure, compiles every code cell."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_notebook as B  # noqa: E402

nb = B.build()
assert nb['nbformat'] == 4 and nb['cells']
ids = [c['id'] for c in nb['cells']]
assert len(ids) == len(set(ids))
disk = json.loads(B.OUT.read_text(encoding='utf-8')) if B.OUT.exists() else None
assert disk == nb, 'colab/H3_Studio.ipynb is stale: run python3 colab/build_notebook.py'
for c in nb['cells']:
    assert c['cell_type'] in ('code', 'markdown')
    if c['cell_type'] == 'code':
        assert c['outputs'] == [] and c['execution_count'] is None
        src = ''.join(c['source'])
        src = '\n'.join('pass' if re.match(r'\s*[!%]', l) else l for l in src.split('\n'))
        compile(src, c['id'], 'exec')
        print('ok', c['id'], src.split('\n')[0][:70])
print('notebook valid')
