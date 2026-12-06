"""図面一覧の判定（streamlit・pandas 非依存）。抽出した図面ごとの「図面の種類」「ケーブル数」「備考」と、タイトル・サブタイトルの誤記を決める。
`consistency_output` は、ここで決めた行を DataFrame にして色を付けるだけ。図面の種類は読み取りの結果（`drawing['kinds']`）を使い、
読み取りの種類が付かなかった図面だけタイトルから決める（表示だけ。照合には使わない）。
"""
import difflib
import re
import unicodedata

from .drawing_analysis import wno_cable_numbers
from .drawing_kinds import KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, SET_393, SET_405

INDEX_COLUMNS = ['図面の種類', '図番', 'タイトル', 'サブタイトル', 'ケーブル数', '備考']
OTHER_KIND = 'その他'                                                         # 図面の種類が決まらなかった図面
# 図面一覧の並び: 図面の種類（この順。複数の種類を持つ図面は最初の種類）ごとに、図番の ABC 順。その他は最後
INDEX_KIND_ORDER = [KIND_SCHEMATIC, KIND_LIST, KIND_WIRE, KIND_FAB]

# 図面一覧のタイトル・サブタイトルの誤記（赤字）。タイトル・サブタイトルは図面の種類ごとに決まった文言がある（図面の種類 → 正しい文言）
TITLE_EXPECTED = {KIND_SCHEMATIC: 'ELECTRICAL SCHEMATIC DIAGRAM', KIND_FAB: 'ケーブル製作図', KIND_WIRE: '線番設定表'}
SUBTITLE_EXPECTED = {KIND_LIST: 'ケーブル一覧表'}
MISSPELLING_MIN_RATIO = 0.8                                                   # 正しい文言とこれ以上似ているものだけ誤記とみなす（別の文言は誤記ではない）


def _wno_cables(rows):
    """一覧表・線番設定表の行の「W No.」（ケーブル番号）欄にあるユニークなケーブル番号の数（`table_cables` と同じ `wno_cable_numbers`）。"""
    return len(wno_cable_numbers(rows))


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


def index_kinds(drawing, extract):
    """図面一覧の「図面の種類」の並び（`INDEX_KIND_ORDER` の順）。読み取りの種類が無ければタイトルから（`_kind_from_title`）、それも無ければ `その他`。"""
    kinds = list(drawing['kinds']) or [k for k in (_kind_from_title(drawing.get('set'), extract),) if k]
    return sorted(kinds, key=INDEX_KIND_ORDER.index) or [OTHER_KIND]


def index_cable_counts(drawing, extract):
    """図面一覧の「図面の種類」と「ケーブル数」。種類ごとに1行（複数の種類は改行で並べる）。
    展開接続図: 図面にあるユニークなケーブル番号の数／ケーブル製作図: 図面にある表の数（線で結ばれた左右の表の組。`fab_tables`）／線番設定表・ケーブル一覧表: W No. 欄のユニークなケーブル番号の数。
    種類が決まらない図面は、タイトルから決める（`_kind_from_title`）。それも無ければ `その他`（図面にあるユニークなケーブル番号の数）。Returns: (図面の種類の文字列, ケーブル数〈種類が1つなら整数、複数なら改行で並べた文字列〉)。"""
    unique = len({c['cable'] for c in extract['cables']})
    counts = {KIND_SCHEMATIC: unique, KIND_FAB: drawing.get('fab_tables', 0),
              KIND_WIRE: _wno_cables(drawing['wire_rows']), KIND_LIST: _wno_cables(drawing['list_rows'])}
    kinds = index_kinds(drawing, extract)
    numbers = [counts.get(k, unique) for k in kinds]
    return '\n'.join(kinds), numbers[0] if len(numbers) == 1 else '\n'.join(str(n) for n in numbers)


def index_rows(result):
    """抽出した図面の一覧の行（`INDEX_COLUMNS` の順）。図面の種類ごと（展開接続図 → ケーブル一覧表 → 線番設定表 → ケーブル製作図 → その他。複数の種類を持つ図面は最初の種類）に、図番の ABC 順。"""
    unused = set(result['unused'])
    extracts = {(drawing_set, r['drawing_number']): r for drawing_set, results in result['extracts'].items() for r in results}
    rows = []
    for d in result['drawings']:
        e = extracts[(d['set'], d['drawing_number'])]
        remark = [x for x, on in (('文字が無い', d['no_text']), ('照合に使っていない', d['drawing_number'] in unused)) if on]
        kinds, count = index_cable_counts(d, e)
        for column, expected in index_misspellings(index_kinds(d, e), e['title'], e['subtitle']).items():
            remark.append(f"{column}の誤記（{e['title' if column == 'タイトル' else 'subtitle']} → {expected}）")
        first = min((INDEX_KIND_ORDER.index(k) for k in index_kinds(d, e) if k in INDEX_KIND_ORDER), default=len(INDEX_KIND_ORDER))
        rows.append((first, d['drawing_number'], [kinds, d['drawing_number'], e['title'], e['subtitle'], count, '\n'.join(remark)]))
    return [r for _first, _name, r in sorted(rows, key=lambda x: x[:2])]
