"""整合性チェックの Excel・プレビュー（consistency_output.py）の合成データテスト。

守るもの: シート名と順（「照合詳細を含む」のオン・オフ）、プレビューと Excel の一致、照合明細の行色、根拠のシート（図番パターン照合・展開接続図の読み取り）、
ケーブル記載図面（備考・不備の欄・色）、Arrow への変換。
"""
import io

import openpyxl
import pandas as pd
import pytest

from model import cable_drawings as CD
from model import consistency_output as out
from model import drawing_index as DI
from model.cable_compare import compare_extracts
from model.checks import items as ITEMS_MODULE
from model.checks.items import ITEM_COLUMNS, ITEMS, item_label
from model.consistency import check_consistency
from model.symbols import SYMBOLS
from model.consistency_output import (
    BASIC_SHEET_NAMES, DETAIL_COLUMNS, FIXED_SHEET_NAMES, build_workbook, preview_sheets, summary_frame,
)
from tests.unit.test_consistency import (
    CABLE, FAB_NAME, LIST_NAME, SCH_NAME, WIRE_NAME, by_name, build, wire_row, with_schematic,
)

FILLS = {'○': 'EAF7EC', '△': 'FFF6D5', '×': 'FEF1F5', '？': 'EAF1FB'}


def make_result():
    """393 の連鎖＋展開接続図。色（製作図 (WH) と 405 (BK)）だけ × になる。線番設定表にだけあるケーブルの行も足す。"""
    drawings = with_schematic(build(), keep_wire_table=True, row={'端末2_モジュール': 'R1'})
    by_name(drawings, FAB_NAME).update(
        fab_tables=2, fab_texts=['R2-3.5', 'CONN', 'ACCESSORY CABLE'],
        fab_conns=[{'端の数': 2, '端1_表': 'CN1', '端1_位置': '左', '端1_行': 1, '端1_線番': '*1', '端1_PIN No.': '',
                    '端2_表': 'CN2', '端2_位置': '右', '端2_行': 1, '端2_線番': '', '端2_PIN No.': 'A',
                    'ラベル': '(BK)', '削除されたラベル': ''},
                   {'端の数': 2, '端1_表': 'CN1', '端1_位置': '左', '端1_行': 2, '端1_線番': '*2', '端1_PIN No.': '',
                    '端2_表': 'CN2', '端2_位置': '右', '端2_行': 2, '端2_線番': '', '端2_PIN No.': 'B',
                    'ラベル': '(WH)', '削除されたラベル': ''}])
    by_name(drawings, WIRE_NAME)['wire_rows'].append(wire_row(cable='M99999', n=(1,)))
    drawings.append(drawing_without_kind())
    return with_extracts(check_consistency(drawings), {
        '405': [extract(SCH_NAME, [CABLE, 'M70001'], title='ELECTRICAL SCHEMATIC DIAGRAM')],
        '393': [extract('EE0002-002-02A', []), extract(FAB_NAME, []), extract(WIRE_NAME, [CABLE, 'M99999'], title='線番設定表'),
                extract(LIST_NAME, [CABLE], subtitle='ケーブル一覧表')]})            # 図番順（`analyze_uploads` と同じ）


def extract(name, cables, title='', subtitle=''):
    return {'drawing_number': name, 'title': title, 'subtitle': subtitle,
            'cables': [{'cable': c, 'remark': f'備考{c}'} for c in cables]}


def with_extracts(result, extracts):
    """照合の結果に、`run_check()` と同じ形で抽出結果とケーブル番号の比較を足す。"""
    result['extracts'] = extracts
    result['compare'] = compare_extracts(extracts['405'], extracts['393'])
    return result


def drawing_without_kind():
    from tests.unit.test_consistency import drawing
    return drawing('EE0002-002-02A')


# ---------------------------------------------------------------- 構成

def test_sheets_are_in_the_documented_order_and_columns():
    sheets = dict(preview_sheets(make_result()))
    assert list(sheets) == [
        '図面一覧', '図面の関係', 'ケーブル記載図面', '照合明細', '図番パターン照合', '展開接続図', 'ケーブル一覧表', '線番設定表', '製作図の接続表',
        'Summary', '記号の説明'] == FIXED_SHEET_NAMES
    for removed in ('ケーブル抽出', '整合性チェック', '芯線照合', '製作図の文字'):      # 2026-12-06 に削除したシート
        assert removed not in sheets
    assert ITEM_COLUMNS[0] == '図面の対応｜一覧表' and ITEM_COLUMNS[-1] == '芯線｜色'
    assert list(sheets[out.DETAIL_SHEET].columns) == DETAIL_COLUMNS              # 照合明細の比較の構造（comparisons）は出力に出ない
    assert {'ケーブル番号', '図番', '行'} <= set(sheets[out.LIST_SHEET].columns)
    wire = sheets[out.WIRE_SHEET]
    assert {'線番1', '線番2', '接続先1_ユニット', '接続先2_端子台'} <= set(wire.columns)
    assert not any('判定' in c for c in wire.columns)         # 判定は照合明細に移った


@pytest.mark.parametrize('include', [True, False])
def test_include_details_off_keeps_only_the_three_basic_sheets_in_preview_and_workbook(include):
    """守るもの（ユーザー決定 2026-12-06）: 「照合詳細を含む」がオフのときは 図面一覧・図面の関係・ケーブル記載図面 の3シートだけ（Summary・記号の説明も出さない）。
    プレビューと Excel の両方に効き、オンは全11シート。"""
    result = make_result()
    expected = FIXED_SHEET_NAMES if include else BASIC_SHEET_NAMES
    assert BASIC_SHEET_NAMES == ['図面一覧', '図面の関係', 'ケーブル記載図面']
    assert [n for n, _ in preview_sheets(result, include_details=include)] == expected
    assert openpyxl.load_workbook(io.BytesIO(build_workbook(result, include_details=include))).sheetnames == expected


def test_preview_sheets_match_workbook_sheets_and_cells():
    """守るもの: 画面のプレビューと出力する Excel が同じ内容（「照合詳細を含む」のオン・オフの両方）。"""
    result = make_result()
    for include in (True, False):
        sheets = preview_sheets(result, include_details=include)
        book = pd.read_excel(io.BytesIO(build_workbook(result, include_details=include)), sheet_name=None, keep_default_na=False)
        assert list(book) == [n for n, _ in sheets]
        _assert_same_cells(book, sheets)


def _assert_same_cells(book, sheets):
    for name, frame in sheets:
        # 欠損（空欄）は Excel から読むと空文字。Int64 の欠損は <NA> と出るので、空文字にそろえて比べる
        shown = frame.astype(object).where(frame.notna(), '')
        assert book[name].astype(str).values.tolist() == shown.astype(str).values.tolist(), name
        assert list(book[name].columns) == list(frame.columns)


# ---------------------------------------------------------------- Summary

def test_summary_counts_symbols_per_item_and_drawing_kinds():
    summary = summary_frame(make_result()).set_index('項目')
    # 一覧表の行1本＋線番設定表にだけあるケーブル1本＝2行
    assert summary.loc['図面の対応｜一覧表', ['○', '△', '×', '？', '－', '件数']].tolist() == [1, 0, 1, 0, 0, 2]
    assert summary.loc['芯線｜色', ['○', '×', '－']].tolist() == [0, 1, 1]
    assert summary.loc['図面: ケーブル一覧表', '件数'] == 1
    assert summary.loc['図面: 線番設定表', '件数'] == 1
    assert summary.loc['図面: ケーブル製作図（線番/PIN の表がある）', '件数'] == 1
    assert summary.loc['図面: 展開接続図（照合に使った）', '件数'] == 1
    assert summary.loc['図面: 文字の無い図面', '件数'] == 0
    assert summary.loc['図面: 照合に使っていない図面', '件数'] == 1
    assert summary.loc['図面: 全体', '件数'] == 5
    assert summary.loc['図面: 展開接続図（405）のセット', '件数'] == 1 and summary.loc['図面: ケーブル図（393）のセット', '件数'] == 4
    # ケーブル番号の比較: 405 に CABLE・M70001、393 に CABLE・M99999
    assert summary.loc['ケーブル番号: 展開接続図', '件数'] == 2 and summary.loc['ケーブル番号: ケーブル図', '件数'] == 2
    assert summary.loc['ケーブル番号: 両方にある', '件数'] == 1
    assert summary.loc['ケーブル番号: 展開接続図だけ', '件数'] == 1 and summary.loc['ケーブル番号: ケーブル図だけ', '件数'] == 1


def test_links_point_at_the_detail_row_of_the_same_item():
    """各セルのリンク先（照合明細の通し番号。結果のデータ `links`）は、同じ項目の根拠の行（線番設定表だけ3行の先頭）。"""
    result = make_result()
    for row in result['rows']:
        for col_name in ITEM_COLUMNS:
            label = result['details'][row['links'][col_name]]['項目']
            assert label.startswith(item_label(col_name)), (col_name, label)
            assert result['details'][row['links'][col_name]]['ケーブル番号'] == row['ケーブル番号']


# ---------------------------------------------------------------- 照合明細・根拠のシート

def test_detail_rows_are_colored_by_judgment():
    ws = openpyxl.load_workbook(io.BytesIO(build_workbook(make_result())))[out.DETAIL_SHEET]
    header = [c.value for c in ws[1]]
    judge = header.index('判定')
    seen = {}
    for row in ws.iter_rows(min_row=2):
        fills = {c.fill.fgColor.rgb[-6:] if c.fill.fill_type else None for c in row}
        assert len(fills) == 1                                           # 行の中で色が揃っている
        seen.setdefault(row[judge].value, fills.pop())
    assert seen['○'] == 'EAF7EC' and seen['×'] == 'FEF1F5' and seen['－'] is None


def test_detail_rows_show_each_drawings_value_and_the_basis():
    detail = dict(preview_sheets(make_result()))[out.DETAIL_SHEET]
    row = detail[(detail['ケーブル番号'] == CABLE) & (detail['項目'] == '端末1 部品種別')].iloc[0]
    assert row['一覧表の値'] == 'R2-3.5' and row['判定'] == '○' and '製作図 ○ 一致' in row['判断根拠']
    assert FAB_NAME in row['参照した図面']
    color = detail[(detail['ケーブル番号'] == CABLE) & (detail['項目'] == '芯線 色')].iloc[0]
    assert color['判定'] == '×' and '(WH)' in color['判断根拠'] and SCH_NAME in color['参照した図面']


def test_wire_check_data_has_one_row_per_fab_connection():
    """結果のデータ `wires`（芯線照合。シートは削除したが照合の結果として残る）: 製作図の接続1本＝1行。"""
    wires = pd.DataFrame(make_result()['wires'])
    assert wires['線番接続ID'].tolist() == ['*1', '*2']
    assert wires['製作図の端2 PIN'].tolist() == ['A', 'B'] and wires['展開接続図の端+ PIN'].tolist() == ['A', 'B']
    assert wires['判定（色）'].tolist() == ['○', '×'] and wires['判定（PIN）'].tolist() == ['○', '○']


def test_schematic_sheet_lists_the_ends_of_every_wire():
    sch = dict(preview_sheets(make_result()))[out.SCHEMATIC_SHEET]
    assert len(sch) == 2
    row = sch.iloc[0]
    assert (row['図番'], row['ケーブル番号'], row['描き方'], row['ラベル']) == (SCH_NAME, CABLE, 'ellipse', '(BK)')
    assert (row['端-_種類'], row['端-_名前'], row['端-_ピン'], row['端-_領域']) == ('circle', 'TBR1B', '1', 'RACK')
    assert (row['端+_種類'], row['端+_名前'], row['端+_ピン']) == ('box', 'CN1', 'A')


def test_pattern_sheet_shows_pattern_resolution():
    sheets = dict(preview_sheets(make_result()))
    pat = sheets[out.PATTERN_SHEET]
    # 「図面種別」（パターンが指す図面）と「参照元図面種別」（パターンの書かれた場所）は別の列
    assert list(pat.columns) == ['図面種別', '参照元図面種別', 'パターン', '参照元の図番', '当たった図面', '件数', '備考']
    row = pat[(pat['パターン'] == 'EE****-534-07') & (pat['参照元の図番'] == LIST_NAME)].iloc[0]
    assert (row['図面種別'], row['参照元図面種別']) == ('製作図', '一覧表') and row['当たった図面'] == FAB_NAME and row['件数'] == 1
    assert ((pat['図面種別'] == '線番設定表') & (pat['参照元図面種別'] == '製作図の注記')).any() and (pat['当たった図面'] == WIRE_NAME).any()
    sch = pat[(pat['図面種別'] == '展開接続図') & (pat['参照元図面種別'] == '一覧表')].iloc[0]
    assert sch['当たった図面'] == SCH_NAME


# ---------------------------------------------------------------- 図面一覧・ケーブル記載図面

def test_index_sheet_lists_the_drawings_of_both_sets_with_kind_first_and_cable_counts_by_kind():
    """守るもの（ユーザー指示 2026-12-06）: 図面一覧は展開接続図のセット → ケーブル図のセットの順（それぞれ図番順）。「セット」欄は無く、「図面の種類」が先頭。
    ケーブル数は種類ごとの定義 — 展開接続図: 図面にあるユニークなケーブル番号の数／ケーブル製作図: 図面にある表の数（以前は抽出結果のケーブル番号の数で 0）／
    線番設定表・ケーブル一覧表: W No. 欄のユニークなケーブル番号の数。種類が決まらない図面は `その他`。
    並びは図面の種類ごと（展開接続図 → ケーブル一覧表 → 線番設定表 → ケーブル製作図 → その他）に図番の ABC 順（ユーザー指示 2026-12-06）。"""
    index = dict(preview_sheets(make_result()))[out.INDEX_SHEET]
    assert list(index.columns) == DI.INDEX_COLUMNS == ['図面の種類', '図番', 'タイトル', 'サブタイトル', 'ケーブル数', '備考']
    assert index['図番'].tolist() == [SCH_NAME, LIST_NAME, WIRE_NAME, FAB_NAME, 'EE0002-002-02A']            # 種類の順（展開接続図 → 一覧表 → 線番設定表 → 製作図 → その他）
    sch = index.iloc[0]
    assert (sch['図面の種類'], sch['タイトル'], sch['ケーブル数']) == ('展開接続図', 'ELECTRICAL SCHEMATIC DIAGRAM', 2)
    lst = index[index['図番'] == LIST_NAME].iloc[0]
    assert (lst['図面の種類'], lst['サブタイトル'], lst['ケーブル数']) == ('ケーブル一覧表', 'ケーブル一覧表', 1)
    assert [(k, n) for k, n in zip(index['図面の種類'], index['ケーブル数'])] == [
        ('展開接続図', 2), ('ケーブル一覧表', 1), ('線番設定表', 2), ('ケーブル製作図', 2), ('その他', 0)]
    assert index[index['図番'] == 'EE0002-002-02A'].iloc[0]['備考'] == '照合に使っていない'
    assert (index['備考'] == '').sum() == 4


def test_index_sheet_marks_drawings_without_text():
    result = make_result()
    by_name(result['drawings'], WIRE_NAME)['no_text'] = True
    index = dict(preview_sheets(result))[out.INDEX_SHEET]
    assert index[index['図番'] == WIRE_NAME].iloc[0]['備考'] == '文字が無い'


def test_cable_drawings_sheet_lists_the_drawings_that_carry_each_cable_and_its_fab_drawing_by_pattern():
    """守るもの: ケーブル記載図面は、ケーブルごとに 備考・展開接続図・ケーブル一覧表・線番設定表・ケーブル製作図の図番・4つの不備の欄を並べる。
    製作図にはケーブル番号が書かれないので、一覧表の製作図パターンが指す図面。ケーブル番号の昇順。"""
    sheets = dict(preview_sheets(make_result()))
    frame = sheets[out.CABLE_DRAWINGS_SHEET]
    assert list(frame.columns) == out.CABLE_DRAWINGS_COLUMNS == [
        'ケーブル番号', '備考', '展開接続図', 'ケーブル一覧表', '線番設定表', 'ケーブル製作図',
        '展開接続図不備', 'ケーブル一覧表不備', '線番設定表不備', 'ケーブル製作図不備']
    assert frame.values.tolist() == [
        [CABLE, f'備考{CABLE}', SCH_NAME, LIST_NAME, WIRE_NAME, FAB_NAME, '', '端末2 ユニット: 展開接続図 △ 近傍（ALS1 R1、33）', '',
         '芯線 色: 展開接続図 × 合わない: (WH)'],
        ['M70001', '備考M70001', SCH_NAME, '', '', '', '', '', '', ''],
        ['M99999', '備考M99999', '', '', WIRE_NAME, '', '', '', '', '']]


def test_index_sheet_is_sorted_by_kind_then_drawing_number_across_both_sets():
    """守るもの（ユーザー指示 2026-12-06）: 図面一覧は「図面の種類」ごとに図番の ABC 順。種類の順は 展開接続図 → ケーブル一覧表 → 線番設定表 → ケーブル製作図 → その他。
    セットは並びに関係しない（種類のない 405 と 393 の図面は、同じ「その他」の中で図番順）。複数の種類を持つ図面は最初の種類の位置に置く。"""
    from tests.unit.test_consistency import drawing
    def d(name, kinds, drawing_set='393'):
        return drawing(name, kinds=kinds, set=drawing_set)
    drawings = [d('EE9-005', ['ケーブル製作図']), d('EE9-001', []), d('EE9-004', ['線番設定表']), d('EE9-002', ['展開接続図'], '405'), d('EE9-000', [], '405'),
                d('EE9-009', ['ケーブル一覧表', '線番設定表']), d('EE9-003', ['ケーブル一覧表']), d('EE9-001A', ['展開接続図'], '405')]
    extracts = {'405': [extract(x['drawing_number'], []) for x in drawings if x['set'] == '405'],
                '393': [extract(x['drawing_number'], []) for x in drawings if x['set'] == '393']}
    result = {'drawings': drawings, 'extracts': extracts, 'unused': []}
    index = out.index_frame(result)
    assert index['図番'].tolist() == ['EE9-001A', 'EE9-002', 'EE9-003', 'EE9-009', 'EE9-004', 'EE9-005', 'EE9-000', 'EE9-001']


@pytest.mark.parametrize('drawing_set, title, subtitle, expect', [
    ('405', 'ELECTRICAL SCHEMATIC DIAGRAM', 'Ｉ／Ｆ ＢＯＸ ＦＡＮ ＡＬＡＲＭ', '展開接続図'),             # 展開接続図（照合に使っていなくても）
    ('405', 'ELECTRICAL SCHEMATIC DAGRAM', 'ＥＴＨＥＲＣＡＴ（Ｒ１）', '展開接続図'),                  # EE6892-405-17A の `DAGRAM` の誤記も
    ('405', 'ELECTRICAL SCHEMATIC DIAGRAM', 'ＭＯＤＵＬＥ Ｒ１ ＤＩＡＧＲＡＭ ＬＩＳＴ', 'その他'),      # 図面の一覧（`DIAGRAM LIST`）は展開接続図ではない。EE5207-405A
    ('405', '', '', 'その他'),
    ('393', 'ケーブル製作図', '', 'ケーブル製作図'),                                                  # 表が見つからない製作図（EE3298-568-01A）
    ('393', 'ケ－ブル製作図', '', 'ケーブル製作図'),                                                  # 長音が全角ハイフン（EE3298-574-02A）
    ('393', 'ラベル仕様書', '', 'その他'),
    ('393', 'ELECTRICAL SCHEMATIC DIAGRAM', '', 'その他'),                                            # セットが違えば当てはめない
])
def test_index_kind_of_a_drawing_without_a_read_kind_comes_from_its_title(drawing_set, title, subtitle, expect):
    """守るもの（ユーザー指摘 2026-12-06）: 照合に使っていない展開接続図（一覧表の接続図パターンが指さない 405）や、表が見つからない製作図は、読み取りの種類が付かず `その他` になっていた。
    図面一覧の「図面の種類」は、種類が付かなかった図面に限り、タイトルから決める（`ELECTRICAL SCHEMATIC`・`ケーブル製作図`。`DIAGRAM LIST` を含むものは展開接続図から除く）。"""
    drawing = {'drawing_number': 'EE0000-000-00A', 'set': drawing_set, 'kinds': [], 'list_rows': [], 'wire_rows': []}
    ext = {'drawing_number': 'EE0000-000-00A', 'title': title, 'subtitle': subtitle, 'cables': []}
    assert DI.index_cable_counts(drawing, ext)[0] == expect
    drawing['kinds'] = ['線番設定表']                                                                # 読み取りの種類が付いていれば、そちらが優先（タイトルは見ない）
    assert DI.index_cable_counts(drawing, ext)[0] == '線番設定表'


@pytest.mark.parametrize('kinds, title, subtitle, expect', [
    (['ケーブル製作図'], 'ケ－ブル製作図', '', {'タイトル': 'ケーブル製作図'}),                                   # 長音が全角ハイフン（NFKC で `-`）＝文字コードの違い
    (['ケーブル製作図'], 'ケーブル製作図', '', {}),
    (['展開接続図'], 'ELECTRICAL SCHEMATIC DAGRAM', 'ＥＴＨＥＲＣＡＴ（Ｒ１）', {'タイトル': 'ELECTRICAL SCHEMATIC DIAGRAM'}),
    (['展開接続図'], 'ＥＬＥＣＴＲＩＣＡＬ　ＳＣＨＥＭＡＴＩＣ　ＤＩＡＧＲＡＭ', '', {}),                       # 全角・半角の違いは誤記にしない
    (['展開接続図'], 'electrical schematic diagram', '', {'タイトル': 'ELECTRICAL SCHEMATIC DIAGRAM'}),     # 大文字小文字は文字コードが違う
    (['展開接続図'], 'SYSTEM INTERLOCK', '', {}),                                                            # 似ていない別の文言は誤記ではない
    (['ケーブル一覧表'], 'ＣＩＲＣＵＬＡＴＯＲ', 'ケ－ブル一覧表', {'サブタイトル': 'ケーブル一覧表'}),             # 一覧表のタイトルは自由。サブタイトルだけ決まっている
    (['線番設定表'], '線番設定表', '', {}),
    (['線番設定表'], '線番設定', '', {'タイトル': '線番設定表'}),
    (['その他'], 'ケ－ブル製作図', '', {}),                                                                  # 種類が決まらない図面は見ない
])
def test_index_misspellings_are_texts_that_differ_in_code_but_look_like_the_expected_wording(kinds, title, subtitle, expect):
    """守るもの（ユーザー指示 2026-12-06）: 図面一覧のタイトル・サブタイトルで、図面の種類ごとに決まった文言と文字コードが一致しないもの（`DAGRAM`・長音が全角ハイフン）は誤記。
    全角・半角の違いは除く（NFKC）。似ていない別の文言（`SYSTEM INTERLOCK`）は誤記にしない。"""
    assert DI.index_misspellings(kinds, title, subtitle) == expect


def test_index_sheet_marks_misspelled_title_and_subtitle_in_red_and_says_so_in_the_remark():
    """守るもの（ユーザー指示 2026-12-06）: 誤記のあるタイトル・サブタイトルのセルは赤字（背景なし）にし、備考に `タイトルの誤記（実際 → 正しい文言）` と書く
    （照合に使っていない・文字が無いなどの備考と並べる）。プレビューと Excel は同じ色（`sheet_colors()`）。誤記の無い行は変えない。"""
    result = make_result()
    result['extracts']['405'][0]['title'] = 'ELECTRICAL SCHEMATIC DAGRAM'
    for e in result['extracts']['393']:
        if e['drawing_number'] == LIST_NAME:
            e['subtitle'] = 'ケ－ブル一覧表'
    index = dict(preview_sheets(result))[out.INDEX_SHEET]
    sch = index[index['図番'] == SCH_NAME].iloc[0]
    lst = index[index['図番'] == LIST_NAME].iloc[0]
    assert sch['備考'] == 'タイトルの誤記（ELECTRICAL SCHEMATIC DAGRAM → ELECTRICAL SCHEMATIC DIAGRAM）'
    assert lst['備考'] == 'サブタイトルの誤記（ケ－ブル一覧表 → ケーブル一覧表）'
    assert (index['備考'] != '').sum() == 3                                            # 誤記の2行と、照合に使っていない図面1行
    colors = out.sheet_colors(out.INDEX_SHEET, index)
    assert colors == {(list(index['図番']).index(SCH_NAME), 'タイトル'): out.RED_TEXT, (list(index['図番']).index(LIST_NAME), 'サブタイトル'): out.RED_TEXT}
    ws = openpyxl.load_workbook(io.BytesIO(build_workbook(result)))[out.INDEX_SHEET]
    for (i, column), (background, font) in colors.items():
        cell = ws.cell(row=i + 2, column=list(index.columns).index(column) + 1)
        assert background is None and not cell.fill.fill_type and cell.font.color.rgb[-6:] == font[1:]
    from view.preview_layout import style_frame
    html = style_frame(index, colors).to_html()                                       # プレビューも赤字（背景なし）
    assert 'color: #FF0000' in html and 'background-color' not in html and html.count('_col2') + html.count('_col3') >= 2


def test_index_cable_count_per_kind_unique_w_no_fab_tables_other_and_several_kinds():
    """守るもの（ユーザー指示 2026-12-06）: 線番設定表・ケーブル一覧表のケーブル数は W No. 欄のユニークなケーブル番号の数（同じ番号の複数行は1つ。`CABLE_BODY` に合わない `X03110` は数えない）。
    製作図は表の数。種類なしは `その他`（抽出結果のユニークな番号の数）。複数の種類を持つ図面は、種類ごとに改行で並べる。"""
    ext = extract('EE0001-001-01A', ['M10001', 'M10002', 'M10003'])
    rows = [{'ケーブル番号': c} for c in ('M10001', 'M10001', 'M10002', 'X03110')]
    assert DI.index_cable_counts({'kinds': ['ケーブル一覧表'], 'list_rows': rows, 'wire_rows': []}, ext) == ('ケーブル一覧表', 2)
    assert DI.index_cable_counts({'kinds': ['線番設定表'], 'list_rows': [], 'wire_rows': rows}, ext) == ('線番設定表', 2)
    assert DI.index_cable_counts({'kinds': ['ケーブル製作図'], 'fab_tables': 3, 'list_rows': [], 'wire_rows': []}, ext) == ('ケーブル製作図', 3)
    assert DI.index_cable_counts({'kinds': ['展開接続図'], 'list_rows': [], 'wire_rows': []}, ext) == ('展開接続図', 3)
    assert DI.index_cable_counts({'kinds': [], 'list_rows': [], 'wire_rows': []}, ext) == ('その他', 3)
    both = {'kinds': ['ケーブル一覧表', '線番設定表'], 'list_rows': rows, 'wire_rows': rows[:1]}
    assert DI.index_cable_counts(both, ext) == ('ケーブル一覧表\n線番設定表', '2\n1')


def test_cable_drawings_status_is_decided_by_which_kinds_of_drawings_exist():
    """守るもの: 行の区分。4つすべて＝all／展開接続図だけ＝405only／展開接続図とほかのどれか＝with405／展開接続図が無くほかのどれか＝no405。"""
    rows = CD.cable_drawing_rows(make_result())
    assert [(r['cable'], r['status']) for r in rows] == [(CABLE, 'all'), ('M70001', '405only'), ('M99999', 'no405')]
    result = make_result()
    result['extracts']['393'][3]['cables'] = []                      # 一覧表にケーブルが無ければ、製作図も一覧表経由で出なくなる
    by_name(result['drawings'], LIST_NAME)['list_rows'] = []
    assert [r['status'] for r in CD.cable_drawing_rows(result)] == ['with405', '405only', 'no405']


def test_cable_drawings_cells_are_colored_by_row_status_in_the_workbook():
    """守るもの: Excel のケーブル記載図面のセル色。緑＝すべて揃う／ピンク＝展開接続図だけ／黄＝揃っていない（展開接続図とほかの図面のどれか〈2026-12-06 に青から黄へ。
    実データの68行は線番設定表だけが無い〉・展開接続図が無くほかの図面）。**色が付くのはケーブル番号のセルだけ**（ユーザー決定 2026-12-06。図番の4列は色なし）。備考は色なし。
    不備の欄は載せた記号のうち最も重いものの色（△ 黄・× ピンク。照合明細と同じ）で、空は色なし。"""
    result = make_result()
    ws = openpyxl.load_workbook(io.BytesIO(build_workbook(result)))[out.CABLE_DRAWINGS_SHEET]
    fills = lambda r: [c.fill.fgColor.rgb[-6:] if c.fill.fill_type else None for c in ws[r]]   # noqa: E731
    # 列: ケーブル番号・備考・展開接続図・一覧表・線番設定表・製作図・不備4（展開接続図・一覧表・線番設定表・製作図）
    assert fills(2) == ['EAF7EC', None, None, None, None, None, None, 'FFF6D5', None, 'FEF1F5']             # 図番の列は色なし（ケーブル番号のセルだけ区分の色）
    assert fills(3) == ['FEF1F5', None, None, None, None, None, None, None, None, None]
    assert fills(4) == ['FFF6D5', None, None, None, None, None, None, None, None, None]
    assert ws['H2'].alignment.wrap_text and ws.freeze_panes == 'B2'
    # 黄: 展開接続図と、存在しているほかの図面（線番設定表だけ。揃っていない）。色はケーブル番号のセルだけ
    result['extracts']['393'][3]['cables'] = []
    by_name(result['drawings'], LIST_NAME)['list_rows'] = []
    ws = openpyxl.load_workbook(io.BytesIO(build_workbook(result)))[out.CABLE_DRAWINGS_SHEET]
    assert [r['status'] for r in CD.cable_drawing_rows(result)][0] == 'with405'
    assert [c.fill.fgColor.rgb[-6:] if c.fill.fill_type else None for c in ws[2]][:6] == ['FFF6D5', None, None, None, None, None]


def test_defect_columns_hold_only_comparisons_that_are_not_ok_and_split_by_item():
    """守るもの（ユーザー決定 2026-12-06）: 不備の欄は、照合明細の比較（`comparisons`）のうち記号が × ・？・△ のものを1行ずつ `項目: 図面の種別 記号 根拠` にして、
    項目で決まる欄に入れる。○・－・比較の無いセルは載せない。根拠の文字列を `／` で分けず比較の構造から作るので、同じ明細に ○ と × があれば × だけ載る。
    図面の対応の `一覧表`・`製作図` はどの欄にも入らない。"""
    result = make_result()
    d = {r['項目']: r for r in result['details'] if r['ケーブル番号'] == CABLE}
    assert [(c[0], c[1]) for c in d['端末2 ユニット']['comparisons']] == [('線番設定表', '○'), ('展開接続図', '△')]   # ○ と △ が混ざる明細
    assert [c[1] for c in d['端末1 部品種別']['comparisons']] == ['○']                    # ○ だけ → 載らない
    defects = CD.cable_defects(result)[CABLE]
    assert set(defects) == {'ケーブル一覧表不備', 'ケーブル製作図不備'}
    text, symbol = defects['ケーブル一覧表不備']
    assert symbol == '△' and text == '端末2 ユニット: 展開接続図 △ 近傍（ALS1 R1、33）'          # ○ の線番設定表の比較は載らない
    assert defects['ケーブル製作図不備'] == ('芯線 色: 展開接続図 × 合わない: (WH)', '×')
    # 一覧表に無いケーブル（一覧表の図番が空。一覧表 × と － だけ）は不備の欄が空
    assert 'M99999' not in CD.cable_defects(result)


def test_every_item_goes_to_exactly_one_defect_column_except_list_and_fab_correspondence():
    """守るもの: 全項目の照合明細の項目名（`項目`）の行き先。展開接続図 → 展開接続図不備／端末*・ケーブル * → ケーブル一覧表不備／線番設定表 * → 線番設定表不備／
    芯線 * → ケーブル製作図不備／一覧表・製作図 → どこにも入らない（項目名の間の空白に注意: `線番設定表 図面の特定` と、一覧表に無いケーブルの `線番設定表`）。"""
    labels = {r['項目'] for r in make_result()['details']}
    got = {label: CD.defect_column(label) for label in labels}
    assert got['展開接続図'] == '展開接続図不備'
    assert got['端末1 ユニット'] == got['端末2 機器符号'] == got['ケーブル 芯数'] == 'ケーブル一覧表不備'
    assert got['線番設定表 図面の特定'] == got['線番設定表 記載'] == got['線番設定表 注記の製作図'] == '線番設定表不備'
    assert got['芯線 色'] == got['芯線 PIN'] == 'ケーブル製作図不備'
    assert got['一覧表'] is None and got['製作図'] is None and got['線番設定表'] is None
    assert {v for v in got.values()} == {None, *CD.DEFECT_COLUMNS}


def test_defects_of_a_cable_with_several_list_rows_start_with_the_list_drawing_and_row():
    """守るもの: 一覧表の行が2つ以上あるケーブル（M39012 など）は、各行の頭に `図番 行n ` を付けて、どの行の不備か分かるようにする。1行だけなら付けない。"""
    result = make_result()
    result['details'] += [dict(r, 一覧表の行=2) for r in result['details'] if r['ケーブル番号'] == CABLE and r['項目'] == '芯線 色']   # 同じケーブルの2行目
    defects = CD.cable_defects(result)[CABLE]['ケーブル製作図不備'][0].split('\n')
    assert defects == [f'{LIST_NAME} 行1 芯線 色: 展開接続図 × 合わない: (WH)', f'{LIST_NAME} 行2 芯線 色: 展開接続図 × 合わない: (WH)']


def test_remark_column_joins_the_distinct_remarks_of_the_extracts_in_order():
    """守るもの: 備考は、抽出結果の備考を展開接続図のセット → ケーブル図のセットの順に、重複を除いて改行でつなぐ（色なし）。"""
    result = make_result()
    result['extracts']['393'][2]['cables'][0]['remark'] = '別の備考'            # 線番設定表の CABLE
    assert CD.cable_remarks(result)[CABLE] == f'備考{CABLE}\n別の備考'
    assert [r['remark'] for r in CD.cable_drawing_rows(result)] == [f'備考{CABLE}\n別の備考', '備考M70001', '備考M99999']


# ---------------------------------------------------------------- 形の保証

def test_empty_result_still_builds_all_sheets():
    result = with_extracts(check_consistency([]), {'405': [], '393': []})
    book = pd.read_excel(io.BytesIO(build_workbook(result)), sheet_name=None)
    assert list(book) == FIXED_SHEET_NAMES


def test_every_preview_sheet_converts_to_arrow():
    """守るもの: 画面の表（st.dataframe）は Arrow に変換される。数値と空文字が混ざる列は変換に失敗して警告が出る
    （Summary の件数列、線番設定表にだけあるケーブルを含む照合明細の「一覧表の行」列）。"""
    import pyarrow as pa
    for name, frame in preview_sheets(make_result()):
        pa.Table.from_pandas(frame, preserve_index=False)   # 失敗したら例外


def test_blank_cells_stay_blank_in_excel_and_numbers_stay_numbers():
    result = make_result()
    book = pd.read_excel(io.BytesIO(build_workbook(result)), sheet_name=None, keep_default_na=False)
    summary = book['Summary'].set_index('項目')
    assert summary.loc['図面: 全体', '件数'] == 5 and summary.loc['図面: 全体', '○'] == ''
    detail = book[out.DETAIL_SHEET]
    orphan = detail[detail['ケーブル番号'] == 'M99999']
    assert orphan['一覧表の行'].tolist() == [''] * len(orphan) and len(orphan) == len(ITEM_COLUMNS)
    assert detail[detail['ケーブル番号'] == CABLE]['一覧表の行'].tolist()[0] == 1


@pytest.mark.parametrize('item', ITEMS)
def test_every_item_has_a_summary_row(item):
    col = f'{item[0]}｜{item[1]}'
    assert col in ITEM_COLUMNS and col in summary_frame(make_result())['項目'].tolist()


def test_legend_sheet_explains_every_symbol_item_and_basis_word():
    """守るもの: 「記号の説明」は Summary の次（末尾）にあり、全記号・全項目・全根拠語（`checks/items.py` の `B_*`）の説明を載せる（項目や語を足したときの漏れを検出する）。"""
    sheets = dict(preview_sheets(make_result()))
    assert list(sheets)[-2:] == ['Summary', '記号の説明']
    frame = sheets['記号の説明']
    assert list(frame.columns) == ['区分', '項目', '記号・語', '意味・条件', 'Excel のセル色', 'viewer の文字色']
    symbols = frame[(frame['区分'] == '記号') & frame['記号・語'].isin(SYMBOLS)]
    assert symbols['記号・語'].tolist() == SYMBOLS
    # viewer の色は Excel のセル色に対応（○緑・△黄・×赤・？青・－紫）
    assert dict(zip(symbols['記号・語'], symbols['viewer の文字色'])) == {'○': '緑', '△': '黄', '×': '赤', '？': '青', '－': '紫'}
    assert set(frame[frame['区分'] == '項目の判定']['項目']) == set(ITEM_COLUMNS)
    words = set(frame[frame['区分'] == '判断根拠の語']['記号・語'])
    assert words == {getattr(ITEMS_MODULE, n) for n in dir(ITEMS_MODULE) if n.startswith('B_') and isinstance(getattr(ITEMS_MODULE, n), str)}
    rules = frame[frame['区分'] == '項目の判定']
    assert rules['意味・条件'].str.len().gt(0).all()
    # Excel のセル色（記号の列）が書かれている
    book = openpyxl.load_workbook(io.BytesIO(build_workbook(make_result())))
    ws = book['記号の説明']
    assert ws['C2'].value == '○' and ws['C2'].fill.fgColor.rgb.endswith('EAF7EC')


def test_relation_sheet_lists_related_drawings_per_schematic_after_the_index_sheet():
    """守るもの: 「図面の関係」は図面一覧の次。アップロードした展開接続図（405。図番順）ごとに、一覧表・線番設定表・製作図の図番を並べる
    （接続図パターンが当たった展開接続図 → その一覧表の行の製作図 → 注記の線番設定表。関連が無ければ空欄）。"""
    sheets = dict(preview_sheets(make_result()))
    names = list(sheets)
    assert names[names.index('図面一覧') + 1] == '図面の関係'
    frame = sheets['図面の関係']
    assert list(frame.columns) == ['展開接続図', 'ケーブル一覧表', '線番設定表', 'ケーブル製作図']
    assert frame['展開接続図'].tolist() == sorted(frame['展開接続図'])
    row = frame[frame['展開接続図'] == SCH_NAME].iloc[0]
    assert row['ケーブル一覧表'] == LIST_NAME


# ---------------------------------------------------------------- 複数データは改行・上詰め・列幅・色（2026-12-06）

@pytest.mark.parametrize('text, expected', [
    ('LSSET,LSOP | OSSPD,CATHODE UP', 'LSSET,LSOP\nOSSPD,CATHODE UP'),        # ` | ` があれば組ごと。組の中の `,` はそのまま
    ('CM12,CM13', 'CM12\nCM13'),                                             # ` | ` が無ければ `,` で分ける
    ('CNLOCK、CNOSUP、CNOSSPD', 'CNLOCK\nCNOSUP\nCNOSSPD'),
    ('(BU)／(WH)／(BN)', '(BU)\n(WH)\n(BN)'),
    ('A（EE1 表1 行11） ／ B（EE1 表1 行12）', 'A（EE1 表1 行11）\nB（EE1 表1 行12）'),
    ('SG/SH を除いて一致（3本、SG/SH を除くと 2本）', 'SG/SH を除いて一致（3本、SG/SH を除くと 2本）'),   # 括弧の中は文の一部
    ('1,1 | 1', '1,1\n1'), ('単独', '単独'), ('', ''), (None, ''),
    ('線番設定表 *1,*2,*3', '線番設定表 *1,*2,*3'), ('製作図 *1,*2', '製作図 *1,*2'),                 # ラベルの後ろに並ぶ値は分けない
    ('、、、、、', ''), ('   ', ''), ('2/2、、1/1', '2/2\n1/1'), ('1/1、2/2、SG、', '1/1\n2/2\nSG'),    # 区切りだけの値は空、空の項目は捨てる
])
def test_split_values_puts_each_datum_on_its_own_line_outside_parentheses(text, expected):
    """守るもの（ユーザー指示 2026-12-06）: 複数データは `、`・` | `・`,`・`／` で並べず改行する。` | ` がある値は組ごとに改行し組の中の `,` は残す。括弧の中は分けない。"""
    assert out.split_values(text) == expected


def test_multi_value_cells_are_newline_separated_on_every_sheet_that_has_them():
    """守るもの: 全シートの複数データは改行（`、`・` | `・`,` で並べない）。図面一覧・図面の関係・ケーブル記載図面・照合明細・図番パターン照合・
    ケーブル一覧表・線番設定表・展開接続図・製作図の接続表。判断根拠は比較ごと。図面のタイトルの `／` のような文字そのものは分けない。"""
    result = make_result()
    by_name(result['drawings'], LIST_NAME)['list_rows'][0].update({'端末1_機器符号': 'CNA,CNB | CNC', 'ケーブル種類': 'X | Y', 'サイズ': '1,2'})
    by_name(result['drawings'], WIRE_NAME)['wire_rows'][0]['ケーブル番号'] = f'{CABLE} | M11111'
    by_name(result['drawings'], SCH_NAME)['schematic']['occurrences'][0]['wires'][0]['labels'] = ['(BK)', '200A']
    by_name(result['drawings'], FAB_NAME)['fab_notes'] = ['-634-07', '-634-08']
    result['extracts']['405'][0]['title'] = 'A／B'
    sheets = dict(preview_sheets(result))
    lst = sheets[out.LIST_SHEET].iloc[0]
    assert lst['端末1_機器符号'] == 'CNA,CNB\nCNC' and lst['ケーブル種類'] == 'X\nY' and lst['サイズ'] == '1,2'      # サイズは触らない
    assert sheets[out.WIRE_SHEET].iloc[0]['ケーブル番号'] == f'{CABLE}\nM11111'
    assert sheets[out.SCHEMATIC_SHEET].iloc[0]['ラベル'] == '(BK)\n200A'
    assert sheets[out.CONN_SHEET].iloc[0]['注記の線番設定表パターン'] == '-634-07\n-634-08'
    assert sheets[out.INDEX_SHEET].iloc[0]['タイトル'] == 'A／B'
    detail = sheets[out.DETAIL_SHEET]
    row = detail[(detail['ケーブル番号'] == CABLE) & (detail['項目'] == '端末2 ユニット')].iloc[0]
    assert row['判断根拠'] == '線番設定表 ○ 一致（EE3298-634-07E 表1 行1 ALS1）\n展開接続図 △ 近傍（ALS1 R1、33）'     # 比較ごとに1行。文の中の `、` は分けない
    assert out.split_values('(-405-08) XRLS2 ／ (-405-08) XRLS1', groups=(), items=(' ／ ',)) == '(-405-08) XRLS2\n(-405-08) XRLS1'


def test_detail_value_columns_and_referenced_drawings_are_split_into_lines():
    result = make_result()
    d = next(r for r in result['details'] if r['ケーブル番号'] == CABLE and r['項目'] == '端末1 機器符号')
    d.update({'一覧表の値': 'CNLOCK | CNOSUP', '製作図の値': '1/13、2/14', '展開接続図の値': '(BU)／(WH)', '線番設定表の値': 'CM12,CM13', '参照した図面': 'EE1-1、EE2-2'})
    detail = dict(preview_sheets(result))[out.DETAIL_SHEET]
    row = detail[(detail['ケーブル番号'] == CABLE) & (detail['項目'] == '端末1 機器符号')].iloc[0]
    assert (row['一覧表の値'], row['製作図の値'], row['展開接続図の値'], row['線番設定表の値'], row['参照した図面']) == (
        'CNLOCK\nCNOSUP', '1/13\n2/14', '(BU)\n(WH)', 'CM12\nCM13', 'EE1-1\nEE2-2')


def test_cable_drawings_cells_with_several_drawing_numbers_are_newline_separated():
    result = make_result()
    rows = CD.cable_drawing_rows(result)
    rows[0]['drawings'][out.KIND_FAB] = ['EE3298-539-02C', 'EE3298-574-67A']
    frame = out.cable_drawings_frame(result, rows)
    assert frame.iloc[0]['ケーブル製作図'] == 'EE3298-539-02C\nEE3298-574-67A'


def test_workbook_cells_are_top_aligned_and_multi_line_cells_wrap_and_drawing_columns_fit_one_drawing_number():
    """守るもの（ユーザー指示 2026-12-06）: Excel のデータセルは上詰め、改行を含むセルと不備の欄は折り返し。列幅は見出しと最長の行の幅（図番は14文字＋2。
    1セルに図番が何件あっても広がらない）。見出しは今のまま中央。"""
    result = make_result()
    by_name(result['drawings'], LIST_NAME)['list_rows'][0]['端末1_機器符号'] = 'CNA,CNB | CNC'
    cable_rows = CD.cable_drawing_rows(result)
    cable_rows[0]['drawings'][out.KIND_FAB] = ['EE3298-539-02C', 'EE3298-574-67A', 'EE3298-578-04D']
    monkey = out.cable_drawing_rows
    out.cable_drawing_rows = lambda r: cable_rows
    try:
        book = openpyxl.load_workbook(io.BytesIO(build_workbook(result)))
    finally:
        out.cable_drawing_rows = monkey
    for ws in book.worksheets:
        assert ws['A1'].alignment.horizontal == 'center' and ws['A1'].alignment.vertical == 'center', ws.title           # 見出し
        for row in ws.iter_rows(min_row=2, max_row=min(ws.max_row, 6)):
            assert all(c.alignment.vertical == 'top' for c in row), ws.title
    ws = book[out.CABLE_DRAWINGS_SHEET]
    header = [c.value for c in ws[1]]
    fab = header.index('ケーブル製作図')
    assert ws.cell(row=2, column=fab + 1).value.count('\n') == 2 and ws.cell(row=2, column=fab + 1).alignment.wrap_text
    assert round(_column_width(ws, fab + 1)) in (16, 17)                                           # 図番1つ分（3件並んでも広がらない。xlsxwriter は幅に約 0.7 足して書く）
    assert ws.cell(row=2, column=header.index('ケーブル一覧表不備') + 1).alignment.wrap_text
    lst = book[out.LIST_SHEET]
    col = [c.value for c in lst[1]].index('端末1_機器符号') + 1
    assert lst.cell(row=2, column=col).value == 'CNA,CNB\nCNC' and lst.cell(row=2, column=col).alignment.wrap_text
    assert lst.cell(row=2, column=1).alignment.wrap_text is not True                                # 改行の無いセルは折り返さない


def _column_width(ws, index):
    """openpyxl は同じ幅の隣り合う列を1つの範囲（min〜max）にまとめて持つ。"""
    return next(d.width for d in ws.column_dimensions.values() if d.min <= index <= d.max)


def test_text_lines_width_uses_the_longest_line():
    assert out.text_lines_width('EE3298-539-02C\nEE3298-574-67A') == 14
    assert out.text_lines_width('あいう\nabc') == 6 and out.text_lines_width(None) == 0
    assert out.column_width('図番', ['EE3298-539-02C\nEE3298-574-67A']) == 16 and out.column_width('x' * 100, []) == out.MAX_COLUMN_WIDTH


def test_preview_and_workbook_use_the_same_colors():
    """守るもの（ユーザー指示 2026-12-06）: プレビューも Excel と同じ色。色の定義は `sheet_colors()` の1つで、Excel の塗りと一致する
    （照合明細は判定の行色、ケーブル記載図面は区分・不備の色、記号の説明は記号と viewer の色。ほかのシートは色なし）。"""
    result = make_result()
    book = openpyxl.load_workbook(io.BytesIO(build_workbook(result)))
    total = 0
    for name, frame, cable_rows in out.sheet_plan(result):
        colors = out.sheet_colors(name, frame, cable_rows)
        total += len(colors)
        ws = book[name]
        for i in range(len(frame)):
            for j, column in enumerate(frame.columns):
                cell = ws.cell(row=i + 2, column=j + 1)
                got = (cell.fill.fgColor.rgb[-6:].upper(), cell.font.color.rgb[-6:].upper()) if cell.fill.fill_type else None
                want = colors.get((i, column))
                expected = (want[0][1:].upper(), want[1][1:].upper()) if want else None
                assert got == expected, (name, i, column)
    assert total > 0
    detail = dict(preview_sheets(result))[out.DETAIL_SHEET]
    detail_colors = out.sheet_colors(out.DETAIL_SHEET, detail)
    assert {detail_colors[(i, '判定')] for i, s in enumerate(detail['判定']) if s == '×'} == {out.SYMBOL_COLORS['×']}
    assert not any(detail.iloc[i]['判定'] == '－' for i, _ in detail_colors)                       # － は色なし
    assert out.sheet_colors(out.SUMMARY_SHEET, summary_frame(result)) == {}
