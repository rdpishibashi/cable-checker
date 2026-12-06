"""整合性チェックの Excel 出力とプレビュー（streamlit 非依存）。1つの Excel に、整合性チェック・ケーブル番号の比較・照合明細をまとめる。

シート構成（`FIXED_SHEET_NAMES`）: `図面一覧`（抽出した図面）→ `図面の関係`（展開接続図ごとの関連する一覧表・線番設定表・製作図）→
`ケーブル記載図面`（ケーブルごとに、備考・記載している展開接続図・一覧表・線番設定表・製作図の図番・4つの不備の欄。行の区分で色分け）→
**ここまでが基本のシート（`BASIC_SHEET_NAMES`）**。以降は「照合詳細を含む」（`include_details`）のときだけ:
`照合明細`（セルごとの根拠）→ `図番パターン照合`（根拠）→ `展開接続図`・`ケーブル一覧表`・`線番設定表`・`製作図の接続表`（読み取った明細）→
`Summary`（項目ごとの記号の件数と、図面・ケーブル番号の件数）→ `記号の説明`（記号・項目の判定条件・根拠の語。`legend.py`）。
画面の「分析結果プレビュー」と Excel は同じ `preview_sheets()` から作る（別実装にしない）。
記号の色は他の比較ツールと同じ薄い配色（○＝薄い緑、△＝薄い黄、×＝薄いピンク、？＝薄い青、－＝色なし）。
"""
import io
import re

import pandas as pd

from . import cable_list_table, legend
from .cable_compare import count_rows
from .cable_drawings import (CABLE_ALL, CABLE_NO_405, CABLE_ONLY_405, CABLE_WITH_405, DEFECT_COLUMNS, DRAWING_COLUMNS, cable_drawing_rows)
from .cell_values import SEP, codes as _codes, values as _values
from .checks.items import ITEM_COLUMNS, ITEMS
from .consistency import drawing_relations
from .drawing_index import INDEX_COLUMNS, index_misspellings, index_rows
from .drawing_kinds import KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, SET_393, SET_405
from .excel_output import display_width
from .patterns import pattern_resolutions
from .symbols import EXCEL_COLORS, SYMBOLS, VIEWER_COLORS
from .wire_number_table import split_unit_terminal

EXCEL_FILENAME = 'cable_consistency.xlsx'

SUMMARY_SHEET = 'Summary'
DETAIL_SHEET = '照合明細'
INDEX_SHEET = '図面一覧'
LEGEND_SHEET = '記号の説明'
RELATION_SHEET = '図面の関係'
RELATION_COLUMNS = ['展開接続図', 'ケーブル一覧表', '線番設定表', 'ケーブル製作図']
CABLE_DRAWINGS_SHEET = 'ケーブル記載図面'
LIST_SHEET = 'ケーブル一覧表'
WIRE_SHEET = '線番設定表'
CONN_SHEET = '製作図の接続表'
SCHEMATIC_SHEET = '展開接続図'
PATTERN_SHEET = '図番パターン照合'
# シートの並び順
FIXED_SHEET_NAMES = [INDEX_SHEET, RELATION_SHEET, CABLE_DRAWINGS_SHEET, DETAIL_SHEET, PATTERN_SHEET, SCHEMATIC_SHEET, LIST_SHEET, WIRE_SHEET, CONN_SHEET,
                     SUMMARY_SHEET, LEGEND_SHEET]
# 「照合詳細を含む」がオフのときのシート（照合明細より前）
BASIC_SHEET_NAMES = FIXED_SHEET_NAMES[:FIXED_SHEET_NAMES.index(DETAIL_SHEET)]
REMARK_COLUMN = '備考'
CABLE_DRAWINGS_COLUMNS = ['ケーブル番号', REMARK_COLUMN, *DRAWING_COLUMNS, *DEFECT_COLUMNS]
# 「ケーブル記載図面」の行の区分 → セルの色（背景, 文字）。薄い配色（Tools/CLAUDE.md の Excel Output Pattern）
CABLE_STATUS_COLORS = {
    CABLE_ONLY_405: ('#FEF1F5', '#9C0006'),     # 展開接続図だけ＝ピンク
    CABLE_WITH_405: ('#FFF6D5', '#9C6500'),     # 展開接続図と、ほかの図面のどれか（揃っていない）＝黄
    CABLE_NO_405: ('#FFF6D5', '#9C6500'),       # 展開接続図が無く、ほかの図面のどれか＝黄
    CABLE_ALL: ('#EAF7EC', '#006100'),          # すべて揃っている＝緑
}

# プレビューの「ケーブル記載図面」の色の説明（シートを選んだときだけ、プルダウンの下に出す。色の意味は上の CABLE_STATUS_COLORS と不備の欄の SYMBOL_COLORS）
CABLE_DRAWINGS_COLOR_NOTE = [
    'ケーブル番号の色（記載している図面）：緑＝展開接続図・ケーブル一覧表・線番設定表・ケーブル製作図がすべて揃っている／'
    '黄＝記載されていない図面があり、揃っていない／ピンク＝展開接続図にだけ記載されている',
    '不備の欄の色：赤（ピンク地に赤い文字）＝記載内容に不備・不整合がある／黄＝記載内容に曖昧な点がある（根拠が弱い一致）／'
    '青＝図面から読み取れず、図面での確認が必要',
]

RED_TEXT = (None, '#FF0000')                                                  # 背景なしの赤字（sheet_colors の (背景, 文字)。背景が None なら塗らない）

SUMMARY_COLUMNS = ['項目', *SYMBOLS, '件数']
DETAIL_COLUMNS = ['ケーブル番号', '一覧表の図番', '一覧表の行', '項目', '判定', '一覧表の値', '線番設定表の値', '製作図の値',
                  '展開接続図の値', '判断根拠', '参照した図面']
LIST_COLUMNS = ['図番', '行', *cable_list_table.FIELDS, '削除された値']
# 複数データを改行にする列（サイズ・芯数・ケーブル備考・削除された値は文字そのものなので触らない）
LIST_MULTI_COLUMNS = ['製作図パターン', '接続図パターン', 'ケーブル種類', *[f'端末{i}_{n}' for i in (1, 2) for n in ('ユニット', 'モジュール', '機器符号', '部品種別', '数量')]]
CONN_COLUMNS = ['図番', '端の数',
                *[f'端{k}_{x}' for k in (1, 2) for x in ('表', '位置', '行', '線番', 'PIN No.')],
                'ほかの端', 'ラベル', '削除されたラベル', '注記の線番設定表パターン']
_END_FIELDS = ('種類', '名前', 'ピン', '領域', '機器')
SCHEMATIC_COLUMNS = ['図番', 'ケーブル番号', '出現', '描き方', '備考', '芯線', 'ラベル',
                     *[f'端{s}_{x}' for s in '-+' for x in _END_FIELDS]]

SYMBOL_COLORS = EXCEL_COLORS     # 記号 → Excel のセル色（背景, 文字）。定義は symbols.py


def _cell_text(value):
    """列幅の計算用。欠損（空欄）は空文字（`str(pd.NA)` の `<NA>` を数えない）。"""
    return '' if pd.isna(value) else str(value)


_OPEN, _CLOSE = '（(', '）)'
GROUP_SEP = ' | '                                       # 組の区切り（読み取りの複数値。組の中の `,` は残す）
ITEM_SEPS = (' ／ ', '／', '、', ',')                    # 値の区切り（組の区切りが無いときに使う）


def _split_top(text, seps):
    """括弧（`（）()`）の外にある区切りだけで分ける（括弧の中の `、` は文の一部）。長い区切りを先に試す。空の部分は捨てて前後の空白を除く。"""
    seps = sorted(seps, key=len, reverse=True)
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        ch = text[i]
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth = max(0, depth - 1)
        elif depth == 0:
            sep = next((x for x in seps if text.startswith(x, i)), None)
            if sep:
                parts.append(text[start:i])
                i += len(sep)
                start = i
                continue
        i += 1
    parts.append(text[start:])
    return [x.strip() for x in parts if x.strip()]


# ラベルの後ろに値が並ぶ形（`線番設定表 *1,*2,*3`・`製作図 *1,*2`）は、1つのまとまりなので分けない
_LABELLED = re.compile(r'^(線番設定表|製作図|展開接続図|一覧表) \S')


def split_values(text, groups=(GROUP_SEP,), items=ITEM_SEPS):
    """複数データを並べた文字列を、改行でつないだ文字列にする（Excel のセル内改行）。

    `groups`（既定は ` | `）があれば、その区切りだけで分ける（組の中の `,` はそのまま）。無ければ `items` で分ける。
    括弧の中・文字そのもの（図面のタイトルの `／`）・ラベルの後ろに値が並ぶ形（`線番設定表 *1,*2,*3`）は分けない。
    欠損・空・区切りしか無い値（読み取れなかった項目だけが並ぶ `、、、、`）は空文字。すでに改行を含むなら、その改行は残す。"""
    if text is None or (not isinstance(text, str) and pd.isna(text)):
        return ''
    text = str(text)
    if _LABELLED.match(text):
        return text
    parts = _split_top(text, groups) if groups else []
    if len(parts) <= 1 and items:
        parts = _split_top(text, items)                  # 区切りしか無い値は空になる
    return '\n'.join(parts)


def _apply(frame, columns, **kw):
    """frame の columns の各セルを `split_values` で改行つなぎにする（元の frame は変えない）。"""
    frame = frame.copy()
    for c in columns:
        frame[c] = [split_values(v, **kw) for v in frame[c]]
    return frame


def _int_or_blank(values):
    """数値と空文字が混ざる列は Arrow（Streamlit の表）に変換できないので、欠損を許す整数型にそろえる（Excel では空欄）。"""
    return pd.Series([None if v in ('', None) else int(v) for v in values], dtype='Int64')


# ---------------------------------------------------------------- シートの DataFrame

def _cable_count_rows(rows):
    """ケーブル番号の比較の件数（Summary の行）。"""
    counts = count_rows(rows)
    return [
        ('ケーブル番号: 展開接続図', counts['405only'] + counts['both']),
        ('ケーブル番号: ケーブル図', counts['393only'] + counts['both']),
        ('ケーブル番号: 両方にある', counts['both']),
        ('ケーブル番号: 展開接続図だけ', counts['405only']),
        ('ケーブル番号: ケーブル図だけ', counts['393only']),
    ]


def summary_frame(result):
    rows = []
    for (group, item), col in zip(ITEMS, ITEM_COLUMNS):
        counts = {s: 0 for s in SYMBOLS}
        for r in result['rows']:
            counts[r['cells'][col]] += 1
        rows.append([col, *[counts[s] for s in SYMBOLS], sum(counts.values())])
    drawings = result['drawings']
    kinds = [
        (f'図面: {KIND_LIST}', sum(KIND_LIST in d['kinds'] for d in drawings)),
        (f'図面: {KIND_WIRE}', sum(KIND_WIRE in d['kinds'] for d in drawings)),
        (f'図面: {KIND_FAB}（線番/PIN の表がある）', sum(KIND_FAB in d['kinds'] for d in drawings)),
        (f'図面: {KIND_SCHEMATIC}（照合に使った）', sum(KIND_SCHEMATIC in d['kinds'] for d in drawings)),
        ('図面: 文字の無い図面', sum(d['no_text'] for d in drawings)),
        ('図面: 照合に使っていない図面', len(result['unused'])),
        ('図面: 全体', len(drawings)),
        ('図面: 展開接続図（405）のセット', sum(d['set'] == SET_405 for d in drawings)),
        ('図面: ケーブル図（393）のセット', sum(d['set'] == SET_393 for d in drawings)),
        *_cable_count_rows(result['compare']['rows']),
    ]
    rows += [[name, *[None] * len(SYMBOLS), n] for name, n in kinds]
    # 図面の種類の行は記号の列が空欄（None）。数値と空文字が混ざる object 列にすると Arrow に変換できないので整数型にそろえる
    return pd.DataFrame(rows, columns=SUMMARY_COLUMNS).astype({c: 'Int64' for c in SUMMARY_COLUMNS[1:]})


def legend_frame(result=None):
    """記号の説明（記号の意味と色・項目ごとの判定条件・判断根拠の語）。結果に依らない固定の表。"""
    return pd.DataFrame(legend.legend_rows(), columns=legend.COLUMNS)


def relation_frame(result):
    """図面の関係。アップロードした展開接続図（405。図番順）ごとに、関連する ケーブル一覧表・線番設定表・ケーブル製作図 の図番を改行で並べる
    （関連の求め方は `consistency.drawing_relations()`）。関連が無ければ空欄。"""
    rows = [[name, *('\n'.join(x) for x in rel)] for name, *rel in drawing_relations(result['drawings'])]
    return pd.DataFrame(rows, columns=RELATION_COLUMNS)


def _basis_lines(d):
    """判断根拠。比較ごとに改行（比較の構造から作る。根拠の文の中の `／` は分けない）。比較が無い明細は元の文。"""
    if d['comparisons']:
        return '\n'.join(f'{kind} {symbol} {basis}' for kind, symbol, basis in d['comparisons'])
    return d['判断根拠']


DETAIL_VALUE_COLUMNS = ['一覧表の値', '線番設定表の値', '製作図の値', '展開接続図の値']


def detail_frame(result):
    """照合明細。複数データは改行（値の列は ` | ` があれば組ごと、無ければ `、`・`／`・`,`。参照した図面は `、`。判断根拠は比較ごと）。"""
    frame = pd.DataFrame([[(_basis_lines(d) if c == '判断根拠' else d[c]) for c in DETAIL_COLUMNS] for d in result['details']], columns=DETAIL_COLUMNS)
    frame['一覧表の行'] = _int_or_blank(frame['一覧表の行'])
    frame = _apply(frame, DETAIL_VALUE_COLUMNS)
    return _apply(frame, ['参照した図面'], groups=(), items=('、',))


def list_frame(result):
    rows = [[d['drawing_number'], *[r[k] for k in LIST_COLUMNS[1:]]]
            for d in result['drawings'] for r in d['list_rows']]
    return _apply(pd.DataFrame(rows, columns=LIST_COLUMNS), LIST_MULTI_COLUMNS)


def _list_ends(drawings):
    """ケーブル番号 → 一覧表の端（ユニット名のリスト・機器符号の集合）。接続先をユニット名＋端子台に分けるのに使う。"""
    units, codes = {}, {}
    for d in drawings:
        for r in d['list_rows']:
            for i in (1, 2):
                units.setdefault(r['ケーブル番号'], []).extend(_values(r.get(f'端末{i}_ユニット')))
                codes.setdefault(r['ケーブル番号'], set()).update(_codes(r.get(f'端末{i}_機器符号')))
    return units, codes


def wire_frame(result):
    """線番設定表の読み取り結果。接続先は、一覧表のユニット名・機器符号を手がかりにユニット名と端子台に分けて並べる（判定は照合明細）。"""
    drawings = result['drawings']
    units, codes = _list_ends(drawings)
    n_max = max([int(k[2:]) for d in drawings for r in d['wire_rows'] for k in r if k.startswith('線番')] or [0])
    wire_cols = [f'線番{n}' for n in range(1, n_max + 1)]
    columns = (['図番', '表', '行', 'ケーブル番号'] + wire_cols + ['接続先1', '接続先2']
               + [f'{k}_{x}' for k in ('接続先1', '接続先2') for x in ('ユニット', '端子台')]
               + ['削除された値', '注記の製作図パターン'])
    rows = []
    for d in drawings:
        for r in d['wire_rows']:
            cabs = _values(r.get('ケーブル番号'))
            lu = [u for c in cabs for u in units.get(c, [])]
            lc = set().union(*(codes.get(c, set()) for c in cabs)) if cabs else set()
            row = {'図番': d['drawing_number'], '表': r['表'], '行': r['行'],
                   '削除された値': r['削除された値'], '注記の製作図パターン': SEP.join(d['wire_notes'])}
            row.update({k: v for k, v in r.items() if k == 'ケーブル番号' or k.startswith(('線番', '接続先'))})
            for k in ('接続先1', '接続先2'):
                unit, term = split_unit_terminal(r['_lines'].get(k, []), lu, lc)
                row[f'{k}_ユニット'], row[f'{k}_端子台'] = unit, term
            rows.append([row.get(c, '') for c in columns])
    multi = ['ケーブル番号', *wire_cols, '接続先1', '接続先2', *[f'{k}_{x}' for k in ('接続先1', '接続先2') for x in ('ユニット', '端子台')], '注記の製作図パターン']
    return _apply(pd.DataFrame(rows, columns=columns), multi)


def conn_frame(result):
    rows = []
    for d in result['drawings']:
        for c in d['fab_conns']:
            rows.append([d['drawing_number'] if k == '図番' else
                         SEP.join(d['fab_notes']) if k == '注記の線番設定表パターン' else c.get(k, '')
                         for k in CONN_COLUMNS])
    return _apply(pd.DataFrame(rows, columns=CONN_COLUMNS), ['ラベル', '削除されたラベル', '注記の線番設定表パターン'], items=())


def schematic_frame(result):
    """展開接続図の読み取り結果。ケーブル番号の出現ごと・芯線ごとに、両端（`-` と `+`）の端末と、ユニットの根拠を並べる。"""
    rows = []
    for d in result['drawings']:
        s = d.get('schematic')
        if not s:
            continue
        for n, occ in enumerate(s['occurrences'], 1):
            for k, w in enumerate(occ['wires'], 1):
                row = [d['drawing_number'], occ['cable'], n, occ['how'], occ['remark'].replace('\n', ' '), k, SEP.join(w['labels'])]
                for side in '-+':
                    e = w['ends'].get(side)
                    row += ['', '', '', '', ''] if not e else [
                        e['kind'] or '', e['name'] or '', e['pin'] or '', SEP.join(e['regions'][:5]), SEP.join(e['devices'][:5])]
                rows.append(row)
    return _apply(pd.DataFrame(rows, columns=SCHEMATIC_COLUMNS), ['ラベル', *[f'端{s}_{x}' for s in '-+' for x in ('領域', '機器')]])


def pattern_frame(result):
    columns = ['図面種別', '参照元図面種別', 'パターン', '参照元の図番', '当たった図面', '件数', '備考']
    frame = pd.DataFrame([[r[c] for c in columns] for r in pattern_resolutions(result['drawings'])], columns=columns)
    frame = _apply(frame, ['当たった図面'], groups=(), items=('、',))
    return _apply(frame, ['備考'], groups=(), items=(' ／ ',))          # 備考は参照元の文字を ` ／ ` でつないだもの（文の中の `,`・`／` は分けない）


def index_frame(result):
    """抽出した図面の一覧（判定は `drawing_index.index_rows()`）。列は 図面の種類（先頭）・図番・タイトル・サブタイトル・ケーブル数・備考。"""
    return pd.DataFrame(index_rows(result), columns=INDEX_COLUMNS)


def cable_drawings_frame(result, rows=None):
    """ケーブル記載図面の表。`rows` は `cable_drawing_rows(result)`（省略すると計算する。シートの組み立てでは色分けと共有して1回だけ計算する）。"""
    rows = [[r['cable'], r['remark'], *('\n'.join(r['drawings'][k]) for k in DRAWING_COLUMNS), *(r['defects'].get(k, ('', None))[0] for k in DEFECT_COLUMNS)]
            for r in (cable_drawing_rows(result) if rows is None else rows)]
    return pd.DataFrame(rows, columns=CABLE_DRAWINGS_COLUMNS)


def sheet_plan(result, include_details=True):
    """出力するシートを Excel と同じ順で `[(シート名, DataFrame, 色分けの行 または None), ...]` にする。

    `include_details=False` は基本のシート（`BASIC_SHEET_NAMES`。図面一覧・図面の関係・ケーブル記載図面）だけ。
    `ケーブル記載図面` は第3要素に `cable_drawing_rows()` を持つ（Excel では行の区分と不備の記号でセルを色分けして書く）。
    """
    frames = {SUMMARY_SHEET: summary_frame, LEGEND_SHEET: legend_frame, RELATION_SHEET: relation_frame, DETAIL_SHEET: detail_frame,
              INDEX_SHEET: index_frame, CABLE_DRAWINGS_SHEET: cable_drawings_frame,
              LIST_SHEET: list_frame, WIRE_SHEET: wire_frame, CONN_SHEET: conn_frame, SCHEMATIC_SHEET: schematic_frame,
              PATTERN_SHEET: pattern_frame}
    cable_rows = cable_drawing_rows(result)
    return [(name, cable_drawings_frame(result, cable_rows) if name == CABLE_DRAWINGS_SHEET else frames[name](result),
             cable_rows if name == CABLE_DRAWINGS_SHEET else None)
            for name in (FIXED_SHEET_NAMES if include_details else BASIC_SHEET_NAMES)]


def preview_sheets(result, include_details=True):
    """出力する Excel のシートを、Excel と同じ順で `[(シート名, DataFrame), ...]` にする（`sheet_plan()` から）。"""
    return [(name, frame) for name, frame, _ in sheet_plan(result, include_details)]


# ---------------------------------------------------------------- 色（Excel とプレビューで共通）

def sheet_colors(name, frame, cable_rows=None):
    """シートのセルの色 `{(行の位置〈0 始まり〉, 列名): (背景, 文字)}`。Excel の書き込みとプレビューの色づけが同じものを使う（別実装にしない）。

    照合明細: 行ごとに判定の色（薄い緑・黄・ピンク・青。－ は色なし）／ケーブル記載図面: ケーブル番号のセルだけ行の区分の色（図番の列は色なし）、
    不備の欄は載せた記号のうち最も重いものの色（備考は色なし）／図面一覧: タイトル・サブタイトルの誤記は赤字（背景なし）／記号の説明: 記号のセルと viewer の文字色のセル。ほかのシートは色なし。"""
    colors = {}
    if name == DETAIL_SHEET:
        for i, symbol in enumerate(frame['判定']):
            if symbol in SYMBOL_COLORS:
                colors.update({(i, c): SYMBOL_COLORS[symbol] for c in frame.columns})
    elif name == CABLE_DRAWINGS_SHEET and cable_rows is not None:
        for i, r in enumerate(cable_rows):
            colors[(i, 'ケーブル番号')] = CABLE_STATUS_COLORS[r['status']]          # 図番の列は色なし（記載している図面の状態はケーブル番号のセルだけで示す）
            for k in DEFECT_COLUMNS:
                symbol = r['defects'].get(k, ('', None))[1]
                if symbol:
                    colors[(i, k)] = SYMBOL_COLORS[symbol]
    elif name == INDEX_SHEET:
        for i, (kinds, title, subtitle) in enumerate(zip(frame['図面の種類'], frame['タイトル'], frame['サブタイトル'])):
            for column in index_misspellings(kinds.split('\n'), title, subtitle):
                colors[(i, column)] = RED_TEXT                                      # タイトル・サブタイトルの誤記は赤字
    elif name == LEGEND_SHEET:
        for i, (kind, symbol) in enumerate(zip(frame['区分'], frame['記号・語'])):
            if kind == '記号':
                if symbol in SYMBOL_COLORS:
                    colors[(i, '記号・語')] = SYMBOL_COLORS[symbol]
                if symbol in VIEWER_COLORS and symbol in SYMBOLS:
                    colors[(i, 'viewer の文字色')] = (VIEWER_COLORS[symbol], '#000000')
    return colors


# ---------------------------------------------------------------- Excel

MAX_COLUMN_WIDTH = 60


def text_lines_width(value):
    """セルの表示幅（全角=2）。改行を含むときは最も長い行の幅（図番のリストは図番1つ分の幅になる）。"""
    return max((display_width(line) for line in _cell_text(value).split('\n')), default=0)


def column_width(header, values):
    """Excel の列幅: 見出しと各セルの最長の行の幅の大きいほう＋2（最大 60）。"""
    return min(max([display_width(str(header))] + [text_lines_width(v) for v in values]) + 2, MAX_COLUMN_WIDTH)


def build_workbook(result, include_details=True):
    """`run_check()` の結果から Excel のバイト列を作る（シートは `sheet_plan()`＝`preview_sheets()` と同じ）。

    データのセルはすべて上詰め。改行を含むセル（複数データ）と不備の欄は折り返す。色は `sheet_colors()`。"""
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='xlsxwriter') as writer:
        book = writer.book
        header_fmt = book.add_format({'bold': True, 'bg_color': '#D3D3D3', 'border': 1, 'align': 'center', 'valign': 'vcenter'})
        cache = {}

        def fmt(color=None, wrap=False, center=False):
            key = (color, wrap, center)
            if key not in cache:
                props = {'valign': 'top'}
                if color:
                    props.update(font_color=color[1], **({'bg_color': color[0]} if color[0] else {}))
                if wrap:
                    props['text_wrap'] = True
                if center:
                    props['align'] = 'center'
                cache[key] = book.add_format(props)
            return cache[key]

        for name, frame, cable_rows in sheet_plan(result, include_details):
            colors = sheet_colors(name, frame, cable_rows)
            columns = list(frame.columns)
            ws = book.add_worksheet(name)
            writer.sheets[name] = ws
            for col, column in enumerate(columns):
                ws.write(0, col, column, header_fmt)
                ws.set_column(col, col, column_width(column, frame[column]))
            wrap_always = set(DEFECT_COLUMNS) if name == CABLE_DRAWINGS_SHEET else set()
            centered = name == LEGEND_SHEET
            for i, values in enumerate(frame.astype(object).values.tolist()):
                for col, (column, value) in enumerate(zip(columns, values)):
                    value = None if (not isinstance(value, str) and pd.isna(value)) else value
                    color = colors.get((i, column))
                    wrap = column in wrap_always or (isinstance(value, str) and '\n' in value)
                    ws.write(i + 1, col, value, fmt(color, wrap, centered and column in ('記号・語', 'viewer の文字色') and values[0] == '記号'))
            ws.freeze_panes(1, 1)
            if len(frame):
                ws.autofilter(0, 0, len(frame), len(columns) - 1)
    return output.getvalue()
