"""照合の文脈（`CheckContext`: 図面の索引・ケーブル番号ごとの一覧表の行・出現の割り当て）と、一覧表の行 → 製作図 → 線番設定表のチェーン。"""

from .. import wire_number_table
from ..cell_values import codes as _codes, nfkc_squash as _nfkc_squash, side as _side, values as _values
from ..drawing_kinds import KIND_WIRE, SET_393, SET_405
from ..patterns import cable_wire_rows, fab_pattern_regex, index_by_set, resolve, resolve_all, wire_pattern_regex
from ..symbols import NG, OK
from .keys import all_unit_keys, term_match, unit_kind
from .occurrences import assign_occurrences


class CheckContext:
    """照合の文脈: 図面の索引・ケーブル番号ごとの一覧表の行・同じケーブル番号が複数行あるときの出現の割り当て。

    `assign=False` は割り当てを計算しない（図面の関係など、行の評価をしない使い方。割り当ては `chain`・`schematic_names` では読まないので結果は変わらない）。"""

    def __init__(self, drawings, assign=True):
        self.drawings = drawings
        self.by_name_393 = index_by_set(drawings, SET_393)
        self.by_name_405 = index_by_set(drawings, SET_405)
        self.schematics_read = any(d.get('schematic') is not None for d in drawings)
        self.unit_keys = all_unit_keys(drawings)
        self.cable_rows = {}            # ケーブル番号 → 一覧表の行（同じケーブル番号が複数行あるとき、別のケーブルとして行ごとに照合する）
        for d in drawings:
            for lr in d['list_rows']:
                if lr['ケーブル番号']:
                    self.cable_rows.setdefault(lr['ケーブル番号'], []).append(lr)
        self.assignment = {}            # id(一覧表の行) → 割り当てた展開接続図の出現（同じケーブル番号が複数行あるときだけ。`assign_occurrences`）
        if assign:
            assign_occurrences(self)


def chain(row, by_name):
    """一覧表の行 → 製作図 → 線番設定表 の解決。製作図の注記に線番設定表が無いときは、W No. 列で線番設定表を特定する（`wire_by_wno`）。"""
    cable = row['ケーブル番号']
    fab_patterns = _values(row.get('製作図パターン'))
    ch = {'fab_patterns': fab_patterns, 'fabs': [], 'fab_problem': None, 'notes': [], 'wires': [], 'wire_problem': None, 'wire_by_wno': False}
    ch['fab_symbols'] = {}
    if fab_patterns:
        ch['fabs'], ch['fab_problem'] = resolve_all(fab_patterns, fab_pattern_regex, by_name)
        # パターンごとの結果（viewer の一覧表の製作図パターンを値ごとに色分けする）。ちょうど1件で文字のある図面に当たれば ○、それ以外は ×
        for p in fab_patterns:
            hits = resolve(fab_pattern_regex(p), by_name)
            ch['fab_symbols'][_nfkc_squash(p)] = OK if len(hits) == 1 and not hits[0]['no_text'] else NG
    # 一部のパターンが外れても、ちょうど1件に当たった図面は照合に使う（M65219: `EE****-525-10 | EE6882-525-01`）。製作図のセルは、外れたパターンがあれば × のまま
    ch['fab_ok'] = bool(ch['fabs'])
    if ch['fab_ok']:
        ch['notes'] = [p for d in ch['fabs'] for p in d['fab_notes']]
    if ch['notes']:
        ch['wires'], ch['wire_problem'] = resolve_all(ch['notes'], wire_pattern_regex, by_name)
    ch['wire_ok'] = bool(ch['notes']) and ch['wire_problem'] is None
    ch['mine'] = cable_wire_rows(cable, ch['wires']) if ch['wire_ok'] else []
    if ch['fab_ok'] and not ch['notes']:
        # 製作図の注記に線番設定表が無いときは、W No. 列にこのケーブルの行がある線番設定表（393 のセット。図番順）を使う
        cands = [d for _name, d in sorted(by_name.items())
                 if KIND_WIRE in d['kinds'] and not d['no_text'] and cable_wire_rows(cable, [d])]
        if cands:
            ch.update(wires=cands, wire_ok=True, wire_by_wno=True, mine=cable_wire_rows(cable, cands))
    return ch


def select_wire_rows(row, mine):
    """線番設定表のこのケーブルの行のうち、この一覧表の行の端末に合うもの（行の選び方。決定7）。

    1. 接続先1・2 の端子台が、端末1・2 の機器符号に（どちらかの向きで）一致する行（端子台が片方だけの行は、その片方が一致すればよい）
    2. 1 が無ければ、接続先1・2 のユニット名が端末1・2 のユニット名に（どちらかの向きで）一致・近似する行
    Returns: ([{'drawing', 'row', 'orient', 'sides': [(ユニット名, 端子台), ...]}], 'terminal'|'unit'|'')
    """
    units = {i: _values(row.get(f'端末{i}_ユニット')) for i in (1, 2)}
    codes = {i: _codes(row.get(f'端末{i}_機器符号')) for i in (1, 2)}
    all_units = units[1] + units[2]
    all_codes = set(codes[1]) | set(codes[2])
    parsed = []
    for d, wr in mine:
        sides = [wire_number_table.split_unit_terminal(wr['_lines'].get(k, []), all_units, all_codes)
                 for k in ('接続先1', '接続先2')]
        parsed.append((d, wr, sides))

    def rule_terminal(sides, orient):
        terms = {i: sides[_side(orient, i)][1] for i in (1, 2)}
        given = [i for i in (1, 2) if terms[i]]
        return bool(given) and all(term_match(terms[i], codes[i]) for i in given)

    def rule_unit(sides, orient):
        given = [i for i in (1, 2) if units[i]]
        return bool(given) and all(unit_kind(sides[_side(orient, i)][0], units[i]) for i in given)

    for how, rule in (('terminal', rule_terminal), ('unit', rule_unit)):
        picked = []
        for d, wr, sides in parsed:
            for orient in ('fwd', 'rev'):
                if rule(sides, orient):
                    picked.append({'drawing': d, 'row': wr, 'orient': orient, 'sides': sides})
                    break
        if picked:
            return picked, how
    return [], ''


def wire_where(sel):
    return f'{sel["drawing"]["drawing_number"]} 表{sel["row"]["表"]} 行{sel["row"]["行"]}'
