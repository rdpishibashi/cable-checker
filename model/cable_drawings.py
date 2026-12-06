"""ケーブル記載図面の判定（streamlit・pandas 非依存）。ケーブルごとに、記載している図面・備考・4つの不備の欄・行の区分を決める。
`consistency_output` は、ここで決めた行を DataFrame にして色を付けるだけ。不備は照合明細の比較（`comparisons`）の記号が × ・？・△ のものを、項目で決まる欄に振り分ける。
"""
from .drawing_kinds import KIND_FAB, KIND_LIST, KIND_SCHEMATIC, KIND_WIRE, SET_393, SET_405
from .patterns import fab_drawings_by_cable
from .symbols import NG, UNREAD, WEAK, worst

DEFECT_SCHEMATIC, DEFECT_LIST, DEFECT_WIRE, DEFECT_FAB = '展開接続図不備', 'ケーブル一覧表不備', '線番設定表不備', 'ケーブル製作図不備'
DEFECT_COLUMNS = [DEFECT_SCHEMATIC, DEFECT_LIST, DEFECT_WIRE, DEFECT_FAB]
DRAWING_COLUMNS = [KIND_SCHEMATIC, KIND_LIST, KIND_WIRE, KIND_FAB]            # 図番の列
DEFECT_SYMBOLS = (NG, UNREAD, WEAK)                                           # 不備の欄に載せる比較の記号（○・－・比較なしは載せない）
CABLE_ONLY_405, CABLE_WITH_405, CABLE_NO_405, CABLE_ALL = '405only', 'with405', 'no405', 'all'


def cable_remarks(result):
    """ケーブル番号 → 備考（抽出結果の備考を、展開接続図のセット → ケーブル図のセットの図番順に、重複を除いて改行でつなぐ）。"""
    found = {}
    for drawing_set in (SET_405, SET_393):
        for r in result['extracts'][drawing_set]:
            for c in r['cables']:
                if c['remark'] and c['remark'] not in found.setdefault(c['cable'], []):
                    found[c['cable']].append(c['remark'])
    return {cable: '\n'.join(remarks) for cable, remarks in found.items()}


def defect_column(item):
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
        column = defect_column(d['項目'])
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
