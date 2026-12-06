"""項目グループ「芯線」（線番・PIN・色）のセルと、製作図の接続（左右の値）を線番設定表・展開接続図の芯線に対応づける照合。"""

import itertools
import re
from collections import Counter

from ..cell_values import is_color as _is_color, squash as _squash
from ..symbols import NA, NG, OK, SEVERITY, UNREAD, WEAK, worst as _worst
from .cell import Cell
from .items import B_EXCLUDING_SG, B_MATCH, B_NO_ROW, B_UNREAD, DRAIN
from .occurrences import occurrences_of


def _conn_vals(c):
    """製作図の接続の左の値・右の値（見出しの「線番」と「PIN No.」は同義。同じ端に両方あれば PIN No.）。`*n` は n 番目の端子（n）として扱う。"""
    vals = []
    for k in (1, 2):
        v = (c.get(f'端{k}_PIN No.') or c.get(f'端{k}_線番') or '').strip().lstrip('*')
        if v:
            vals.append(_squash(v))
    return vals


def _conn_choices(c):
    """製作図の接続の左右の値の組の候補（`Counter` のリスト）。同じ端に PIN No. と線番の両方があれば、どちらを芯線のピンに当ててもよい
    （見出しの「線番」と「PIN No.」は同義。見出しが逆に書かれた図面 EE3298-537-85C がある。ユーザー決定 2026-11-23）。`*n` は n。"""
    alts = []
    for k in (1, 2):
        vs = [_squash(v.strip().lstrip('*')) for v in (c.get(f'端{k}_PIN No.') or '', c.get(f'端{k}_線番') or '')]
        vs = list(dict.fromkeys(v for v in vs if v))
        if vs:
            alts.append(vs)
    return [Counter(choice) for choice in itertools.product(*alts)] if alts else []


def conn_info(d, c, wire_row):
    """製作図の端が2つの接続1本の事実。`*n` は線番設定表の行の値で置き換える。"""
    raw = c.get('端1_線番') or c.get('端2_線番') or ''
    m = re.fullmatch(r'\*(\d+)', raw.strip())
    resolved = raw
    conn_id = ''
    if m:
        conn_id = raw.strip()
        resolved = (wire_row or {}).get(f'線番{m.group(1)}', '') if wire_row else ''
    labels = [x.strip() for x in (c.get('ラベル') or '').split(' | ') if x.strip()]
    # 表の見出し「線番」と「PIN No.」は同義。左の値・右の値の組として、芯線の両端のピンに当てる（同じ端に両方あれば PIN No.）。`*n` は n 番目の端子（n）として扱う
    return {'drawing': d['drawing_number'], 'pins': (c.get('端1_PIN No.') or '', c.get('端2_PIN No.') or ''),
            'raw': raw, 'id': conn_id, 'number': resolved, 'colors': [x for x in labels if _is_color(x)], 'vals': _conn_vals(c),
            'choices': _conn_choices(c)}


def _wire_matrix(fab_conns, wire_row, pick, multi):
    """製作図の接続ごとに、展開接続図の芯線と比べた PIN・線番・色の判定を返す。

    Returns: {'rows': [接続ごとの dict], 'extras': [製作図に対応が無い 405 の芯線], 'pin_unread': 405 のピンが1つも読めない}
    """
    conns = [conn_info(d, c, wire_row) for d, c in fab_conns]
    out = {'rows': [], 'extras': [], 'pin_unread': False}
    wires, labels405 = [], {'number': set(), 'color': set()}
    comparable = pick is not None and not multi
    shield = pick['occ'].get('_shield') if comparable else None   # 展開接続図のケーブル記号のシールド（破線＋端の楕円）
    if comparable:
        for w in pick['occ']['wires']:
            p = {s: ((w['ends'].get(s) or {}).get('pin') or '') for s in '-+'}
            wires.append({'pins': p, 'pool': Counter(_squash(x) for x in p.values() if x), 'labels': w['labels'], 'src': w})
            for x in w['labels'][:2]:
                labels405['color' if _is_color(x) else 'number'].add(_squash(x))
        out['pin_unread'] = not any(w['pool'] for w in wires)
    # 線番の列の値（`1`・`-` など）も、芯線のピンに当たれば一致（見出しの「線番」と「PIN No.」は同義）
    pin_keys = {_squash(x) for w in wires for x in w['pins'].values() if x}
    used, assign = set(), {}
    for j, c in enumerate(conns):
        if not c['choices'] or not comparable or all(v in DRAIN for v in c['vals']):
            continue
        for wi, w in enumerate(wires):
            if wi not in used and any(not (fp - w['pool']) for fp in c['choices']):
                used.add(wi)
                assign[j] = wi
                break
    # ピンの無い接続（線番だけ。表A の `*1`-`*1` など）は、線番（`*n` を置き換えた値）が同じラベルの芯線に割り当てる。判定は変えない
    # （PIN は比べない・線番はラベルで決まる）。割り当てるのは、芯線の図形・ラベルの強調のため。
    loose = set()       # 左右のピンの組が完全には合わず、ラベルまたは一部のピンで割り当てた接続（PIN の判定は ○ にしない）
    if comparable:
        for j, c in enumerate(conns):
            key = _squash(c['number'])
            if j in assign or any(c['pins']) or not key or key in DRAIN:
                continue
            for wi, w in enumerate(wires):
                if wi not in used and key in {_squash(x) for x in w['labels'][:2] if not _is_color(x)}:
                    used.add(wi)
                    assign[j] = wi
                    loose.add(j)
                    break
    # ピンの組が完全には合わない接続（`GND`-`D` と 4-D など）は、当たり（ピンの一致）が最も大きい芯線に割り当てる（芯線の図形・ピンの文字を、この接続の判定で塗るため）
    if comparable:
        for j, c in enumerate(conns):
            if j in assign or not c['vals'] or all(v in DRAIN for v in c['vals']):
                continue
            scored = [(max(sum(min(n, w['pool'][v]) for v, n in fp.items()) for fp in c['choices']), wi)
                      for wi, w in enumerate(wires) if wi not in used]
            best = max(scored, default=(0, None))
            if best[0] > 0:
                used.add(best[1])
                assign[j] = best[1]
                loose.add(j)
    for j, c in enumerate(conns):
        has_pins = any(c['pins'])
        pair = bool(c['vals']) and not all(v in DRAIN for v in c['vals'])      # 左右の値の組を芯線の両端のピンと比べる（SG/SH だけの組は比べない）
        # PIN
        if not pair or not comparable:
            pin = NA
        elif out['pin_unread']:
            pin = UNREAD if has_pins else NA
        elif j in assign and j not in loose:
            pin = OK
        else:
            pin = WEAK if _squash(c['number']) in DRAIN or _squash(c['raw']) in DRAIN else NG
        # 線番（製作図 ↔ 405）
        key = _squash(c['number'])
        is_shield = bool(shield) and key in DRAIN
        if is_shield:
            num = OK                                       # SG/SH は、展開接続図にシールドが描かれていれば一致
        elif not key or not comparable:
            num = NA
        elif key in labels405['number'] or key in pin_keys:
            num = OK
        elif not labels405['number']:
            num = NA
        else:
            num = NA if key in DRAIN else NG       # SG/SH（シールド）は 405 に線番のラベルが無いので比べない
        # 色
        if not c['colors'] or not comparable or not labels405['color']:
            color = NA
        else:
            color = OK if all(_squash(x) in labels405['color'] for x in c['colors']) else NG
        w = wires[assign[j]] if j in assign else None
        out['rows'].append({**c, 'wire': w, '判定_PIN': pin, '判定_線番': num, '判定_色': color, 'shield': is_shield})
    for wi, w in enumerate(wires):
        if wi not in used:
            out['extras'].append(w)
    return out


def wire_cells(ctx, row, ch, sel, mine, pick, multi, fab_conns, sibling_sel=()):
    """芯線の 線番・PIN・色 のセルと、芯線照合の行。"""
    num_cell, pin_cell, color_cell = Cell('芯線 線番'), Cell('芯線 PIN'), Cell('芯線 色')
    fab_names = [d['drawing_number'] for d in ch['fabs']]

    # --- 線番設定表 ↔ 製作図: `*n` の集合
    fab_n = set().union(*(d['fab_wire_numbers'] for d in ch['fabs'])) if ch['fab_ok'] else set()
    fmt = lambda s: ','.join(f'*{n}' for n in sorted(s))  # noqa: E731
    if (mine or sibling_sel) and fab_n:
        if not sel and not sibling_sel:
            num_cell.add('線番設定表', NG, B_NO_ROW)
        else:
            wire_n = set()
            for x in (sel or sibling_sel):
                wire_n.update(int(mm.group(1)) for k, v in x['row'].items()
                              if v and (mm := re.fullmatch(r'線番(\d+)', k)))
            same = fab_n == wire_n
            num_cell.add('線番設定表', OK if same else NG,
                         f'{B_MATCH}（製作図 {fmt(fab_n)} / 線番設定表 {fmt(wire_n)}）' if same
                         else f'製作図 {fmt(fab_n)} ≠ 線番設定表 {fmt(wire_n)}')
            num_cell.source(*sorted({x['drawing']['drawing_number'] for x in (sel or sibling_sel)}), *fab_names)
            num_cell.value('線番設定表', f'線番設定表 {fmt(wire_n)}').value('製作図', f'製作図 {fmt(fab_n)}')

    # --- 製作図 ↔ 展開接続図（`*n` は選んだ行の値で置き換える。行ごとに試し、最もよいものを採る）
    candidates = [x['row'] for x in (sel or sibling_sel)] or [None]
    best = None
    for wr in candidates:
        mat = _wire_matrix(fab_conns, wr, pick, multi)
        score = _worst([r['判定_線番'] for r in mat['rows']])
        if best is None or SEVERITY[score] < SEVERITY[best[0]]:
            best = (score, mat, wr)
    mat, wr = best[1], best[2]
    src = pick['drawing']['drawing_number'] if pick is not None else ''

    if pick is not None and fab_conns:
        if multi:
            for c in (num_cell, pin_cell, color_cell):
                c.add('展開接続図', NA, '多芯ケーブルを1本の線で描いた図面のため比べない')
        else:
            rows = mat['rows']
            for cell, key, label in ((pin_cell, '判定_PIN', 'PIN'), (num_cell, '判定_線番', '線番'), (color_cell, '判定_色', '色')):
                syms = [r[key] for r in rows if r[key] != NA]
                if not syms:
                    if label == 'PIN' and any(any(r['pins']) for r in rows):
                        cell.add('展開接続図', UNREAD, f'{B_UNREAD}（ピンが取れない）' if mat['pin_unread'] else '根拠なし')
                    continue
                sym = _worst(syms)
                n_ok = sum(s == OK for s in syms)
                if sym == WEAK:
                    basis = f'{B_EXCLUDING_SG}（{n_ok}/{len(syms)} 本）'
                elif sym == OK:
                    basis = f'{B_MATCH}（{n_ok}/{len(syms)} 本）'
                else:
                    bad = [r for r in rows if r[key] == sym]
                    shown = {'PIN': lambda r: '/'.join(r['vals']),
                             '線番': lambda r: r['number'], '色': lambda r: '、'.join(r['colors'])}[label]
                    basis = f'合わない: {"、".join(shown(r) for r in bad[:6])}' if sym == NG else B_UNREAD
                cell.add('展開接続図', sym, basis)
        for c in (num_cell, pin_cell, color_cell):
            c.source(src, *fab_names)
        pin_cell.value('製作図', '、'.join('/'.join(p for p in r['pins'] if p) for r in mat['rows'] if any(r['pins'])))
        num_cell.value('製作図', ' '.join(r['number'] or r['raw'] for r in mat['rows']))
        color_cell.value('製作図', '、'.join(x for r in mat['rows'] for x in r['colors']))
        if not multi:
            occ = pick['occ']
            pin_cell.value('展開接続図', '、'.join('/'.join(x for x in ((w['ends'].get(s) or {}).get('pin') for s in '-+') if x)
                                                  for w in occ['wires']))
            labels = [x for w in occ['wires'] for x in w['labels'][:2]]
            num_cell.value('展開接続図', '、'.join(dict.fromkeys(x for x in labels if not _is_color(x))))
            color_cell.value('展開接続図', '、'.join(dict.fromkeys(x for x in labels if _is_color(x))))
    for cell in (num_cell, pin_cell, color_cell):
        if not cell.comparisons:
            cell.note = '根拠が無い' if ch['fab_ok'] else '製作図の図面が特定できない'
    return num_cell, pin_cell, color_cell, mat, wr


def _conn_score(vals, occ):
    """製作図の接続の左右の値が、出現のどれか1本の芯線にどれだけ当たるか（ピンが当たれば 2、線番のラベルだけなら 1。芯線ごとの合計の最大）。"""
    best = 0
    for w in occ['wires']:
        pins = Counter(_squash(x) for x in ((w['ends'].get(side) or {}).get('pin') or '' for side in '-+') if x)
        labels = {_squash(x) for x in w['labels'][:2] if not _is_color(x)}
        score = 0
        for v, n in Counter(vals).items():
            hit = min(n, pins[v])
            score += 2 * hit + (n - hit if v in labels else 0)
        best = max(best, score)
    return best


def belongs_to_other_occurrence(ctx, row, pick, conn):
    """製作図の接続が、選んだ出現より、同じケーブル番号の別の行に割り当てた出現に当たるか（当たりが大きいか）。

    1枚の製作図に同じケーブル番号の2つの区間（一覧表の2行）が描かれるとき、別の区間の接続は、この行の PIN・線番の比較から外す。
    当たりは `_conn_score`（ピンの一致＞線番のラベルの一致）。"""
    vals = _conn_vals(conn)
    if not vals or all(v in DRAIN for v in vals):
        return False
    others = [ctx.assignment[id(x)] for x in ctx.cable_rows.get(row['ケーブル番号'], []) if x is not row and id(x) in ctx.assignment]
    if not others:
        others = [occ for _d, _s, occ in occurrences_of(ctx, row)]
    own = _conn_score(vals, pick['occ'])
    return any(occ is not pick['occ'] and _conn_score(vals, occ) > own for occ in others)
