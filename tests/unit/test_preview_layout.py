"""view/preview_layout.py のテスト。守るもの: シート選択はメニューと分かる狭い幅（最長シート名に合わせる）、表の列幅はデータ長に合わせる。"""
import pandas as pd

from view.preview_layout import LINE_MARK, MAX_COLUMN_CHARS, chars_to_px, column_widths, display_frame, sheet_select_width, style_frame


def test_sheet_select_width_has_a_floor_and_follows_longest_name():
    assert sheet_select_width(['Summary', 'ケーブル一覧']) == 160           # 短い名前は下限
    names = ['Summary', 'ケーブル一覧', 'EE3298-639-02G', 'あ' * 15]
    assert sheet_select_width(names) == chars_to_px(30) + 36                # 全角15字=30 が最長
    assert sheet_select_width(names) < 400                                  # 全幅（数百〜千px）にならない
    assert sheet_select_width([]) == 160


def test_column_widths_fit_data_and_cap_at_max():
    df = pd.DataFrame({'図番': ['EE1234-405-01A'], '備考': ['x' * 200]})
    widths, total = column_widths(df)
    assert widths['図番'] == chars_to_px(14)       # 値 14 文字 > ヘッダー 4（全角2字）
    assert widths['備考'] == chars_to_px(MAX_COLUMN_CHARS)
    assert total == sum(widths.values())
    assert column_widths(pd.DataFrame({'a': []}))[0]['a'] == chars_to_px(1)


def test_column_widths_measure_multi_line_cells_as_one_line():
    """守るもの: `st.dataframe` はセル内の改行を空白でつないだ1行に表示するので、列幅は改行を空白にした1行の長さで測る（切れないように。Excel は最長の行の幅）。"""
    df = pd.DataFrame({'図番': ['EE1234-405-01A\nEE1234-405-02B', 'EE1234-405-01A']})
    assert column_widths(df)[0]['図番'] == chars_to_px(14 + 1 + 14)


def test_style_frame_colors_only_the_given_cells_and_returns_the_frame_when_there_are_none():
    """守るもの: 色は `{(行の位置, 列名): (背景, 文字)}` のセルだけに付く（Excel と同じ定義を渡す）。色が無ければ Styler にしない。"""
    df = pd.DataFrame({'a': ['x', 'y'], 'b': ['p', 'q']})
    assert style_frame(df, {}) is df
    html = style_frame(df, {(1, 'b'): ('#FEF1F5', '#9C0006')}).to_html()
    assert html.count('background-color: #FEF1F5') == 1 and html.count('color: #9C0006') == 1
    import re
    assert re.search(r'row1_col1 \{\s*background-color: #FEF1F5;\s*color: #9C0006', html)


def test_display_frame_marks_line_breaks_for_the_preview_without_changing_the_source():
    """守るもの（ユーザー決定 2026-12-06）: `st.dataframe` は改行を描けず空白でつなげるので、プレビューだけ改行を目印（⏎）にして区切りを見えるようにする。
    元の表（Excel の元）は改行のまま。数値・欠損の列は触らず、行・列の位置は同じ（色の指定がそのまま使える）。"""
    df = pd.DataFrame({'図番': ['EE1\nEE2', 'EE3'], '件数': pd.array([1, None], dtype='Int64')})
    shown = display_frame(df)
    assert shown['図番'].tolist() == [f'EE1{LINE_MARK}EE2', 'EE3'] and LINE_MARK == ' ⏎ '
    assert df['図番'].tolist() == ['EE1\nEE2', 'EE3']
    assert shown['件数'].equals(df['件数']) and list(shown.index) == list(df.index)
    assert column_widths(shown)[0]['図番'] == chars_to_px(3 + len(LINE_MARK) + 3)      # 目印を含めた1行の長さで列幅を測る
