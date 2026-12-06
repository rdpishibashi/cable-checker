"""Cable-checker: 展開接続図（405）とケーブル図（393）の DXF から、ケーブル番号の抽出・比較と、
ケーブル一覧表・線番設定表・ケーブル製作図・展開接続図の整合性チェックを1回で行う（View 層）。

処理は model/ に置き、この画面は入力の受け取り・表示・ダウンロードだけを担う。
画面は1つ（タブなし）。405 と 393 のアップローダーを左右に並べ、「整合性をチェック」で結果（分析結果プレビュー・図面の確認・Excel）を出す。
「図面の確認」は図面ごとの開閉枠で viewer を出し、展開接続図でケーブルを選ぶと関連する図面を並べて照合の記号の色で強調する。
"""
import os

import streamlit as st

from model import cable_focus
from model.cable_extractor import dedupe_by_name, is_dwg_filename, is_target_filename
from model.consistency import run_check
from model.drawing_kinds import KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, SET_393, SET_405
from model.consistency_output import EXCEL_FILENAME as CHECK_FILENAME
from model.consistency_output import build_workbook as build_check_workbook
from model.consistency_output import CABLE_DRAWINGS_COLOR_NOTE, CABLE_DRAWINGS_SHEET
from model.consistency_output import sheet_colors as check_sheet_colors
from model.consistency_output import sheet_plan as check_sheet_plan
from view import cable_viewer
from view.preview_layout import column_widths, sheet_select_width, style_frame

st.set_page_config(page_title="Cable-checker", page_icon="🔌", layout="wide")

CHECK_RESULT_KEY = 'check_result'  # {'sig': 入力の署名（405 の署名, 393 の署名）, 'result': run_check() の結果, 'errors': [...], 'xlsx': {照合詳細を含む: bytes}}
INCLUDE_DETAILS_KEY = 'include_details_check'  # チェックボックス「照合詳細を含む」（既定はオフ＝基本の3シートだけ。オンで全11シート）
SET_LABELS = {SET_405: '展開接続図（405）', SET_393: 'ケーブル図（393）'}
SPINNER_TEXT = "図面を読み取っています…（図面の数によっては数十秒かかります）"
SECTION_STATUS_TEXT = "結果をまとめています…"


def _target_files(uploaded):
    """入力ファイルから処理対象（図番形式の .dxf・同名は先の1件）を選ぶ。

    Returns: (対象の UploadedFile リスト, 無視した件数, 同名でスキップした名前, DWG の名前)
    DWG（図番形式の .dwg）は DXF でないので処理できない。無視した件数には含めない。
    """
    dwg = [f.name for f in uploaded if is_dwg_filename(f.name)]
    targets = [f for f in uploaded if is_target_filename(f.name)]
    keep, skipped = dedupe_by_name([f.name for f in targets])
    ignored = len(uploaded) - len(targets) - len(dwg)
    return [targets[i] for i in keep], ignored, skipped, dwg


def _stem(name):
    return os.path.splitext(name)[0]


def _drop_names_of(files, other):
    """`files` のうち、`other` と同じ名前（拡張子・大小文字無視）のものを除く。Returns: (残り, 除いた名前)"""
    taken = {_stem(f.name).lower() for f in other}
    kept = [f for f in files if _stem(f.name).lower() not in taken]
    return kept, [f.name for f in files if _stem(f.name).lower() in taken]


def _signature(files):
    return tuple((f.name, f.size) for f in files)


def _render_header():
    st.title("Cable-checker - 展開接続図・ケーブル図の整合性チェック")
    st.write(
        "展開接続図（405）とケーブル図（393）のDXFファイルをアップロードし、ケーブル番号の抽出・比較と、"
        "ケーブル一覧表・線番設定表・ケーブル製作図・展開接続図の整合性チェックを行います。"
    )

    # 日本語の文字だけを英数字より小さく（94%）表示する。
    # @font-face の unicode-range で日本語グリフ範囲だけ別フォント定義にし、
    # size-adjust で縮小率を指定する（文字単位で自動的に使い分けられるため、
    # ウィジェットごとのフォントサイズ指定は不要）。st.dataframe/Plotly の
    # Canvas 描画部分には効かない場合がある。
    st.markdown("""
        <style>
        /* 日本語グリフ専用のフォント定義: 94%縮小（ユーザー調整済み） */
        @font-face {
            font-family: "AppMixedFont";
            src: local("Hiragino Kaku Gothic ProN"), local("Yu Gothic UI"),
                 local("Yu Gothic"), local("Meiryo");
            unicode-range: U+3000-303F,  /* 句読点・記号 */
                           U+3040-30FF,  /* ひらがな・カタカナ */
                           U+FF00-FFEF,  /* 全角英数・半角カナ */
                           U+4E00-9FFF, U+3400-4DBF;  /* 漢字 */
            size-adjust: 94%;
        }
        /* 上記範囲外（英数字）は通常サイズのフォントにフォールバック */
        @font-face {
            font-family: "AppMixedFont";
            src: local("Source Sans Pro"), local("Helvetica Neue"), local("Arial");
        }
        .stApp, .stApp p, .stApp li, .stApp label, .stApp td, .stApp th,
        .stApp h1, .stApp h2, .stApp h3, .stApp input, .stApp button {
            font-family: "AppMixedFont", sans-serif !important;
        }
        </style>
    """, unsafe_allow_html=True)

    with st.expander("ℹ️ プログラム説明", expanded=False):
        st.info("\n".join([
            "**使用手順：**",
            "1. 展開接続図（405）とケーブル図（393）のDXFファイルを、それぞれの入力ファイル欄に登録します"
            "（複数可・フォルダ可。図番の形式でないファイルは無視されます。DWGファイルは読み込めないので、"
            "DXFに変換してください。両方に同じ名前のファイルがあるときは、展開接続図の側を使います）。"
            "両方のアップロードが完了すると「整合性をチェック」ボタンが有効になります",
            "2. 「整合性をチェック」ボタンを押し、結果を「分析結果プレビュー」で確認して、Excelをダウンロードします"
            "（cable_consistency.xlsx）",
            "",
            "**チェックの内容：** ケーブル一覧表の1行ごとに、図面の対応・端末（ユニット・モジュール・機器符号・部品種別）・"
            "ケーブル（種類・芯数）・芯線（線番・PIN・色）を照合します。393 の図面（ケーブル一覧表・線番設定表・ケーブル製作図）は"
            "内容から見分け、一覧表の「接続図図面番号」が指す展開接続図を読んで照合します。"
            "各項目の判定は ○一致・△一致（根拠が弱い）・×不整合・？読めない・－対象外 の記号で、根拠は「照合明細」シートに出ます。",
            "",
            "**ケーブル番号：** `M` または `C`＋数字2桁＋英数字3文字（末尾に英字1文字を許す。例: M39001、M06004B、M65A61、C10021）。"
            "全角は半角にそろえます。「W No.」に続く番号は、番号の後ろの文字とラベルのすぐ下の文字を「備考」に入れます。同じ図面内の重複は1つにまとめます。"
            "ケーブルごとに記載している図面（展開接続図・ケーブル一覧表・線番設定表・ケーブル製作図）は「ケーブル記載図面」シートに出ます。",
            "",
            "**Excelファイルの内容：** 図面一覧／図面の関係／ケーブル記載図面／照合明細／図番パターン照合／展開接続図／ケーブル一覧表／"
            "線番設定表／製作図の接続表／Summary／記号の説明。「ケーブル記載図面」には、ケーブルごとの備考と、展開接続図・ケーブル一覧表・"
            "線番設定表・ケーブル製作図の不備（×・？・△ の照合の根拠）も出ます。既定では図面一覧・図面の関係・ケーブル記載図面の3つだけを出し、"
            "「チェック結果」の「照合詳細を含む」をオンにすると、照合明細以降のシートも出します。",
        ]))


def _render_uploader(drawing_set, label):
    """1つのセットのアップローダーと、受け取った内容の件数・警告。Returns: 処理対象の UploadedFile リスト。"""
    uploaded = st.file_uploader(f"{label}（複数可，フォルダ可）", accept_multiple_files=True,
                                key=f'uploader_{drawing_set}')
    files, ignored, skipped, dwg = _target_files(uploaded or [])
    if uploaded:
        st.caption(f"処理対象 {len(files)} 件（図番形式でないファイル {ignored} 件は無視）")
    for name in skipped:
        st.warning(f"{name} は同名のファイルが先にあるためスキップしました。")
    for name in dwg:
        st.warning(f"{name} はDWGファイルのため読み込めません。DXFに変換してアップロードしてください。")
    return files


def _run_check(files_405, files_393, sig):
    """2つのセットを読んで照合・比較し、結果と Excel をセッションに保存する。進捗は円形の spinner と、段階・ファイル名の caption。"""
    with st.spinner(SPINNER_TEXT):
        status = st.empty()

        def on_progress(done, total, name, phase):
            status.caption(f"{phase} ({done + 1}/{total}): {name}")

        result, errors = run_check([(f.name, f.getvalue()) for f in files_405],
                                   [(f.name, f.getvalue()) for f in files_393], progress=on_progress)
        status.caption(SECTION_STATUS_TEXT)
        xlsx = {include: build_check_workbook(result, include_details=include) for include in (True, False)}
        status.empty()
    st.session_state[CHECK_RESULT_KEY] = {'sig': sig, 'result': result, 'errors': errors, 'xlsx': xlsx}


def _drawing_options(files_405, files_393):
    """「図面の確認」で選べる図面 {表示名: UploadedFile}（展開接続図 → 製作図の順、それぞれ図番順）。"""
    options = {}
    for drawing_set, files in ((SET_405, files_405), (SET_393, files_393)):
        for f in sorted(files, key=lambda f: _stem(f.name)):
            options[f"{_stem(f.name)}（{drawing_set}）"] = f
    return options


def _render_check_preview(result, include_details):
    """出力する Excel の中身のプレビュー（シートの組み立ては `preview_sheets()`。ダウンロードする Excel と同じ関数）。
    シートを操作したら、枠を開いたままにする（on_change。無条件に開くと初回から開いてしまう）。"""
    sheets = {name: (frame, cable_rows) for name, frame, cable_rows in check_sheet_plan(result, include_details=include_details)}
    names = list(sheets)
    key, open_key = 'preview_sheet_check', 'preview_expanded_check'

    def mark_expanded():
        st.session_state[open_key] = True

    with st.expander("分析結果プレビュー", expanded=st.session_state.get(open_key, False)):
        sheet = st.selectbox("シートを選択", names, key=key, on_change=mark_expanded, width=sheet_select_width(names))
        if sheet == CABLE_DRAWINGS_SHEET:
            st.caption('  \n'.join(CABLE_DRAWINGS_COLOR_NOTE))                # 色の意味（Excel の色と同じ）。2つの説明は別の行にし、段落の隙間は空けない（1つの caption の中の改行）
        frame, cable_rows = sheets[sheet]
        widths, table_width = column_widths(frame)
        column_config = {col: st.column_config.Column(width=px) for col, px in widths.items()}
        # Excel と同じ色（選んだシートだけ作る）。セル内の改行は st.dataframe では空白つなぎの1行に見える（Excel は改行・上詰め）
        st.dataframe(style_frame(frame, check_sheet_colors(sheet, frame, cable_rows)), width=table_width, hide_index=True,
                     column_config=column_config, key='preview_table_check')


def _section_title(role, drawing):
    """図面の開閉枠の見出し（`種別 図番`）。viewer の左ウィンドウのタイトルにも同じものを使う。強調した文字の件数（×・？・△・○）は付けない。"""
    return f"{role} {drawing}"


def _viewer_section(title, role, drawing, uploaded, cable, marks=None, default_open=False, shapes=None):
    """図面1枚の開閉枠。開いているときだけ描画する（閉じた枠の図面は送らない）。"""
    key = f"drawing_exp_check_{role}_{drawing}_{cable}"
    with st.expander(title, expanded=default_open, key=key, on_change="rerun") as exp:
        if exp.open:
            cable_viewer.render_cable_viewer(
                uploaded.name, uploaded.getvalue(), key=f"drawing_mount_check_{role}_{drawing}",
                marks=marks, title=title, shapes=shapes)


def _related_drawings(texts, uploaded_by_stem):
    """図中の参照 `(-xxx-xx)` の一覧（パターン・図中の文字・一致した図面）。表示用で、Excel の「図番パターン照合」は別（405 のセット内だけ）。"""
    refs = cable_focus.drawing_refs(texts, uploaded_by_stem)
    if not refs:
        st.caption("関連図面（図中の参照 `(-xxx-xx)`）はありません。")
        return []
    lines = ["**関連図面**（図中の参照 `(-xxx-xx)`。入力ファイルに一致する図面があれば、下の開閉枠で表示できます）"]
    for r in refs:
        found = '、'.join(r['matches']) if r['matches'] else '入力ファイルに含まれていない'
        lines.append(f"- `{r['pattern']}`（図中の文字: {' ／ '.join(r['texts'][:3])}）→ {found}")
    st.markdown('\n'.join(lines))
    return refs


def _render_drawing_section(result, files_405, files_393):
    """「図面の確認」: 入力ファイル図面を種別のタイトル付きの開閉枠で表示する。
    展開接続図を選ぶと、ケーブル番号を1つ選べる（関連する一覧表・線番設定表・製作図・展開接続図を並べて、関連する文字を記号の色で示す）。
    展開接続図の図中の参照 `(-xxx-xx)` は「関連図面」として一覧し、入力ファイルに一致する図面は開閉枠で表示できる。"""
    options = _drawing_options(files_405, files_393)
    if not options:
        return
    uploaded_by_stem = {_stem(f.name): f for f in [*files_393, *files_405]}
    with st.expander("図面の確認", expanded=False, key='drawing_section_check', on_change="rerun") as section:
        if not section.open:
            return
        if st.session_state.get('drawing_select_check') not in options:
            st.session_state.pop('drawing_select_check', None)
        label = st.selectbox("図面を選択", list(options), key='drawing_select_check', width=sheet_select_width(list(options)))
        uploaded = options[label]
        stem = _stem(uploaded.name)
        if not label.endswith(f"（{SET_405}）"):
            _viewer_section(_section_title(cable_focus.ROLE_FAB, stem), cable_focus.ROLE_FAB, stem, uploaded, cable_focus.NO_CABLE,
                            default_open=True)
            return
        cables = [cable_focus.NO_CABLE, *cable_focus.cables_in(result, stem)]
        if st.session_state.get('drawing_cable_check') not in cables:
            st.session_state.pop('drawing_cable_check', None)
        cable = st.selectbox("ケーブルを選択", cables, key='drawing_cable_check', width=sheet_select_width(cables))
        refs = _related_drawings(cable_viewer.drawing_texts(uploaded.getvalue()), uploaded_by_stem)

        if cable == cable_focus.NO_CABLE:
            _viewer_section(_section_title(cable_focus.ROLE_SCHEMATIC, stem), cable_focus.ROLE_SCHEMATIC, stem, uploaded, cable,
                            default_open=True)
        else:
            for sec in cable_focus.focus(result, cable, stem):
                target = uploaded if sec['drawing'] == stem else uploaded_by_stem.get(sec['drawing'])
                if target is None:
                    continue
                _viewer_section(_section_title(sec['role'], sec['drawing']), sec['role'], sec['drawing'], target, cable,
                                marks=sec['marks'], shapes=sec['shapes'], default_open=sec['drawing'] == stem and sec['role'] == cable_focus.ROLE_SCHEMATIC)
        for r in refs:
            for name in r['matches']:
                if name != stem:
                    _viewer_section(f"関連図面 {r['pattern']}　{name}", f"ref{r['pattern']}", name, uploaded_by_stem[name], cable,
                                    marks=[] if cable != cable_focus.NO_CABLE else None)


def _render_check_result(state, files_405, files_393):
    for name, message in state['errors']:
        st.error(f"{name} を処理できませんでした: {message}")
    result = state['result']
    for d in result['drawings']:
        if d['no_text']:
            st.warning(f"{d['drawing_number']} は文字が無いため読み取れません（文字が線に分解されている可能性があります。"
                       "元のDWGから文字を残してDXFに変換し直してください）。")
        sch = d.get('schematic')
        if sch and sch['region_error']:
            st.warning(f"{d['drawing_number']} は領域を検出できませんでした。ユニットは機器・近傍のラベルだけで判定しています"
                       f"（{sch['region_error']}）。")
    if result['unused']:
        st.info(f"ケーブル一覧表・線番設定表・ケーブル製作図ではない図面 {len(result['unused'])} 件：{'、'.join(result['unused'])}")
    st.subheader("チェック結果")
    st.caption(_summary_caption(result))
    include_details = st.checkbox("照合詳細を含む", value=False, key=INCLUDE_DETAILS_KEY,
                                  help="オンにすると、照合明細・図番パターン照合・展開接続図・ケーブル一覧表・線番設定表・製作図の接続表・Summary・記号の説明のシートも出します"
                                       "（オフは、図面一覧・図面の関係・ケーブル記載図面の3つだけ。プレビューにも Excel にも効きます）。")
    _render_check_preview(result, include_details)
    _render_drawing_section(result, files_405, files_393)
    st.download_button(
        "分析結果ダウンロード", data=state['xlsx'][include_details], file_name=CHECK_FILENAME,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary", key='download_check',
    )


def _summary_caption(result):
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


def main():
    _render_header()
    col_405, col_393 = st.columns(2)
    with col_405:
        files_405 = _render_uploader(SET_405, SET_LABELS[SET_405])
    with col_393:
        files_393 = _render_uploader(SET_393, SET_LABELS[SET_393])
        files_393, same_name = _drop_names_of(files_393, files_405)
        for name in same_name:
            st.warning(f"{name} は展開接続図（405）に同じ名前があるため、ケーブル図（393）の側をスキップしました。")

    if not files_405 or not files_393:
        st.info("図番形式（例: EE6892-610-01B.dxf）のDXFファイルを、展開接続図・ケーブル図の両方にアップロードしてください。"
                "大きなファイルはアップロードに時間がかかります。各欄の進捗表示が消えて両方の件数が出るまでお待ちください。")
        st.button("整合性をチェック", type="primary", key='run_check', disabled=True)
        return

    sig = (_signature(files_405), _signature(files_393))
    state = st.session_state.get(CHECK_RESULT_KEY)
    done = bool(state and state['sig'] == sig)
    # 今の入力の結果が出ているときは、再実行できるが「次の操作」ではないので白（結果を出したら青はダウンロード）
    if st.button("整合性をチェック", type="secondary" if done else "primary", key='run_check'):
        _run_check(files_405, files_393, sig)
        st.rerun()
    if done:
        _render_check_result(state, files_405, files_393)


main()
