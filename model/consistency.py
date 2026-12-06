"""整合性チェック: 393（ケーブル一覧表・線番設定表・ケーブル製作図）と展開接続図（405）の照合（streamlit 非依存）。

構成（このモジュールは入口。照合の部品は役割ごとに分けてある）:
  - `drawing_analysis`: ファイル → 図面の dict（`analyze_drawing`・`analyze_uploads`。393 の3種類の読み取りと、一覧表の「接続図パターン」が指す 405 の展開接続図の読み取り）
  - `patterns`: 図番パターンの解決（セットの中で行う: 製作図・線番設定表のパターンは 393 のセット、接続図パターンと図中の参照は 405 のセット）
  - `checks/`: 項目グループごとの照合 — `correspondence`（図面の対応）・`terminal`（端末のユニット・モジュール・機器符号）・`cable`（種類・サイズ・芯数）・`wire`（線番・PIN・色）。
    共通の部品は `cell`（セル）・`keys`（比較用の鍵）・`occurrences`（展開接続図の出現の選択）・`context`（文脈とチェーン）・`items`（項目と根拠の語）
  - このモジュール: `check_consistency(drawings)`（一覧表の行ごとに全項目を評価して結果を作る）・`run_check`（解析 → 照合 → ケーブル番号の比較をまとめる）・`drawing_relations`
`check_consistency()` は dict だけを受け取るので、合成データでそのままテストできる。

照合の定義（記号・項目・根拠）は docs/CONSISTENCY_CHECK.md が正。チェーンは
一覧表の行 →（製作図パターン）→ 製作図 →（注記の線番設定表パターン）→ 線番設定表、
一覧表の行 →（接続図パターン）→ 展開接続図。

判定の記号（重い順）: × 不整合 ＞ ？ 読めない（図面で確認が必要）＞ △ 一致（根拠が弱い）＞ ○ 一致 ＞ － 対象外・根拠なし。
1つの項目に複数の比較（線番設定表・製作図・展開接続図）があるときは、最も重いものをその項目の判定にする。

図面の dict（`analyze_drawing()` の戻り値＋2段目）:
  drawing_number, set（'405'＝展開接続図のセット／'393'＝ケーブル図のセット。必ずある）, no_text（文字が1つも無い）, kinds（'ケーブル一覧表'・'線番設定表'・'ケーブル製作図'・'展開接続図'）,
  list_rows（一覧表の行。`cable_list_table.parse()` の rows）,
  wire_rows（線番設定表の行。`'_lines'` に接続先ごとの行）, wire_notes（注記の製作図パターン）,
  fab_wire_numbers（製作図の線番の表にある `*n` の n）, fab_notes（注記の線番設定表パターン）,
  fab_texts（図面の全文字。削除済みを除く）, fab_text（その文字を空白なし・大文字でつなげたもの）,
  fab_conns（製作図の接続の明細）, fab_tables（製作図の表の数＝線で結ばれた左右の表の組の数。図面一覧のケーブル数。`fab_drawing.count_table_groups`）, schematic（展開接続図として読んだ結果。`schematic_reader.analyze_schematic()`）
"""

from . import highlights
from .cable_compare import compare_extracts
from .cell_values import item_column, values as _values
from .checks.cable import count_cells, size_cell
from .checks.cell import Cell, fab_text_cell
from .checks.context import chain, CheckContext, select_wire_rows
from .checks.correspondence import correspondence_cells
from .checks.items import ITEM_COLUMNS, item_label
from .checks.occurrences import is_single_multicore, pick_occurrence, schematic_names
from .checks.terminal import near_text_hints, terminal_cells
from .checks.wire import belongs_to_other_occurrence, wire_cells
from .drawing_analysis import analyze_uploads
from .drawing_kinds import KIND_REF, SET_393, SET_405
from .patterns import pattern_resolutions
from .symbols import NA, NG, UNREAD, worst as _worst

def run_check(items_405, items_393, progress=None):
    """解析（`analyze_uploads`）→ 照合（`check_consistency`）→ ケーブル番号の比較（`compare_extracts`）をまとめて行う。

    Returns:
        (check_consistency() の戻り値に 'extracts'（抽出結果）と 'compare'（`compare_extracts()` の戻り値）を足したもの, エラーのリスト)
    """
    drawings, extracts, errors = analyze_uploads(items_405, items_393, progress)
    result = check_consistency(drawings)
    result['extracts'] = extracts
    result['compare'] = compare_extracts(extracts[SET_405], extracts[SET_393])
    return result, errors


def _wire_selection(row, ch, siblings):
    """この行が線番設定表と比べる行を決める。Returns: (sel: 選んだ行, mine: この行が線番設定表と比べるケーブルの行, sibling_sel: 同じケーブル番号の別の行が選んだ行)"""
    sel, _how = select_wire_rows(row, ch['mine'])
    mine, sibling_sel = ch['mine'], []
    if not sel:
        for x in siblings:
            sibling_sel = select_wire_rows(x, ch['mine'])[0]
            if sibling_sel:
                # 線番設定表の行は同じケーブル番号の別の行のもの。端末・芯数はこの行では線番設定表と比べない（根拠なし）。
                # 製作図の `*n` は図面（ケーブル番号）単位で共通なので、`*n` の置き換えと `*n` の集合の比較には別の行の行を使う
                mine = []
                break
    return sel, mine, sibling_sel


def _wire_check_rows(cable, list_name, row, ch, pick, mat):
    """芯線照合の行（製作図の接続ごと＋展開接続図にだけある芯線）。製作図が特定できなければ空。"""
    wire_rows = []
    if not ch['fab_ok']:
        return wire_rows
    wire_name = '、'.join(d['drawing_number'] for d in ch['wires']) if ch['wire_ok'] else ''
    sch_name = pick['drawing']['drawing_number'] if pick is not None else ''
    fab_name = '、'.join(d['drawing_number'] for d in ch['fabs'])
    for r in mat['rows']:
        w = r['wire']
        wire_rows.append({
            'ケーブル番号': cable, '一覧表の図番': list_name, '一覧表の行': row['行'], '線番接続ID': r['id'],
            '線番設定表の線番': r['number'] if r['id'] else '', '製作図の端1 PIN': r['pins'][0], '製作図の端2 PIN': r['pins'][1],
            '製作図の線番': r['raw'], '製作図の色': '、'.join(r['colors']),
            '展開接続図の端- PIN': w['pins']['-'] if w else '', '展開接続図の端+ PIN': w['pins']['+'] if w else '',
            '展開接続図のラベル': '、'.join(w['labels']) if w else '',
            '判定（PIN）': r['判定_PIN'], '判定（線番）': r['判定_線番'], '判定（色）': r['判定_色'],
            '製作図': fab_name, '線番設定表': wire_name, '展開接続図': sch_name})
    for w in mat['extras']:
        wire_rows.append({
            'ケーブル番号': cable, '一覧表の図番': list_name, '一覧表の行': row['行'], '線番接続ID': '',
            '線番設定表の線番': '', '製作図の端1 PIN': '', '製作図の端2 PIN': '', '製作図の線番': '', '製作図の色': '',
            '展開接続図の端- PIN': w['pins']['-'], '展開接続図の端+ PIN': w['pins']['+'],
            '展開接続図のラベル': '、'.join(w['labels']),
            '判定（PIN）': NA, '判定（線番）': NA, '判定（色）': NA,
            '製作図': fab_name, '線番設定表': wire_name, '展開接続図': sch_name})
    return wire_rows


def _row_focus(list_name, row, ch, sel, pick):
    """viewer が「関連図面」を決めるための、この行のチェーン（一覧表・製作図・線番設定表・選んだ行・展開接続図）。"""
    return {'list': list_name, 'row': row['行'], 'fabs': [d['drawing_number'] for d in ch['fabs']] if ch['fab_ok'] else [],
            'wires': [d['drawing_number'] for d in ch['wires']] if ch['wire_ok'] else [],
            'mine': [(d['drawing_number'], r['表'], r['行']) for d, r in ch['mine']],
            'sel': [(x['drawing']['drawing_number'], x['row']['表'], x['row']['行']) for x in sel],
            'schematic': pick['drawing']['drawing_number'] if pick is not None else ''}


def _evaluate_row(ctx, list_name, row):
    """一覧表の1行について、全項目のセル・芯線照合の行・viewer の強調（marks・shapes）・関連図面（focus）を作る。

    Returns: (cells: {項目の列名: [セル]}, wire_rows: 芯線照合の行, marks, focus, shapes)"""
    cable = row['ケーブル番号']
    ch = chain(row, ctx.by_name_393)
    pick = pick_occurrence(ctx, row)
    fab_conns = [(d, c) for d in ch['fabs'] for c in d['fab_conns'] if c.get('端の数') == 2] if ch['fab_ok'] else []
    siblings = [x for x in ctx.cable_rows.get(cable, []) if x is not row]
    if pick is not None and siblings:
        fab_conns = [fc for fc in fab_conns if not belongs_to_other_occurrence(ctx, row, pick, fc[1])]
    multi = pick is not None and is_single_multicore(row, pick['occ'], len(fab_conns))
    sel, mine, sibling_sel = _wire_selection(row, ch, siblings)
    cells = {}
    for key, lst in correspondence_cells(ctx, row, ch, list_name, pick).items():
        cells[item_column('図面の対応', key)] = lst
    for i in (1, 2):
        unit_cell, mod_cell, code_cell = terminal_cells(ctx, row, i, sel, mine, pick, ch['fabs'], ch['fab_ok'])
        near_text_hints(row, i, pick, unit_cell, mod_cell, code_cell)
        part = fab_text_cell(f'端末{i} 部品種別', _values(row.get(f'端末{i}_部品種別')), ch['fabs'], ch['fab_ok'])
        for name, c in (('ユニット', unit_cell), ('モジュール', mod_cell), ('機器符号', code_cell), ('部品種別', part)):
            cells[item_column(f'端末{i}', name)] = [c]
    kind_cell, core_cell = count_cells(row, ch, sel, mine, fab_conns, pick, multi)
    cells[item_column('ケーブル', '種類')] = [kind_cell]
    cells[item_column('ケーブル', 'サイズ')] = [size_cell(row, ch, pick)]
    cells[item_column('ケーブル', '芯数')] = [core_cell]
    num_cell, pin_cell, color_cell, mat, wr = wire_cells(ctx, row, ch, sel, mine, pick, multi, fab_conns, sibling_sel)
    cells[item_column('芯線', '線番')] = [num_cell]
    cells[item_column('芯線', 'PIN')] = [pin_cell]
    cells[item_column('芯線', '色')] = [color_cell]

    wire_rows = _wire_check_rows(cable, list_name, row, ch, pick, mat)
    focus = _row_focus(list_name, row, ch, sel, pick)
    marks = highlights.row_marks(list_name, row, cells, ch, sel, pick, mat, fab_conns)
    shapes = highlights.row_shapes(cells, pick, mat, fab_conns, row)
    return cells, wire_rows, marks, focus, shapes


def _orphan_cells(cable, wire_drawings, schematic_drawings):
    """一覧表に無いケーブル（線番設定表・展開接続図にだけある）のセル。一覧表だけ ×、ほかは －。"""
    cells = {col: [Cell(item_label(col), note='一覧表に無いケーブル')] for col in ITEM_COLUMNS}
    parts = []
    if wire_drawings:
        parts.append(f'線番設定表（{"、".join(wire_drawings)}）')
    if schematic_drawings:
        parts.append(f'展開接続図（{"、".join(schematic_drawings)}）')
    c = Cell('一覧表').add('一覧表', NG, f'どの一覧表の行にも無い: {"、".join(parts)}')
    c.source(*wire_drawings, *schematic_drawings)
    c.value('線番設定表', '、'.join(wire_drawings)).value('展開接続図', '、'.join(schematic_drawings))
    cells[item_column('図面の対応', '一覧表')] = [c]
    return cells


# ---------------------------------------------------------------- 照合の本体

def _work_list(drawings):
    """照合する単位の一覧: 一覧表の行ごと＋一覧表に無いケーブル（線番設定表・展開接続図にだけある）。
    Returns: [(ケーブル番号, 一覧表の図番, 行番号, 一覧表の行 または None, 一覧表に無いケーブルの情報)]（ケーブル番号→一覧表の図番→行番号の順）。"""
    work = []
    list_cables = set()
    for d in drawings:
        for r in d['list_rows']:
            if r['ケーブル番号']:
                list_cables.add(r['ケーブル番号'])
                work.append((r['ケーブル番号'], d['drawing_number'], r['行'] or 0, r, None))
    orphan = {}
    for d in drawings:
        for r in d['wire_rows']:
            for cable in _values(r.get('ケーブル番号')):
                if cable not in list_cables:
                    orphan.setdefault(cable, {'wire': set(), 'schematic': set()})['wire'].add(d['drawing_number'])
        s = d.get('schematic')
        if s:
            for occ in s['occurrences']:
                if occ['cable'] not in list_cables:
                    orphan.setdefault(occ['cable'], {'wire': set(), 'schematic': set()})['schematic'].add(d['drawing_number'])
    for cable, info in orphan.items():
        work.append((cable, '', 0, None, info))
    work.sort(key=lambda w: (w[0], w[1], w[2]))
    return work


def _result_row(cable, list_name, row_no, cells, marks, focus, shapes, details):
    """評価したセルから結果の1行を作る（セルごとの記号・照合明細への番号・不整合数・要確認数）。照合明細の行は `details` に足す。"""
    out = {'ケーブル番号': cable, '一覧表の図番': list_name, '一覧表の行': row_no or '', 'cells': {}, 'links': {},
           'marks': marks, 'focus': focus, 'shapes': shapes}
    n_ng = n_unread = 0
    for col in ITEM_COLUMNS:
        group = cells[col]
        sym = _worst([c.symbol for c in group])
        out['cells'][col] = sym
        out['links'][col] = len(details)
        n_ng += sym == NG
        n_unread += sym == UNREAD
        for c in group:
            details.append({
                'ケーブル番号': cable, '一覧表の図番': list_name, '一覧表の行': row_no or '', '項目': c.label, '判定': c.symbol,
                '一覧表の値': c.values.get('一覧表', ''), '線番設定表の値': c.values.get('線番設定表', ''),
                '製作図の値': c.values.get('製作図', ''), '展開接続図の値': c.values.get('展開接続図', ''),
                '判断根拠': c.basis, '参照した図面': '、'.join(c.sources), 'comparisons': list(c.comparisons)})
    out['不整合数'], out['要確認数'] = int(n_ng), int(n_unread)
    return out


def _unused_drawings(drawings):
    """照合に使っていない図面の図番: 種類が無く（393 は表が見つからない・405 は展開接続図として読んでいない）、どのパターンにも当たらない。
    図中の参照（`KIND_REF`）で指されただけの図面は、照合には使っていないので「使っていない図面」のまま。"""
    hit = {name for r in pattern_resolutions(drawings) if r['参照元図面種別'] != KIND_REF for name in r['当たった図面'].split('、') if name}
    return [d['drawing_number'] for d in sorted(drawings, key=lambda d: d['drawing_number'])
            if not d['kinds'] and d['drawing_number'] not in hit]


def check_consistency(drawings):
    """全図面の dict から、一覧表の行ごとの照合結果を作る。

    Returns:
        {'rows': [{'ケーブル番号', '一覧表の図番', '一覧表の行', '不整合数', '要確認数', 'cells': {列名: 記号}, 'links': {列名: 照合明細の通し番号}}],
         'details': [照合明細の行],            # 整合性チェックの全セルに1行ずつ（線番設定表だけ3行）。`comparisons`（[(図面の種別, 記号, 根拠)]）も持つ（出力の不備の欄が使う）
         'wires': [芯線照合の行],
         'drawings': drawings, 'unused': [照合に使っていない図面の図番]}
        行の並びはケーブル番号→一覧表の図番→一覧表の行。一覧表に無いケーブル（線番設定表・展開接続図にだけある）は
        ケーブル番号の並びの中に、一覧表の図番・行を空にして入る。
    """
    ctx = CheckContext(drawings)
    rows, details, wires = [], [], []
    for cable, list_name, row_no, row, info in _work_list(drawings):
        if row is not None:
            cells, wire_rows, marks, focus, shapes = _evaluate_row(ctx, list_name, row)
        else:
            cells, wire_rows, marks, focus, shapes = _orphan_cells(cable, sorted(info['wire']), sorted(info['schematic'])), [], [], None, []
        wires += wire_rows
        rows.append(_result_row(cable, list_name, row_no, cells, marks, focus, shapes, details))
    return {'rows': rows, 'details': details, 'wires': wires, 'drawings': drawings, 'unused': _unused_drawings(drawings)}


# ---------------------------------------------------------------- 図面の関係

def drawing_relations(drawings):
    """展開接続図（405。図番順）ごとの、関連する一覧表・線番設定表・製作図の図番。

    Returns: [(展開接続図の図番, [一覧表の図番], [線番設定表の図番], [製作図の図番])]（各リストは昇順。関連が無ければ空）。
    関連は照合と同じチェーン: 一覧表の行の接続図パターンが当たった展開接続図 → その行の製作図パターンが当たった製作図 →
    製作図の注記の線番設定表パターンが当たった線番設定表。"""
    ctx = CheckContext(drawings, assign=False)         # 行の評価はしないので、出現の割り当て（全探索）は要らない
    related = {}
    for d in drawings:
        for row in d['list_rows']:
            names = schematic_names(ctx, _values(row.get('接続図パターン')))
            if not names:
                continue
            ch = chain(row, ctx.by_name_393)
            for name in names:
                rel = related.setdefault(name, [set(), set(), set()])
                rel[0].add(d['drawing_number'])
                rel[1].update(w['drawing_number'] for w in ch['wires'] if ch['wire_ok'])
                rel[2].update(f['drawing_number'] for f in ch['fabs'] if ch['fab_ok'])
    return [(name, *(sorted(x) for x in related.get(name, [set(), set(), set()])))
            for name in sorted(d['drawing_number'] for d in drawings if d['set'] == SET_405)]

