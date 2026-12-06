"""整合性チェックの Excel 出力とプレビュー（streamlit 非依存）。1つの Excel に、整合性チェック・ケーブル番号の比較・照合明細をまとめる。

シート構成（`FIXED_SHEET_NAMES`）: `図面一覧`（抽出した図面）→ `図面の関係`（展開接続図ごとの関連する一覧表・線番設定表・製作図）→
`ケーブル記載図面`（ケーブルごとに、備考・記載している展開接続図・一覧表・線番設定表・製作図の図番・4つの不備の欄。行の区分で色分け）→
**ここまでが基本のシート（`BASIC_SHEET_NAMES`）**。以降は「照合詳細を含む」（`include_details`）のときだけ:
`照合明細`（セルごとの根拠）→ `図番パターン照合`（根拠）→ `展開接続図`・`ケーブル一覧表`・`線番設定表`・`製作図の接続表`（読み取った明細）→
`Summary`（項目ごとの記号の件数と、図面・ケーブル番号の件数）→ `記号の説明`（記号・項目の判定条件・根拠の語。`legend.py`）。
画面の「分析結果プレビュー」と Excel は同じ `preview_sheets()` から作る（別実装にしない）。
記号の色は他の比較ツールと同じ薄い配色（○＝薄い緑、△＝薄い黄、×＝薄いピンク、？＝薄い青、－＝色なし）。
"""
import difflib
import io
import re
import unicodedata

import pandas as pd

from . import cable_list_table, legend
from .cable_compare import count_rows
from .consistency import (ITEM_COLUMNS, ITEMS, KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, NA, SEP, SET_393,
                          SET_405, SYMBOLS, drawing_relations, fab_drawings_by_cable, pattern_resolutions)
from .cable_extractor import CABLE_BODY
from .cell_values import codes as _codes, values as _values
from .excel_output import display_width
from .symbols import EXCEL_COLORS, NG, UNREAD, VIEWER_COLORS, WEAK, worst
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
INDEX_COLUMNS = ['図面の種類', '図番', 'タイトル', 'サブタイトル', 'ケーブル数', '備考']
OTHER_KIND = 'その他'                                                         # 図面の種類が決まらなかった図面
# 図面一覧の並び: 図面の種類（この順。複数の種類を持つ図面は最初の種類）ごとに、図番の ABC 順。その他は最後
INDEX_KIND_ORDER = [KIND_SCHEMATIC, KIND_LIST, KIND_WIRE, KIND_FAB]
REMARK_COLUMN = '備考'
DEFECT_SCHEMATIC, DEFECT_LIST, DEFECT_WIRE, DEFECT_FAB = '展開接続図不備', 'ケーブル一覧表不備', '線番設定表不備', 'ケーブル製作図不備'
DEFECT_COLUMNS = [DEFECT_SCHEMATIC, DEFECT_LIST, DEFECT_WIRE, DEFECT_FAB]
DRAWING_COLUMNS = [KIND_SCHEMATIC, KIND_LIST, KIND_WIRE, KIND_FAB]            # 図番の列
CABLE_DRAWINGS_COLUMNS = ['ケーブル番号', REMARK_COLUMN, *DRAWING_COLUMNS, *DEFECT_COLUMNS]
DEFECT_SYMBOLS = (NG, UNREAD, WEAK)                                           # 不備の欄に載せる比較の記号（○・－・比較なしは載せない）
# 「ケーブル記載図面」の行の区分 → セルの色（背景, 文字）。薄い配色（Tools/CLAUDE.md の Excel Output Pattern）
CABLE_ONLY_405, CABLE_WITH_405, CABLE_NO_405, CABLE_ALL = '405only', 'with405', 'no405', 'all'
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

# 図面一覧のタイトル・サブタイトルの誤記（赤字）。タイトル・サブタイトルは図面の種類ごとに決まった文言がある（図面の種類 → 正しい文言）
RED_TEXT = (None, '#FF0000')                                                  # 背景なしの赤字（sheet_colors の (背景, 文字)。背景が None なら塗らない）
TITLE_EXPECTED = {KIND_SCHEMATIC: 'ELECTRICAL SCHEMATIC DIAGRAM', KIND_FAB: 'ケーブル製作図', KIND_WIRE: '線番設定表'}
SUBTITLE_EXPECTED = {KIND_LIST: 'ケーブル一覧表'}
MISSPELLING_MIN_RATIO = 0.8                                                   # 正しい文言とこれ以上似ているものだけ誤記とみなす（別の文言は誤記ではない）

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


def _wno_cables(rows):
    """一覧表・線番設定表の行の「W No.」（ケーブル番号）欄にあるユニークなケーブル番号の数（`consistency.table_cables` と同じく `CABLE_BODY` に完全一致する番号だけ）。"""
    body = re.compile(CABLE_BODY)
    return len({c for r in rows for c in _values(r.get('ケーブル番号')) if body.fullmatch(c)})


_FAB_TITLE = re.compile('ケ[ーｰ\\-‐−–—]ブル製作図')                    # `ケ－ブル製作図`（長音が全角ハイフン）も NFKC 後の `-` で受ける


def _kind_from_title(drawing_set, extract):
    """種類が決まらなかった図面（照合に使っておらず、読み取りの種類が付かなかったもの）の図面の種類を、タイトルから決める（図面一覧の表示だけ。照合には使わない）。

    展開接続図（405 のセット）: タイトルに `ELECTRICAL SCHEMATIC`（`DAGRAM` の誤記も可）があり、タイトル・サブタイトルに `DIAGRAM LIST` が無いもの
    （`DIAGRAM LIST` は図面の一覧表で、展開接続図ではない。EE5207-405A）。ケーブル製作図（393 のセット）: タイトルが `ケーブル製作図`（表が見つからない図面。EE3298-568-01A）。
    Returns: 図面の種類、または None。"""
    squash = lambda s: re.sub(r'\s+', '', unicodedata.normalize('NFKC', s or '')).upper()   # noqa: E731
    title, whole = squash(extract.get('title')), squash(extract.get('title')) + squash(extract.get('subtitle'))
    if drawing_set == SET_405 and 'ELECTRICALSCHEMATIC' in title and 'DIAGRAMLIST' not in whole:
        return KIND_SCHEMATIC
    if drawing_set == SET_393 and _FAB_TITLE.search(title):
        return KIND_FAB
    return None


def _text_key(text):
    """文言の比較用: NFKC（全角・半角の違いを無くす）・空白の連続を1つに。大文字小文字・長音とハイフンなど、文字コードの違いは残す。"""
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKC', text or '')).strip()


def index_misspellings(kinds, title, subtitle):
    """図面一覧のタイトル・サブタイトルの誤記。図面の種類ごとに決まった文言（`TITLE_EXPECTED`・`SUBTITLE_EXPECTED`）と、全角・半角の違いを除いて
    文字コードが一致せず、かつ似ている（`MISSPELLING_MIN_RATIO`）ものが誤記（`DAGRAM`・長音が全角ハイフンの `ケ－ブル` など）。似ていない別の文言は誤記にしない。

    Args:
        kinds: 図面の種類のリスト（最初に当てはまるものを使う）。
    Returns: {'タイトル' または 'サブタイトル': 正しい文言}（誤記のあるものだけ）。"""
    found = {}
    for column, text, expected_by_kind in (('タイトル', title, TITLE_EXPECTED), ('サブタイトル', subtitle, SUBTITLE_EXPECTED)):
        expected = next((expected_by_kind[k] for k in kinds if k in expected_by_kind), None)
        if not expected or not text:
            continue
        key = _text_key(text)
        if key != _text_key(expected) and difflib.SequenceMatcher(None, key.upper(), _text_key(expected).upper()).ratio() >= MISSPELLING_MIN_RATIO:
            found[column] = expected
    return found


def _index_kinds(drawing, extract):
    """図面一覧の「図面の種類」の並び（`INDEX_KIND_ORDER` の順）。読み取りの種類が無ければタイトルから（`_kind_from_title`）、それも無ければ `その他`。"""
    kinds = list(drawing['kinds']) or [k for k in (_kind_from_title(drawing.get('set'), extract),) if k]
    return sorted(kinds, key=INDEX_KIND_ORDER.index) or [OTHER_KIND]


def _index_cable_counts(drawing, extract):
    """図面一覧の「図面の種類」と「ケーブル数」。種類ごとに1行（複数の種類は改行で並べる）。
    展開接続図: 図面にあるユニークなケーブル番号の数／ケーブル製作図: 図面にある表の数（線で結ばれた左右の表の組。`fab_tables`）／線番設定表・ケーブル一覧表: W No. 欄のユニークなケーブル番号の数。
    種類が決まらない図面は、タイトルから決める（`_kind_from_title`）。それも無ければ `その他`（図面にあるユニークなケーブル番号の数）。Returns: (図面の種類の文字列, ケーブル数〈種類が1つなら整数、複数なら改行で並べた文字列〉)。"""
    unique = len({c['cable'] for c in extract['cables']})
    counts = {KIND_SCHEMATIC: unique, KIND_FAB: drawing.get('fab_tables', 0),
              KIND_WIRE: _wno_cables(drawing['wire_rows']), KIND_LIST: _wno_cables(drawing['list_rows'])}
    kinds = _index_kinds(drawing, extract)
    numbers = [counts.get(k, unique) for k in kinds]
    return '\n'.join(kinds), numbers[0] if len(numbers) == 1 else '\n'.join(str(n) for n in numbers)


def index_frame(result):
    """抽出した図面の一覧。図面の種類ごと（展開接続図 → ケーブル一覧表 → 線番設定表 → ケーブル製作図 → その他。複数の種類を持つ図面は最初の種類）に、図番の ABC 順。
    列は 図面の種類（先頭）・図番・タイトル・サブタイトル・ケーブル数・備考。"""
    unused = set(result['unused'])
    extracts = {(drawing_set, r['drawing_number']): r for drawing_set, results in result['extracts'].items() for r in results}
    rows = []
    for d in result['drawings']:
        e = extracts[(d['set'], d['drawing_number'])]
        remark = [x for x, on in (('文字が無い', d['no_text']), ('照合に使っていない', d['drawing_number'] in unused)) if on]
        kinds, count = _index_cable_counts(d, e)
        for column, expected in index_misspellings(_index_kinds(d, e), e['title'], e['subtitle']).items():
            remark.append(f"{column}の誤記（{e['title' if column == 'タイトル' else 'subtitle']} → {expected}）")
        first = min((INDEX_KIND_ORDER.index(k) for k in _index_kinds(d, e) if k in INDEX_KIND_ORDER), default=len(INDEX_KIND_ORDER))
        rows.append((first, d['drawing_number'], [kinds, d['drawing_number'], e['title'], e['subtitle'], count, '\n'.join(remark)]))
    return pd.DataFrame([r for _first, _name, r in sorted(rows, key=lambda x: x[:2])], columns=INDEX_COLUMNS)


def cable_remarks(result):
    """ケーブル番号 → 備考（抽出結果の備考を、展開接続図のセット → ケーブル図のセットの図番順に、重複を除いて改行でつなぐ）。"""
    found = {}
    for drawing_set in (SET_405, SET_393):
        for r in result['extracts'][drawing_set]:
            for c in r['cables']:
                if c['remark'] and c['remark'] not in found.setdefault(c['cable'], []):
                    found[c['cable']].append(c['remark'])
    return {cable: '\n'.join(remarks) for cable, remarks in found.items()}


def _defect_column(item):
    """照合明細の「項目」が入る不備の欄。図面の対応の `一覧表`・`製作図` はどの欄にも入らない（None）。"""
    if item == '展開接続図':
        return DEFECT_SCHEMATIC
    if item.startswith('端末') or item.startswith('ケーブル '):
        return DEFECT_LIST
    if item.startswith('線番設定表 '):
        return DEFECT_WIRE
    if item.startswith('芯線 '):
        return DEFECT_FAB
    return None


def cable_defects(result):
    """ケーブルごとの不備。照合明細の比較（`details` の `comparisons`）のうち、記号が × ・？・△ のものを1行ずつ `項目: 図面の種別 記号 根拠` にし、
    項目で決まる欄に入れる（○・－・比較の無いセルは載せない。根拠の文字列を分けず、比較の構造から作る）。

    Returns: {ケーブル番号: {欄名: (改行でつないだ文字列, 載せた記号の最も重いもの)}}。不備の無い欄は含まない。一覧表に無いケーブル（一覧表の図番が空）は含まない。
    一覧表の行が2つ以上あるケーブルは、各行の頭に `図番 行n ` を付ける。"""
    list_rows = {}
    for d in result['details']:
        if d['一覧表の図番']:
            list_rows.setdefault(d['ケーブル番号'], set()).add((d['一覧表の図番'], d['一覧表の行']))
    lines = {}
    for d in result['details']:
        column = _defect_column(d['項目'])
        if column is None or not d['一覧表の図番']:
            continue
        prefix = f"{d['一覧表の図番']} 行{d['一覧表の行']} " if len(list_rows[d['ケーブル番号']]) > 1 else ''
        for kind, symbol, basis in d['comparisons']:
            if symbol in DEFECT_SYMBOLS:
                lines.setdefault(d['ケーブル番号'], {}).setdefault(column, []).append((symbol, f"{prefix}{d['項目']}: {kind} {symbol} {basis}"))
    return {cable: {column: ('\n'.join(t for _, t in items), worst(s for s, _ in items)) for column, items in columns.items()}
            for cable, columns in lines.items()}


def cable_drawing_rows(result):
    """ケーブルごとに、そのケーブルが記載されている図面と、備考・不備。

    Returns: [{'cable', 'remark', 'drawings': {列名: [図番…]}, 'defects': {欄名: (文字列, 記号)}, 'status'}]（ケーブル番号の昇順）。列は 展開接続図（405 の抽出でそのケーブル番号がある図面）・
    ケーブル一覧表・線番設定表（393 の抽出でそのケーブル番号がある図面の種類。一覧表・線番設定表は表の W No. 列のケーブル）・ケーブル製作図（一覧表の製作図パターンが
    当たった製作図。製作図にはケーブル番号が書かれていないので、一覧表経由。ケーブル番号が書かれた製作図があればそれも）。
    status: 展開接続図だけ＝405only／展開接続図とほかのどれか＝with405／展開接続図が無くほかのどれか＝no405／4つすべて＝all。"""
    kinds = {d['drawing_number']: d['kinds'] for d in result['drawings']}
    cables = {}

    def slot(cable):
        return cables.setdefault(cable, {c: set() for c in DRAWING_COLUMNS})
    for r in result['extracts'][SET_405]:
        for c in r['cables']:
            slot(c['cable'])[KIND_SCHEMATIC].add(r['drawing_number'])
    for r in result['extracts'][SET_393]:
        for c in r['cables']:
            for kind in kinds.get(r['drawing_number'], []):
                if kind in (KIND_LIST, KIND_WIRE, KIND_FAB):
                    slot(c['cable'])[kind].add(r['drawing_number'])
    for cable, names in fab_drawings_by_cable(result['drawings']).items():
        if cable in cables:
            cables[cable][KIND_FAB].update(names)
    remarks, defects = cable_remarks(result), cable_defects(result)
    rows = []
    for cable in sorted(cables):
        found = cables[cable]
        others = [found[k] for k in (KIND_LIST, KIND_WIRE, KIND_FAB)]
        if found[KIND_SCHEMATIC] and all(others):
            status = CABLE_ALL
        elif found[KIND_SCHEMATIC]:
            status = CABLE_WITH_405 if any(others) else CABLE_ONLY_405
        else:
            status = CABLE_NO_405
        rows.append({'cable': cable, 'remark': remarks.get(cable, ''), 'drawings': {k: sorted(v) for k, v in found.items()},
                     'defects': defects.get(cable, {}), 'status': status})
    return rows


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
