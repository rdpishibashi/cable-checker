"""整合性チェックの画面操作（streamlit 非依存）。入力ファイルの選別・実行・結果の件数の文言・Excel・「図面の確認」の枠の組み立てを、画面から切り離して持つ。

画面（`app.py`）は、ここの関数が返した値を表示するだけにする。入力ファイルは `name`・`size`・`getvalue()` を持つ（`UploadedFile`）オブジェクトとして受け取る。
画面が使う model の定数・関数（セット・Excel のファイル名・プレビューのシート・ケーブルの選択の既定値など）は、ここから読めるようにしてある。
"""
import os
import re

from model import cable_focus
from model.cable_compare import compare_extracts
from model.cable_extractor import dedupe_by_name, is_dwg_filename, is_target_filename
from model.consistency import check_consistency
from model.consistency_output import CABLE_DRAWINGS_COLOR_NOTE, CABLE_DRAWINGS_SHEET, EXCEL_FILENAME, build_workbook, sheet_colors, sheet_plan
from model.drawing_analysis import analyze_uploads
from model.drawing_kinds import KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, SET_393, SET_405

NO_CABLE = cable_focus.NO_CABLE
ROLE_FAB, ROLE_SCHEMATIC = cable_focus.ROLE_FAB, cable_focus.ROLE_SCHEMATIC

__all__ = ['CABLE_DRAWINGS_COLOR_NOTE', 'CABLE_DRAWINGS_SHEET', 'EXCEL_FILENAME', 'NO_CABLE', 'ROLE_FAB', 'ROLE_SCHEMATIC', 'SET_393', 'SET_405',
           'build_workbooks', 'cable_choices', 'drawing_options', 'drop_same_names', 'is_schematic_option', 'related_drawing_lines',
           'reference_title', 'related_drawings', 'run_check', 'section_title', 'select_files', 'sheet_colors', 'sheet_plan', 'signature', 'stem', 'summary_caption',
           'viewer_sections']


# ---------------------------------------------------------------- 入力ファイル

def stem(name):
    return os.path.splitext(name)[0]


def select_files(uploaded):
    """入力ファイルから処理対象（図番形式の .dxf・同名は先の1件）を選ぶ。

    Returns: (対象の UploadedFile リスト, 無視した件数, 同名でスキップした名前, DWG の名前)
    DWG（図番形式の .dwg）は DXF でないので処理できない。無視した件数には含めない。
    """
    dwg = [f.name for f in uploaded if is_dwg_filename(f.name)]
    targets = [f for f in uploaded if is_target_filename(f.name)]
    keep, skipped = dedupe_by_name([f.name for f in targets])
    ignored = len(uploaded) - len(targets) - len(dwg)
    return [targets[i] for i in keep], ignored, skipped, dwg


def drop_same_names(files, other):
    """`files` のうち、`other` と同じ名前（拡張子・大小文字無視）のものを除く。Returns: (残り, 除いた名前)"""
    taken = {stem(f.name).lower() for f in other}
    kept = [f for f in files if stem(f.name).lower() not in taken]
    return kept, [f.name for f in files if stem(f.name).lower() in taken]


def signature(files):
    """入力が変わったかを見分けるための署名（ファイル名とサイズ）。"""
    return tuple((f.name, f.size) for f in files)


# ---------------------------------------------------------------- 実行・Excel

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


def build_workbooks(result):
    """「照合詳細を含む」のオン・オフそれぞれの Excel のバイト列 `{True: bytes, False: bytes}`。"""
    return {include: build_workbook(result, include_details=include) for include in (True, False)}


def summary_caption(result):
    """結果の件数の要約（図面・ケーブル番号の比較・一覧表の行ごとの照合）。"""
    drawings, rows = result['drawings'], result['rows']
    count = lambda kind: sum(kind in d['kinds'] for d in drawings)  # noqa: E731
    compare = result['compare']['rows']
    both = sum(bool(r['drawings_405'] and r['drawings_393']) for r in compare)
    only_405 = sum(bool(r['drawings_405'] and not r['drawings_393']) for r in compare)
    return (f"展開接続図 {sum(d['set'] == SET_405 for d in drawings)} 図面・ケーブル図 {sum(d['set'] == SET_393 for d in drawings)} 図面"
            f"（一覧表 {count(KIND_LIST)}・線番設定表 {count(KIND_WIRE)}・製作図 {count(KIND_FAB)}・"
            f"照合した展開接続図 {count(KIND_SCHEMATIC)}）／"
            f"ケーブル番号 {len(compare)} 件（両方 {both}・展開接続図だけ {only_405}・ケーブル図だけ {len(compare) - both - only_405}）／"
            f"一覧表の行 {len(rows)} 行（不整合 {sum(r['不整合数'] > 0 for r in rows)} 行・要確認 {sum(r['要確認数'] > 0 for r in rows)} 行）")


# ---------------------------------------------------------------- 「図面の確認」

def drawing_options(files_405, files_393):
    """「図面の確認」で選べる図面 {表示名: UploadedFile}（展開接続図 → 製作図の順、それぞれ図番順）。"""
    options = {}
    for drawing_set, files in ((SET_405, files_405), (SET_393, files_393)):
        for f in sorted(files, key=lambda f: stem(f.name)):
            options[f"{stem(f.name)}（{drawing_set}）"] = f
    return options


def is_schematic_option(label):
    """`drawing_options()` の表示名が展開接続図（405 のセット）のものか。"""
    return label.endswith(f"（{SET_405}）")


def cable_choices(result, drawing):
    """展開接続図 `drawing` で選べるケーブル（先頭は「選ばない」）。"""
    return [NO_CABLE, *cable_focus.cables_in(result, drawing)]


def section_title(role, drawing):
    """図面の開閉枠の見出し（`種別 図番`）。viewer の左ウィンドウのタイトルにも同じものを使う。強調した文字の件数（×・？・△・○）は付けない。"""
    return f"{role} {drawing}"


def related_drawings(texts, uploaded_by_stem):
    """図中の参照 `(-xxx-xx)` の一覧（パターン・図中の文字・一致した図面）。表示用で、Excel の「図番パターン照合」は別（405 のセット内だけ）。"""
    return cable_focus.drawing_refs(texts, uploaded_by_stem)


REF_SHOWN = '参照図面枠で表示できる'
REF_MISSING = '参照図面が入力ファイルに含まれていない'
_MARKDOWN_SPECIAL = re.compile(r'([\\`*_~$<>\[\]|])')


def reference_title(pattern, drawing):
    """参照図面の開閉枠の見出し（`参照図面（-405-08） 図番`）。viewer の左ウィンドウのタイトルにも同じものを使う。"""
    return f"参照図面（{pattern}） {drawing}"


def related_drawing_lines(refs):
    """`related_drawings()` の表示用の行（Markdown の箇条書き）。参照が無ければ空のリスト。

    見出しの次から、図面中にある参照の文字（`to POWER LINE (-405-08)` など。パターンはその文字に含まれるので別には出さない）を出現順に1行ずつ、
    `文字：参照図面枠で表示できる`（入力ファイルに一致する図面がある）か `文字：参照図面が入力ファイルに含まれていない` を付けて並べる。
    1つの文字が複数の参照を持つとき（`(-405-01,02)` など）は、その行に `パターン は …` を並べて区別する。"""
    if not refs:
        return []
    by_text = {}
    for r in refs:
        for text in r['texts']:
            by_text.setdefault(text, []).append((r['pattern'], REF_SHOWN if r['matches'] else REF_MISSING))
    lines = ["**参照図面**（図面中にある参照図面）"]
    for text, found in by_text.items():
        status = found[0][1] if len(found) == 1 else '／'.join(f"{pattern} は{state}" for pattern, state in found)
        shown = _MARKDOWN_SPECIAL.sub(lambda m: '\\' + m.group(1), text)         # Markdown の記号は文字として出す
        lines.append(f"- {shown}：{status}")
    return lines


def viewer_sections(result, uploaded, uploaded_by_stem, cable, refs, schematic):
    """「図面の確認」に出す開閉枠の並び。各要素は `{'title', 'role', 'drawing', 'uploaded', 'cable', 'marks', 'shapes', 'default_open'}`。

    製作図など展開接続図以外（`schematic=False`）は、その図面だけを開いて出す。展開接続図は、ケーブルを選んでいなければその図面だけ、
    選んでいれば関連する一覧表・線番設定表・製作図・展開接続図（照合の記号の色の強調つき）を並べ、続けて図中の参照で一致した図面を閉じて並べる。
    """
    name = stem(uploaded.name)
    if not schematic:
        return [_section(ROLE_FAB, name, uploaded, NO_CABLE, default_open=True)]
    sections = []
    if cable == NO_CABLE:
        sections.append(_section(ROLE_SCHEMATIC, name, uploaded, cable, default_open=True))
    else:
        for sec in cable_focus.focus(result, cable, name):
            target = uploaded if sec['drawing'] == name else uploaded_by_stem.get(sec['drawing'])
            if target is None:
                continue
            sections.append(_section(sec['role'], sec['drawing'], target, cable, marks=sec['marks'], shapes=sec['shapes'],
                                     default_open=sec['drawing'] == name and sec['role'] == ROLE_SCHEMATIC))
    for r in refs:
        for ref_name in r['matches']:
            if ref_name != name:
                sections.append({**_section(f"ref{r['pattern']}", ref_name, uploaded_by_stem[ref_name], cable,
                                            marks=[] if cable != NO_CABLE else None),
                                 'title': reference_title(r['pattern'], ref_name)})
    return sections


def _section(role, drawing, uploaded, cable, marks=None, shapes=None, default_open=False):
    return {'title': section_title(role, drawing), 'role': role, 'drawing': drawing, 'uploaded': uploaded, 'cable': cable,
            'marks': marks, 'shapes': shapes, 'default_open': default_open}
