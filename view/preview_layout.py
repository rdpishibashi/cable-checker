"""Excelプレビューの表示幅の計算（streamlit 非依存。DXF-extract-labels の「抽出結果プレビュー」と同じ換算）。

- シート選択の selectbox は最長のシート名に合わせた幅にする（既定の全幅だと長すぎてメニューと認識されない）。
- 表の各列はデータの長さに合わせる（Excel出力と同じ表示幅の数え方。全角=2）。セル内の改行（複数データ）は `st.dataframe` では空白でつながった1行に見えるので、
  列幅は改行を空白に置き換えた1行の長さで測る（切れないようにする。Excel は最長の行の幅）。
- `st.dataframe` はセルの中の改行を描けず空白でつなげてしまうので、プレビューだけ改行を目印 `LINE_MARK`（` ⏎ `）に置き換えて区切りを見えるようにする
  （`display_frame()`。Excel は改行のまま）。
- セルの色は Excel と同じ定義（`consistency_output.sheet_colors()`）を pandas Styler にして渡す（`style_frame()`）。
"""
import pandas as pd

from model.excel_output import display_width

PX_PER_CHAR = 8    # 表の列幅 px = 表示幅（全角=2）×8 + 余白
PX_PADDING = 28
MAX_COLUMN_CHARS = 60
MIN_SELECT_WIDTH_PX = 160


def chars_to_px(chars):
    return int(chars * PX_PER_CHAR + PX_PADDING)


def sheet_select_width(names):
    """シート選択 selectbox の幅 px（最長のシート名に合わせる。下限 160px）。"""
    return max(MIN_SELECT_WIDTH_PX, chars_to_px(max((display_width(n) for n in names), default=0)) + 36)


LINE_MARK = ' ⏎ '          # プレビューでの改行の目印（`st.dataframe` は改行を描けない）


def display_frame(frame):
    """プレビュー用の表示。セル内の改行（複数データ）を `LINE_MARK` に置き換える（元の frame は変えない。行・列の位置は同じなので色の指定がそのまま使える）。"""
    frame = frame.copy()
    for column in frame.columns:
        if pd.api.types.is_object_dtype(frame[column]) or pd.api.types.is_string_dtype(frame[column]):
            frame[column] = [v.replace('\n', LINE_MARK) if isinstance(v, str) else v for v in frame[column]]
    return frame


def _one_line(value):
    return '' if pd.isna(value) else str(value).replace('\n', ' ')


def column_widths(df):
    """プレビュー表の列幅 `({列名: px}, 表の幅px)`。各列はヘッダーと値（改行は空白にして1行）の最長に合わせる（最大 60 文字分）。"""
    widths = {}
    for col in df.columns:
        chars = max([display_width(str(col))] + [display_width(_one_line(v)) for v in df[col]])
        widths[col] = chars_to_px(min(chars, MAX_COLUMN_CHARS))
    return widths, sum(widths.values())


def style_frame(frame, colors):
    """`colors`（`{(行の位置, 列名): (背景, 文字)}`。`consistency_output.sheet_colors()`）を背景色・文字色にした pandas Styler。色が無ければ frame のまま。"""
    if not colors:
        return frame
    css = pd.DataFrame('', index=frame.index, columns=frame.columns)
    for (row, column), (background, font) in colors.items():
        css.iat[row, css.columns.get_loc(column)] = f'background-color: {background}; color: {font}'
    return frame.style.apply(lambda _: css, axis=None)
