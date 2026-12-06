"""照合の項目（グループ, 項目）と、判断根拠に書く決まった語。"""
from ..cell_values import item_column

# 項目（グループ, 項目）。整合性チェックシートの列と、Summary の行になる。列名は `グループ｜項目`
ITEMS = [
    ('図面の対応', '一覧表'), ('図面の対応', '製作図'), ('図面の対応', '線番設定表'), ('図面の対応', '展開接続図'),
    *[(f'端末{i}', x) for i in (1, 2) for x in ('ユニット', 'モジュール', '機器符号', '部品種別')],
    ('ケーブル', '種類'), ('ケーブル', 'サイズ'), ('ケーブル', '芯数'),
    ('芯線', '線番'), ('芯線', 'PIN'), ('芯線', '色'),
]


def item_label(column):
    """整合性チェックの列名（`グループ｜項目`）に対応する、照合明細の「項目」。図面の対応は項目だけ、ほかは `グループ 項目`。"""
    group, item = column.split('｜')
    return item if group == '図面の対応' else f'{group} {item}'


ITEM_COLUMNS = [item_column(g, i) for g, i in ITEMS]

# 判断根拠に書く決まった語
B_MATCH = '一致'
B_APPROX = '近似'
B_REGION = '領域'
B_REGION_APPROX = '領域・近似'
B_DEVICE = '機器'
B_DEVICE_APPROX = '機器・近似'
B_NEARBY = '近傍'
B_EXCLUDING_SG = 'SG/SH を除いて一致'
B_GND = 'GND を含む'
B_GND_EXCLUDED = 'GND 線の相手側は対象外'
B_DIRECTION = '向きが決まらない'
B_UNREAD = '読めない'
B_MISSING = '図面に無い'
B_NO_ROW = '対応する行が無い'
B_EMPTY = '値が空'
B_BY_WNO = 'W No. 列で特定'
B_NEAR_TEXT = '近くに同じ文字'
B_NEAR_PREFIX = '近くに前方一致の文字'
B_FAB_SAME_CODE = '製作図に同じ機器符号'
B_PAREN_MISMATCH = '括弧の中が違う'
B_OTHER_UNIT = '別のユニットの端子'

# SG・SH（シールド・ドレイン線）の線番
DRAIN = {'SG', 'SH'}
