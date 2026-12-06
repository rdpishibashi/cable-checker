"""展開接続図の出現の選択: 一覧表の行が指す展開接続図の出現を集め、向き（端末1・2 とケーブル記号の − ＋ の対応）を決め、行ごとに1つ選ぶ。

同じケーブル番号が一覧表に複数行あるときは、行と出現の割り当てを全探索で決める（`assign_occurrences`）。`ctx`（`CheckContext`）は読むだけ（割り当ての結果は `ctx.assignment` へ書く）。"""

import itertools

from ..cell_values import codes as _codes, values as _values
from ..patterns import fab_pattern_regex, resolve
from .keys import code_match, core_count


def schematic_names(ctx, patterns):
    """接続図パターンが指す展開接続図（405 のセット。`schematic_targets()` と同じ）。"""
    return sorted({d['drawing_number'] for p in patterns for d in resolve(fab_pattern_regex(p), ctx.by_name_405)})


def _side_names(occ, side):
    return [e['name'] for w in occ['wires'] for e in [w['ends'].get(side)] if e and e['name']]


def _orientation(row, occ):
    """機器符号が合う向きを決める。

    Returns: {'status': 'OK'|'片側'|'NG'|'読めない'|'符号なし', 'sides': {1: '-'|'+', 2: ...}, 'known': 向きが決まったか,
              'match': {i: True|False|None（符号が空）}, 'names': {'-': [...], '+': [...]}}
    """
    names = {s: _side_names(occ, s) for s in '-+'}
    codes = {i: _codes(row.get(f'端末{i}_機器符号')) for i in (1, 2)}
    fwd, rev = {1: '-', 2: '+'}, {1: '+', 2: '-'}

    def match(sides):
        return {i: (all(code_match(c, names[sides[i]]) for c in codes[i]) if codes[i] else None) for i in (1, 2)}

    out = {'status': '読めない', 'sides': fwd, 'known': False, 'match': match(fwd), 'names': names}
    if not occ['wires'] or not (names['-'] or names['+']):
        return out
    mf, mr = match(fwd), match(rev)
    nf, nr = sum(v is True for v in mf.values()), sum(v is True for v in mr.values())
    sides, m = (fwd, mf) if nf >= nr else (rev, mr)
    given = [v for v in m.values() if v is not None]
    out.update(sides=sides, match=m, known=max(nf, nr) >= 1)
    if not given:
        out['status'] = '符号なし'
    elif all(given):
        out['status'] = 'OK'
    else:
        out['status'] = '片側' if max(nf, nr) >= 1 else 'NG'
    return out


_STATUS_RANK = {'OK': 0, '片側': 1, '符号なし': 2, 'NG': 3, '読めない': 4}


def occurrences_of(ctx, row):
    """接続図パターンが当たった図面にある、この行のケーブル番号の出現 [(図面, 読み取り結果, 出現)]。"""
    out = []
    for name in schematic_names(ctx, _values(row.get('接続図パターン'))):
        d = ctx.by_name_405[name]
        s = d.get('schematic')
        if not s:
            continue
        out += [(d, s, occ) for occ in s['occurrences'] if occ['cable'] == row['ケーブル番号']]
    return out


def pick_occurrence(ctx, row):
    """接続図パターンが当たった図面にある、このケーブル番号の出現のうち、機器符号の判定が最も良いもの。無ければ None。"""
    cands = [(d, s, occ, _orientation(row, occ)) for d, s, occ in occurrences_of(ctx, row)]
    if not cands:
        return None
    chosen = ctx.assignment.get(id(row))
    if chosen is not None:      # 同じケーブル番号が一覧表に複数行あるとき: ケーブル番号ごとに決めた行と出現の割り当て
        d, s, occ, orient = next((c for c in cands if c[2] is chosen), cands[0])
    else:
        d, s, occ, orient = min(cands, key=lambda c: _STATUS_RANK[c[3]['status']])
    return {'drawing': d, 'schematic': s, 'occ': occ, 'orient': orient, 'title': s.get('title', '')}


def side_evidence(occ, side):
    """記号のこちら側の端すべての、ユニットの根拠（領域の名称候補・機器の文字・近傍の文字）を集める。"""
    regions, devices, nearby, labelled = [], [], {}, False
    for w in occ['wires']:
        e = w['ends'].get(side)
        if not e or e['kind'] is None:
            continue
        labelled = labelled or bool(e['name'])
        regions += [n for n in e['regions'] if n not in regions]
        devices += [t for t in e['devices'] if t not in devices]
        for first, dist, full in e['nearby']:
            if first not in nearby or dist < nearby[first][0]:
                nearby[first] = (dist, full)
    return {'regions': regions, 'devices': devices, 'nearby': nearby, 'labelled': labelled}


def is_single_multicore(row, occ, n_fab_conns):
    """多芯ケーブルを1本の線で描いたもの（ピン・線番は図面に無い。機器符号だけ照合する）。"""
    if occ['how'] != 'single':
        return False
    return ((core_count(row) or 0) > 1 or n_fab_conns > 1
            or 'ACCESSORY' in (row.get('ケーブル種類') or '').upper())


_ASSIGN_LIMIT = 5000     # 全探索する割り当ての数の上限（超えたら行ごとに最も判定のよい出現）


def assign_occurrences(ctx):
    """同じケーブル番号が一覧表に複数行あるとき、行と展開接続図の出現の割り当てを、ケーブル番号ごとに決める。

    判定の悪さ（`_STATUS_RANK`）の合計が最小で、同じ出現を複数の行が使う数がなるべく少ない割り当て（全探索）。出現が行より少なければ重複してよい。
    評価順に早い者勝ちで取ると、あとの行がより合う出現を取れないため。"""
    for cable, rows in ctx.cable_rows.items():
        if len(rows) < 2:
            continue
        options = []
        for row in rows:
            cands = [(occ, _STATUS_RANK[_orientation(row, occ)['status']]) for _d, _s, occ in occurrences_of(ctx, row)]
            if not cands:
                options = None
                break
            options.append(cands)
        if not options:
            continue
        total = 1
        for cands in options:
            total *= len(cands)
        if total > _ASSIGN_LIMIT:
            continue
        best = None
        for combo in itertools.product(*options):
            cost = sum(c for _o, c in combo)
            dup = len(combo) - len({id(o) for o, _c in combo})
            if best is None or (cost, dup) < best[0]:
                best = ((cost, dup), combo)
        for row, (occ, _c) in zip(rows, best[1]):
            ctx.assignment[id(row)] = occ
