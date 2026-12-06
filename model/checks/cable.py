"""項目グループ「ケーブル」（種類・サイズ・芯数）のセル。"""

import re

from ..cell_values import awg_sizes, SEP, size_key, squash as _squash, values as _values
from ..symbols import NA, NG, OK, SEVERITY, WEAK
from .cell import Cell, fab_text_cell, lightest
from .context import wire_where
from .items import B_EMPTY, B_EXCLUDING_SG, B_MATCH, B_NO_ROW, DRAIN
from .keys import core_count
from .wire import conn_info


def size_cell(row, ch, pick):
    """ケーブルの サイズ（一覧表のサイズ ⇔ 図面の AWG の数字）のセル。

    製作図: 記載の文字（注記ブロックを除く）にある AWG の数字のうち、一覧表のサイズの値のすべてが含まれれば ○。AWG はあるが合わなければ ×
    （アース線 GNYE の AWG も数える）。AWG の記載が無ければ比べない。展開接続図: 選んだ出現の備考にある AWG の数字だけを同じ規則で比べる。"""
    values = _values(row.get('サイズ'))
    cell = Cell('ケーブル サイズ').value('一覧表', SEP.join(values))
    if not values:
        cell.note = B_EMPTY
        return cell
    keys = [size_key(v) for v in values]

    def compare(kind, found):
        ok = all(k in found for k in keys)
        shown = '、'.join(f'AWG{n}' for n in sorted(found, key=lambda n: (len(n), n)))
        cell.add(kind, OK if ok else NG, B_MATCH if ok else f'図面は {shown}')
        cell.value(kind, shown)

    if not ch['fab_ok']:
        cell.note = '製作図の図面が特定できない'
    else:
        found = set()
        for d in ch['fabs']:
            for t, _ in d.get('fab_text_refs', []):
                found |= awg_sizes(t)
        if found:
            compare('製作図', found)
            cell.source(*(d['drawing_number'] for d in ch['fabs']))
        else:
            cell.note = '製作図に AWG の記載が無い'
    found_405 = awg_sizes(pick['occ']['remark']) if pick is not None else set()
    if found_405:
        compare('展開接続図', found_405)
        cell.source(pick['drawing']['drawing_number'])
    return cell


def count_cells(row, ch, sel, mine, fab_conns, pick, multi):
    """ケーブルの 種類（405 の備考との比較）・芯数 のセル。"""
    kind_cell = fab_text_cell('ケーブル 種類', _values(row.get('ケーブル種類')), ch['fabs'], ch['fab_ok'])
    kinds = _values(row.get('ケーブル種類'))
    if pick is not None and pick['occ']['remark'] and kinds:
        rem = _squash(pick['occ']['remark'])
        ok = any(rem in _squash(v) or _squash(v) in rem for v in kinds)
        kind_cell.add('展開接続図', OK if ok else NG, B_MATCH if ok else f'合わない（{pick["occ"]["remark"]}）')
        kind_cell.value('展開接続図', pick['occ']['remark']).source(pick['drawing']['drawing_number'])

    core = core_count(row)
    cell = Cell('ケーブル 芯数').value('一覧表', row.get('芯数') or '')
    if core is None:
        cell.note = B_EMPTY
        return kind_cell, cell

    def judge(n, n_excl):
        if n == core:
            return OK, f'{n}本'
        if n_excl == core:
            return WEAK, f'{B_EXCLUDING_SG}（{n}本、SG/SH を除くと {n_excl}本）'
        return NG, f'{n}本'

    if mine:
        if not sel:
            cell.add('線番設定表', NG, B_NO_ROW)
        else:
            marks = []
            for x in sel:
                vals = [v for k, v in x['row'].items() if re.fullmatch(r'線番\d+', k) and v]
                n_excl = sum(_squash(v) not in DRAIN for v in vals)
                marks.append(judge(len(vals), n_excl) + (wire_where(x),))
            best = lightest(marks, key=lambda mk: SEVERITY[mk[0]])
            cell.add('線番設定表', best[0], f'{best[1]}（{best[2]}）')
            cell.value('線番設定表', best[1]).source(*sorted({x['drawing']['drawing_number'] for x in sel}))
    if fab_conns:
        n = len(fab_conns)
        # `*n` は線番設定表の行の値に置き換えてから SG/SH を判定する（行ごとに試し、最もよいものを採る）
        options = [judge(n, sum(_squash(conn_info(d, c, wr)['number']) not in DRAIN for d, c in fab_conns))
                   for wr in ([x['row'] for x in sel] or [None])]
        sym, basis = lightest(options, key=lambda o: SEVERITY[o[0]])
        cell.add('製作図', sym, basis).value('製作図', f'{n}本').source(*(d['drawing_number'] for d in ch['fabs']))
    if pick is not None and not multi:
        wires = pick['occ']['wires']
        n = len(wires)

        def drained(w):
            """ドレイン線: ラベルかピンが SG/SH、または片方の端に端末が無い。"""
            labels = {_squash(x) for x in w['labels'][:2]}
            pins = {_squash((w['ends'].get(s) or {}).get('pin') or '') for s in '-+'}
            both = all(w['ends'].get(s) and w['ends'][s]['kind'] for s in '-+')
            return bool((labels | pins) & DRAIN) or not both

        sym, basis = judge(n, sum(not drained(w) for w in wires))
        cell.add('展開接続図', sym, basis).value('展開接続図', f'{n}本').source(pick['drawing']['drawing_number'])
    elif pick is not None and multi:
        cell.add('展開接続図', NA, '多芯ケーブルを1本の線で描いた図面のため比べない')
    if not cell.comparisons:
        cell.note = '根拠が無い'
    return kind_cell, cell
