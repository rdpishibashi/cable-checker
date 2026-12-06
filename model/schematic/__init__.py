"""展開接続図（405）のケーブル記号の読み取り（streamlit 非依存）。

実現性検討（docs/feasibility/schematic_405/）の試作 `schematic.py` の移植。規則・閾値は試作のまま。

手順:
  1. ケーブル番号（`W No.M65206` または番号だけの文字）→ 引出線（線の矢印・ポリラインの矢印・LEADER）→ 矢印の先
  2. 先端のケーブル記号（楕円・長円・円筒の2つの楕円・1本の線）→ 記号を横切る芯線
  3. 芯線を端点でたどり、両端のコネクタ枠（ピン番号・コネクタ名）・端子の円・接地記号を読む
  4. 端ごとに、ユニットの根拠を集める: 端末の位置を含む領域の名称候補（DXF-extract-labels の領域抽出）、
     コネクタの先の配線をたどった機器の箱の文字、機器符号のラベルの近くの文字

`drawing_geometry.collect()`（393 用）は使わない: 405 では `JZB_*` が図面枠ではなく普通のブロック
（ケーブル番号と引出線が入っている）で、文字の回転（縦書き）も要るため、この `collect()` が別に集める。
一覧表との突き合わせ（ユニット名の判定）は `consistency.py`（`checks/`）が行う。このモジュールは図面から読んだ事実だけを返す。

構成（依存は上から下の一方向）: `geometry`（収集・幾何）← `labels`（ケーブル番号・矢印・引出線）・`cable_symbols`（ケーブル記号・芯線・シールド）
← `terminals`（芯線の両端）← `devices`（機器の箱・途切れた枠）← `reader`（1枚の図面を読む）。
"""
from .reader import analyze_schematic, find_references

__all__ = ['analyze_schematic', 'find_references']
