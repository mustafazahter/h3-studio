#!/usr/bin/env python3
"""Assemble colab/H3_Studio.ipynb from colab/cells/*. Run: python3 colab/build_notebook.py

Cell order is fixed in CELLS. *.md files become markdown cells; *.py files become code cells
(cellView "form" when the first line is a #@title). Outputs are always empty.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CELLS = ['00_intro.md', '01_setup.py', '02_nodes.py', '03_models.py', '04_start.py', '05_tunnel.py', '05_mcp.py', '06_diag.py']
OUT = HERE / 'H3_Studio.ipynb'


def lines(text: str):
    parts = text.rstrip('\n').split('\n')
    return [p + '\n' for p in parts[:-1]] + [parts[-1]]


def build() -> dict:
    cells = []
    for i, name in enumerate(CELLS):
        text = (HERE / 'cells' / name).read_text(encoding='utf-8')
        meta = {'id': f'h3s{i:02d}'}
        if name.endswith('.md'):
            cells.append({'cell_type': 'markdown', 'metadata': meta, 'id': meta['id'], 'source': lines(text)})
            continue
        if text.startswith('#@title'):
            meta['cellView'] = 'form'
        cells.append({'cell_type': 'code', 'metadata': meta, 'id': meta['id'], 'execution_count': None,
                      'outputs': [], 'source': lines(text)})
    return {
        'cells': cells,
        'metadata': {
            'accelerator': 'GPU',
            'colab': {'gpuType': 'L4', 'provenance': [], 'name': 'H3 Studio'},
            'kernelspec': {'display_name': 'Python 3', 'name': 'python3'},
            'language_info': {'name': 'python'},
        },
        'nbformat': 4,
        'nbformat_minor': 5,
    }


if __name__ == '__main__':
    nb = build()
    OUT.write_text(json.dumps(nb, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'wrote {OUT} ({len(nb["cells"])} cells)')
    sys.exit(0)
