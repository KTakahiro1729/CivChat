"""分類定義の変更事実を時点つきで残す記録専用層。

過去の残余行は書き換えず、インデックスで参照する。
再分類の実行は既存の経路（実装判断・創発ゲート）でのみ起き、
この層は事実の記録だけを担う。記録は世界の判定の入力にならない。
"""

from copy import deepcopy

import residuals


SOURCES = ('implementation', 'gate', 'experiment')


def append(w, *, change, basis=None, source):
    if not isinstance(change, dict) or not all(
        isinstance(change.get(key), str) for key in ('category', 'action')
    ):
        raise ValueError('change must contain string category and action')
    if source not in SOURCES:
        raise ValueError('invalid reclassification source')
    if basis is None:
        basis = {}
    if not isinstance(basis, dict):
        raise ValueError('basis must be a dict')

    refs = basis.get('residual_refs', [])
    count = len(w.get('residual_log', []))
    if not isinstance(refs, list) or any(
        not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < count
        for index in refs
    ):
        raise ValueError('residual_refs must be a list of valid residual indices')

    entry = dict(period=w['period'], change=deepcopy(change),
                 basis=deepcopy(basis), source=source)
    w.setdefault('reclassification_log', []).append(entry)
    # Return a copy, like the readers do: handing out the stored dict
    # itself would let a caller rewrite the recorded history (U-43).
    return deepcopy(entry)


def entries(w):
    return deepcopy(w.get('reclassification_log', []))


def for_residual(w, index):
    return [deepcopy(entry) for entry in w.get('reclassification_log', [])
            if index in entry['basis'].get('residual_refs', [])]


def classified_view(w):
    latest = {}
    for entry in w.get('reclassification_log', []):
        for index in entry['basis'].get('residual_refs', []):
            if index not in latest or entry['period'] >= latest[index]['period']:
                latest[index] = entry

    view = residuals.entries(w)
    for index, row in enumerate(view):
        entry = latest.get(index)
        row['classification'] = None if entry is None else dict(
            change=deepcopy(entry['change']), period=entry['period'],
            source=entry['source'],
        )
    return view
