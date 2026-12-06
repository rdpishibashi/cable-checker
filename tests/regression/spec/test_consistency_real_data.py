"""整合性チェック（393）の実データ期待値: ケーブル製作図セット（ME25-7103-0 Cu R1chamber の 393）106件。

固定日: 2026-11-18。値は、移植した読み取りを実現性検討の試作（docs/feasibility/*/run_all.py）と
同じ106件で突き合わせて**差0**を確認したうえで、実測して固定した。

このテストが守るもの: 3種類の読み取り（一覧表・線番設定表・製作図）と照合 0〜7 が、実データで
実現性検討の実測と同じ件数になること。
  - 一覧表 12枚・134行・ケーブル番号120種（試作の Excel も 120 種。試作 README の「121種」は誤記）
  - 線番設定表 17枚・403行・133種。注記の製作図パターンは17枚すべてで1件に当たる
  - 製作図（線番/PIN の表がある）72枚・接続457件（端が3つ: 6件）。
    実現性検討 README の「71枚」は、DWG から変換した6件を足す前の数え方
  - 製作図の注記の線番設定表パターン 18件、うち17件が図面1件に当たる（`-678-04` は0件）。文字の無い図面は無い
  - 代表例: M65206（一覧表 EE6892-365-61C）→ 製作図 EE3298-534-07D → 線番設定表 EE3298-634-07E。#7 は `*1,*2` と線番1・2 で OK
  - 537-85C の見出しが逆の表は、製作図の接続表の明細に図面どおり出る（読み取りは図面のとおり）
照合の結果の分布は、読み取りの件数と違い「一覧表と図面の書き方の差」を含む（#2 は一覧表の部品種別・ケーブル種類が
図面に文字どおりには無い、#6 は一覧表がケーブル単位・線番設定表が電線単位で粒度が違う。どちらも各 README に記録済み）。
分布が変わったら、変更の意図を確かめてから更新する。

データはフォルダを集合として直接参照する（sample-dxf/README.md 規則4）。EE3298-637-02E は文字の読める変換版。`uploaded` フィクスチャは1分近くかかる。
経緯は `docs/VERSION_HISTORY.md`（2026-11-18・2026-11-19・2026-11-21 のエントリ）。
"""
import glob
import io
import re
import os

import pandas as pd
import pytest

from model import consistency
from model.checks.items import ITEM_COLUMNS
from model.consistency import run_check
from model.symbols import SYMBOLS
from model.drawing_analysis import analyze_drawing
from model.patterns import pattern_resolutions
from model import cable_drawings as CD
from model.consistency_output import build_workbook, preview_sheets, sheet_colors
from model.legend import legend_rows

LEGEND_ROWS = len(legend_rows())   # 記号の説明は結果に依らない固定の表（行数は内容に追従）

pytestmark = pytest.mark.slow

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
DATA_DIR = os.path.join(PROJECT, 'sample-dxf', 'dataset', 'ME25-7103-0_Cu_R1chamber', '393_ケーブル')
DATA_405_DIR = os.path.join(PROJECT, 'sample-dxf', 'dataset', 'ME25-7103-0_Cu_R1chamber', '405_展開図')

# 項目ごとの記号の件数 (○, △, ×, ？, －)。全 228 行＝一覧表の行134＋一覧表に無いケーブル94
# （一覧表の行以外は、一覧表が × で、ほかの項目は －）。部品種別・ケーブル種類の × が多いのは、一覧表の値が図面に文字どおりには
# 無いため（BOM 化・汎用図面の「一覧表参照」）。分布が変わったら、旧版との行ごとの比較で変化が意図した箇所だけと確かめてから更新する
# （変更の経緯は docs/VERSION_HISTORY.md）。2026-12-06: 製作図の注記に線番設定表が無い7行（M06004・M06006・M39012・M39047・M39048・M39056・M39059）が
# W No. 列で特定した線番設定表を使うようになり、線番設定表の △ が 7 件、端末の機器符号・ユニット・芯数が変わった（ユーザー決定。× が増えてよい）。
# 同日、細長いコネクタ枠の上限を 350 → 400 にして（EE6889-635-01A の CND1・CNSEN4 は長さ 386）、4図面6つの枠が端末として読めるようになり、
# M39021・M39022・M39052・M65250 の端末・PIN が ？ から ○ または × に変わった（ユーザー決定。新たな × も承知）。
# さらに同日、目視確認の指摘で ①端子の円の縁で芯線のたどりを止める（M65217〜M65219 の OUTPUT が読めて ○）②近傍に自分のユニット名があれば △（M39011 の BH34 ほか）
# ③ユニット名の括弧の語が食い違えば ×（M65214）④近くに同じ文字は △（15 → 11 セル）。変わる15行はコメントではなくテストの docstring に書いた。
# さらに同日、①コネクタ名の読み取り（積まれた枠の名前を採らない・名前が無ければ反対側の同じ高さの文字。EE6892-610-01B の8ケーブル）②近くの文字（接続先＋Module No. の前方一致 ？→△・
# ユニット × → △）③一部だけ当たった製作図パターン（M65219）④製作図に同じ機器符号があれば展開接続図の × を △ に変えた（ユーザー決定。記号が変わったのは 34 セル。
# 変わったセルの一覧は docs/VERSION_HISTORY.md）。
EXPECTED_DISTRIBUTION = {
    '図面の対応｜一覧表': (134, 0, 94, 0, 0),
    '図面の対応｜製作図': (133, 0, 1, 0, 94),
    '図面の対応｜線番設定表': (38, 7, 2, 0, 181),
    '図面の対応｜展開接続図': (119, 0, 15, 0, 94),
    '端末1｜ユニット': (49, 47, 16, 5, 111),
    '端末1｜モジュール': (10, 3, 0, 2, 213),
    '端末1｜機器符号': (109, 5, 9, 6, 99),
    '端末1｜部品種別': (33, 0, 101, 0, 94),
    '端末2｜ユニット': (53, 28, 16, 7, 124),
    '端末2｜モジュール': (8, 2, 0, 4, 214),
    '端末2｜機器符号': (88, 5, 9, 11, 115),
    '端末2｜部品種別': (37, 0, 85, 0, 106),
    'ケーブル｜種類': (35, 0, 94, 0, 99),
    'ケーブル｜サイズ': (69, 0, 1, 0, 158),
    'ケーブル｜芯数': (48, 9, 45, 0, 126),
    '芯線｜線番': (51, 0, 6, 0, 171),
    '芯線｜PIN': (61, 1, 23, 0, 143),
    '芯線｜色': (1, 0, 2, 0, 225),
}

M65206_ROW = {
    '図面の対応｜一覧表': '○', '図面の対応｜製作図': '○', '図面の対応｜線番設定表': '○', '図面の対応｜展開接続図': '○',
    '端末1｜ユニット': '○', '端末1｜モジュール': '－', '端末1｜機器符号': '○', '端末1｜部品種別': '○',
    '端末2｜ユニット': '△', '端末2｜モジュール': '○', '端末2｜機器符号': '○', '端末2｜部品種別': '○',
    'ケーブル｜種類': '○', 'ケーブル｜サイズ': '－', 'ケーブル｜芯数': '－', '芯線｜線番': '○', '芯線｜PIN': '○', '芯線｜色': '×',
}


@pytest.fixture(scope='module')
def drawings():
    files = sorted(glob.glob(os.path.join(DATA_DIR, '*.dxf')))
    assert len(files) == 106
    return [analyze_drawing(f, os.path.basename(f)[:-4]) for f in files]


@pytest.fixture(scope='module')
def result():
    """393（106件）と 405（23件）を別のセットとしてアップロードしたときの結果（`run_check()`。抽出・2段の読み取り・照合・比較）。"""
    def items(folder):
        return [(os.path.basename(p), open(p, 'rb').read()) for p in sorted(glob.glob(os.path.join(folder, '*.dxf')))]
    items_405, items_393 = items(DATA_405_DIR), items(DATA_DIR)
    assert (len(items_405), len(items_393)) == (23, 106)
    result, errors = run_check(items_405, items_393)
    assert errors == []
    return result


@pytest.fixture(scope='module')
def uploaded(result):
    return result['drawings']


def by_name(drawings, name):
    return next(d for d in drawings if d['drawing_number'] == name)


def test_list_tables(drawings):
    lists = [d for d in drawings if d['list_rows']]
    assert len(lists) == 12
    assert sum(len(d['list_rows']) for d in lists) == 134
    assert len({r['ケーブル番号'] for d in lists for r in d['list_rows']}) == 120


def test_wire_number_tables(drawings):
    wires = [d for d in drawings if d['wire_rows']]
    assert len(wires) == 17 and all(d['wire_notes'] for d in wires)
    assert sum(len(d['wire_rows']) for d in wires) == 403
    cables = {c for d in wires for r in d['wire_rows'] for c in r['ケーブル番号'].split(' | ') if c}
    assert len(cables) == 133


def test_fab_drawings_and_connections(drawings):
    fabs = [d for d in drawings if 'ケーブル製作図' in d['kinds']]
    assert len(fabs) == 72
    conns = [c for d in fabs for c in d['fab_conns']]
    assert len(conns) == 457 and sum(c['端の数'] > 2 for c in conns) == 6     # 457 = 456 + EE3298-556-51A の GND-D（表の辺から 0.32 離れた電線）


def test_reversed_header_table_is_read_as_drawn(drawings):
    """537-85C は見出しが逆の表。読み取りは図面のとおり（線番とPINを入れ替えない）。右の表は線番の列が2行・PIN No. の列が3行で、
    2026-11-23 から1つの表として読む（行数の違う列もまとめる）ので、端1 は線番 `1`・PIN No. `X0100` の両方を持つ（以前は PIN No. が空）。
    照合は、同じ端のどちらかが芯線のピンに合えば一致（M06006 の PIN は ○）。"""
    d = next(d for d in drawings if d['drawing_number'].endswith('-537-85C'))
    first = d['fab_conns'][0]
    assert (first['端1_線番'], first['端1_PIN No.'], first['端2_線番'], first['端2_PIN No.']) == ('1', 'X0100', 'X0100', '2')


def test_note_patterns_resolve_as_in_the_feasibility_study(drawings):
    notes = [p for d in drawings for p in d['fab_notes']]
    assert len(notes) == 18
    res = pattern_resolutions(drawings)
    assert sorted(r['件数'] for r in res if (r['図面種別'], r['参照元図面種別']) == ('線番設定表', '製作図の注記')) == [0] + [1] * 17
    assert [r['パターン'] for r in res if (r['図面種別'], r['参照元図面種別']) == ('線番設定表', '製作図の注記') and r['件数'] == 0] == ['-678-04']
    assert all(r['件数'] == 1 for r in res if (r['図面種別'], r['参照元図面種別']) == ('製作図', '線番設定表の注記'))   # 17枚すべて1件
    assert {(r['図面種別'], r['参照元図面種別']) for r in res} == {
        ('製作図', '一覧表'), ('展開接続図', '一覧表'), ('線番設定表', '製作図の注記'), ('製作図', '線番設定表の注記')}   # 2段目の前なので図中の参照は無い


def test_schematic_patterns_are_resolved_in_the_405_set_only(uploaded):
    """守るもの: 一覧表の接続図パターンは 405 のセットだけで解決する。`EE****-634-**`・`-637-**`・`-639-**` は 393 のセットの線番設定表・製作図
    （EE3298-634-07E・637-02E/03R/50C・639-02G/42B/43L）にも名前が合うが、当たるのは展開接続図 1件ずつ（以前は 2・4・4 件）。"""
    rows = {r['パターン']: r for r in pattern_resolutions(uploaded) if (r['図面種別'], r['参照元図面種別']) == ('展開接続図', '一覧表')}
    assert {p: rows[p]['当たった図面'] for p in ('EE****-634-**', 'EE****-637-**', 'EE****-639-**')} == {
        'EE****-634-**': 'EE6892-634-01C', 'EE****-637-**': 'EE6888-637-01A', 'EE****-639-**': 'EE6888-639-01A'}
    assert all(r['件数'] <= 1 for r in rows.values())


def test_references_written_in_schematics_are_listed_in_the_pattern_sheet(uploaded):
    """展開接続図の図中の `to POWER LINE (SYSTEM I/F BOX) (-405-08)` などの参照を、図番パターン照合に25行（参照元の図面×パターン。`(-405-01,02)` は2つに分ける）足す。
    実データでは 17 ファイル中、2段目で読んだ 14 枚から出て（EE6886-699-01A・EE6892-405-17A・EE6892-514-01B は読まない）、`-405-08` は EE6892-405-08A に当たる（9枚）。アップロードに無い図面は0件。
    照合の記号は変えず、参照で指されただけの図面は「使っていない図面」のまま（EE6892-405-17A 等）。"""
    res = pattern_resolutions(uploaded)
    assert {(r['図面種別'], r['参照元図面種別']) for r in res} >= {('展開接続図', '図中の参照')}
    rows = [r for r in res if r['参照元図面種別'] == '図中の参照']
    assert {r['図面種別'] for r in rows} == {'展開接続図'}
    assert len(rows) == 25
    hits = [r for r in rows if r['件数'] == 1]
    assert len(hits) == 9 and {(r['パターン'], r['当たった図面']) for r in hits} == {('-405-08', 'EE6892-405-08A')}
    assert all(r['件数'] == 0 for r in rows if r['パターン'] != '-405-08')
    row600 = next(r for r in rows if r['参照元の図番'] == 'EE6892-600-01A')
    assert {r['パターン'] for r in rows if r['参照元の図番'] == 'EE6892-617-01B'} == {'-405-01', '-405-02'}   # `(-405-01,02)`
    assert row600['備考'].count('XRLS') == 2                      # `to` で始まらない参照（`(-405-08) XRLS1`）も拾い、同じパターンは1行にまとめる


def test_no_drawing_lacks_text_and_637_02e_is_a_wire_number_table(drawings):
    """637-02E は文字の読める変換版（2026-11-18 差し替え）。旧版は文字が輪郭線で「文字の無い図面」だった。"""
    assert [d['drawing_number'] for d in drawings if d['no_text']] == []
    d = by_name(drawings, 'EE3298-637-02E')
    assert d['kinds'] == ['線番設定表'] and len(d['wire_rows']) == 40 and d['wire_notes'] == ['EE****-537-02']


def test_schematics_are_read_only_when_a_list_row_points_at_them(uploaded):
    """一覧表の接続図パターンが指す 405 の18枚だけが2段目で読まれる。指されない 405（目録・一覧・EE6892-405-17A 等）は読まない。
    `EE****-637-**` のようなパターンが 393 の線番設定表にも当たっても、393 の表が見つかった図面は読まない。"""
    read = sorted(d['drawing_number'] for d in uploaded if d['schematic'] is not None)
    assert len(read) == 18 and all(d.startswith(('EE6', 'EE7')) for d in read)
    assert not any(n.startswith('EE3298') for n in read)
    occ = [o for d in uploaded if d['schematic'] for o in d['schematic']['occurrences']]
    assert len(occ) == 126 and sum(len(o['wires']) for o in occ) == 658
    assert {h: sum(o['how'] == h for o in occ) for h in ('ellipse', 'capsule', 'via-line', 'single', 'beside', 'none')} == {
        'ellipse': 42, 'capsule': 13, 'via-line': 25, 'single': 32, 'beside': 14, 'none': 0}
    assert all('展開接続図' in d['kinds'] for d in uploaded if d['schematic'] is not None)


def test_check_distribution_per_item(result):
    rows = result['rows']
    assert len(rows) == 228 and sum(bool(r['一覧表の図番']) for r in rows) == 134
    counts = {c: tuple(sum(r['cells'][c] == s for r in rows) for s in SYMBOLS) for c in ITEM_COLUMNS}
    assert counts == EXPECTED_DISTRIBUTION
    assert sum(r['不整合数'] > 0 for r in rows) == 228 and sum(r['要確認数'] > 0 for r in rows) == 19
    assert len(result['details']) == 4372 and len(result['wires']) == 746
    assert result['unused'] == ['EE5207-405A', 'EE5283-300-30D', 'EE5283-393-01B', 'EE6886-699-01A', 'EE6888-660-01A',
                                'EE6892-405-17A', 'EE6892-514-01B']


def row_of(result, cable, list_name=None, line=None):
    (row,) = [r for r in result['rows'] if r['ケーブル番号'] == cable and r['一覧表の図番'] and
              (list_name is None or r['一覧表の図番'] == list_name) and (line is None or r['一覧表の行'] == line)]
    return row


def basis(result, row, column):
    return result['details'][row['links'][column]]['判断根拠']


def test_representative_row_m65206(result):
    """M65206（一覧表 EE6892-365-61C 行3）→ 製作図 EE3298-534-07D → 線番設定表 EE3298-634-07E、展開接続図 EE6892-610-01B。
    端末2 のユニット `ALS1 R1` は領域に無く、機器符号 CN1 のラベルから 33 にあるラベルで △（近傍）。製作図の色 (WH) が
    405 の芯線のラベル (BK) だけに無いので、不整合は色の1件だけ。"""
    row = row_of(result, 'M65206')
    assert row['一覧表の図番'] == 'EE6892-365-61C' and row['一覧表の行'] == 3
    assert row['cells'] == M65206_ROW and (row['不整合数'], row['要確認数']) == (1, 0)
    assert 'EE3298-534-07D' in basis(result, row, '図面の対応｜製作図')
    assert 'EE3298-634-07E' in basis(result, row, '図面の対応｜線番設定表')
    assert 'EE6892-610-01B' in basis(result, row, '図面の対応｜展開接続図')
    assert '領域（RACK）' in basis(result, row, '端末1｜ユニット')
    assert '近傍（ALS1 R1、33）' in basis(result, row, '端末2｜ユニット')
    assert '製作図 *1,*2 / 線番設定表 *1,*2' in basis(result, row, '芯線｜線番')
    wires = [w for w in result['wires'] if w['ケーブル番号'] == 'M65206']
    assert [(w['線番接続ID'], w['線番設定表の線番'], w['製作図の端2 PIN'], w['製作図の色'], w['展開接続図のラベル'],
             w['判定（PIN）'], w['判定（色）']) for w in wires] == [
        ('*1', 'S121C', 'A', '(BK)', '(BK)', '○', '○'), ('*2', 'T121C', 'B', '(WH)', '(BK)', '○', '×')]


def test_wire_row_selection_removes_the_false_wire_number_mismatches_of_the_first_study(result):
    """実現性検討（405）の1回目は、線番設定表のモジュールごとの行のうち先頭の行で `*n` を置き換えたため、610-01B の
    `121`/`081`、617-01B の `127`/`087`、634-01C の `X0205`/`X0205B` を食い違いと誤った。一覧表の端末に合う行を使うと、全部 ○。"""
    for cable, line in (('M65202', 1), ('M65204', 2), ('M65C85', 15), ('M65C86', 16), ('M65C87', 17), ('M65714', 2),
                        ('M39045', 25)):
        row = next(r for r in result['rows'] if r['ケーブル番号'] == cable and r['一覧表の行'] == line)
        assert row['cells']['芯線｜線番'] == '○', (cable, line)


def test_cases_named_in_the_studies(result):
    # 393（実現性検討の第3弾）: -678-04 は線番設定表が0件、M65219 の製作図パターン EE****-525-10 は0件
    wire_x = [r for r in result['rows'] if r['一覧表の図番'] and r['cells']['図面の対応｜線番設定表'] == '×']
    assert sorted(r['ケーブル番号'] for r in wire_x) == ['M39038', 'M65242']
    assert '-678-04: 0件' in basis(result, next(r for r in wire_x if r['ケーブル番号'] == 'M39038'), '図面の対応｜線番設定表')
    fab_x = [r for r in result['rows'] if r['一覧表の図番'] and r['cells']['図面の対応｜製作図'] == '×']
    assert [(r['ケーブル番号'], '0件' in basis(result, r, '図面の対応｜製作図')) for r in fab_x] == [('M65219', True)]
    # 405（第4弾）: 色の食い違い（405 は (BU/RD)・(BU/BK)、製作図は (TQ/RD)・(TQ/BK)）
    row = row_of(result, 'M39664')
    assert row['cells']['芯線｜色'] == '×' and 'TQ' in basis(result, row, '芯線｜色') + ''.join(
        w['製作図の色'] for w in result['wires'] if w['ケーブル番号'] == 'M39664')
    # SG のドレイン線（405 の PIN に SG があるだけ）は PIN が △。線番の SG/SH は 405 にラベルが無いので比べない（○）
    row = row_of(result, 'M39613')
    assert (row['cells']['芯線｜PIN'], row['cells']['芯線｜線番']) == ('△', '○')
    assert 'SG/SH を除いて一致' in basis(result, row, '芯線｜PIN')
    # 610-01B の DC PS1 R1(SLAVE) は、領域の2番目の候補（SHIELD COVER が最有力）
    row = row_of(result, 'M65204')
    assert '展開接続図 ○ 領域（DC PS1 R1(SLAVE) (GEXUS15)）' in basis(result, row, '端末2｜ユニット')
    # 展開接続図が無い（アップロードに無い）ケーブルは × で、その項目の根拠に「パターン」が出る
    row = row_of(result, 'M65A06')
    assert row['cells']['図面の対応｜展開接続図'] == '×' and 'EE****-405-14: 0件' in basis(result, row, '図面の対応｜展開接続図')


def test_unit_evidence_kinds_all_occur_in_the_real_data(result):
    """ユニットの根拠（領域・機器・近傍）と GND 線の相手側の対象外が、実データでそれぞれ使われている。"""
    basis_all = [d['判断根拠'] for d in result['details'] if d['項目'].endswith('ユニット')]
    counts = {w: sum(f'展開接続図 {sym} {w}（' in b for b in basis_all for sym in ('○', '△')) for w in ('領域', '機器', '近傍')}
    assert all(n >= 5 for n in counts.values()), counts
    assert sum('GND 線の相手側は対象外' in b for b in basis_all) == 12
    heater = [b for b in basis_all if '機器（BH' in b]
    assert len(heater) == 16                      # 602-01E のヒーター（コネクタの先の配線をたどって機器の箱の名前を読む）


def test_excel_matches_preview_and_has_all_rows(result):
    sheets = dict(preview_sheets(result))
    # シートの並びと行数（2026-12-06 に ケーブル抽出・整合性チェック・芯線照合・製作図の文字 を削除。残るシートの行数は不変）。
    # ケーブル記載図面＝ケーブル 215（両方107・展開接続図だけ3・393 だけ105。一覧表・線番設定表は表の W No. 列）、図面一覧＝129図面
    assert {k: len(v) for k, v in sheets.items()} == {
        '図面一覧': 129, '図面の関係': 23, 'ケーブル記載図面': 215, '照合明細': 4372, '図番パターン照合': 174, '展開接続図': 658,
        'ケーブル一覧表': 134, '線番設定表': 403, '製作図の接続表': 457, 'Summary': 32, '記号の説明': LEGEND_ROWS}
    assert list(sheets) == ['図面一覧', '図面の関係', 'ケーブル記載図面', '照合明細', '図番パターン照合', '展開接続図', 'ケーブル一覧表', '線番設定表',
                            '製作図の接続表', 'Summary', '記号の説明']
    index = sheets['図面一覧']
    # 「セット」欄は無く、図面の種類が先頭（ユーザー指示 2026-12-06）。ケーブル数は種類ごと: 製作図は表の数（以前は 0）、一覧表・線番設定表は W No. 欄のユニークな番号の数
    assert 'セット' not in index.columns and list(index.columns)[0] == '図面の種類'
    # 種類が付かなかった図面は、タイトルから決める（ユーザー指摘 2026-12-06）: 照合に使っていない展開接続図 4 件（EE6892-405-17A は `DAGRAM` の誤記）、表が見つからない製作図 3 件
    # （EE3298-574-02A はタイトルが `ケ－ブル製作図`）。`DIAGRAM LIST` の EE5207-405A と、ラベル仕様書などは「その他」のまま
    assert index.groupby('図面の種類').size().to_dict() == {'展開接続図': 22, 'ケーブル製作図': 75, '線番設定表': 17, 'ケーブル一覧表': 12, 'その他': 3}
    kind = lambda name: index[index['図番'] == name].iloc[0]['図面の種類']   # noqa: E731
    assert [kind(n) for n in ('EE6886-699-01A', 'EE6888-660-01A', 'EE6892-405-17A', 'EE6892-514-01B', 'EE3298-568-01A', 'EE3298-574-02A', 'EE3298-574-65A')] == (
        ['展開接続図'] * 4 + ['ケーブル製作図'] * 3)
    assert [kind(n) for n in ('EE5207-405A', 'EE5283-300-30D', 'EE5283-393-01B')] == ['その他'] * 3
    kinds = [k.split('\n')[0] for k in index['図面の種類']]                                    # 種類の順（展開接続図 → 一覧表 → 線番設定表 → 製作図 → その他）で、種類の中は図番の ABC 順
    order = ['展開接続図', 'ケーブル一覧表', '線番設定表', 'ケーブル製作図', 'その他']
    assert [order.index(k) for k in kinds] == sorted(order.index(k) for k in kinds)
    for k in order:
        names = [n for kk, n in zip(kinds, index['図番']) if kk == k]
        assert names == sorted(names), k
    count = lambda name: index[index['図番'] == name].iloc[0]['ケーブル数']   # noqa: E731
    # 製作図のケーブル数は、線で結ばれた左右の表の組の数（大部分は1。表が1つ・ジャンパだけの 574-01A は1、線も無い 574-30A は0）
    assert [count(n) for n in ('EE3298-594-96B', 'EE3298-574-01A', 'EE3298-574-30A', 'EE3298-534-07D', 'EE3298-545-28A', 'EE3298-579-48H')] == [2, 1, 0, 1, 1, 2]
    fab = index[index['図面の種類'] == 'ケーブル製作図']['ケーブル数']
    assert fab.value_counts().to_dict() == {1: 68, 2: 3, 0: 4}                                  # 0 は表が見つからない製作図（タイトルから種類を決めた3件を含む）
    assert [count(n) for n in ('EE3805-638-01D', 'EE6892-365-61C', 'EE6892-610-01B')] == [82, 17, 17]                   # W No. 欄の番号の数・展開接続図の番号の数（以前と同じ）
    # 備考: 照合に使っていない 7 件。タイトル・サブタイトルの誤記 43 件（ユーザー指示 2026-12-06）= 製作図のタイトル `ケ－ブル製作図`（長音が全角ハイフン）38・
    # 一覧表のサブタイトル `ケ－ブル一覧表` 4・展開接続図のタイトル `DAGRAM`（EE6892-405-17A。照合に使っていないのと両方）1。誤記のセルは赤字
    remark = index['備考']
    assert remark.str.contains('照合に使っていない').sum() == 7 and remark.str.contains('誤記').sum() == 43
    assert remark.str.startswith('タイトルの誤記（ケ－ブル製作図 → ケーブル製作図）').sum() == 38 and remark.str.startswith('サブタイトルの誤記（ケ－ブル一覧表 → ケーブル一覧表）').sum() == 4
    assert index[index['図番'] == 'EE6892-405-17A'].iloc[0]['備考'] == '照合に使っていない\nタイトルの誤記（ELECTRICAL SCHEMATIC DAGRAM → ELECTRICAL SCHEMATIC DIAGRAM）'
    assert (remark == '').sum() == 129 - 7 - 43 + 1 and len(sheet_colors('図面一覧', index)) == 43
    wb = build_workbook(result)
    book = pd.read_excel(io.BytesIO(wb), sheet_name=None, keep_default_na=False)
    assert list(book) == list(sheets)
    for name, frame in sheets.items():
        assert len(book[name]) == len(frame), name
    # 「照合詳細を含む」オフ: 照合明細より前の3シートだけ（中身はオンと同じ）
    basic = dict(preview_sheets(result, include_details=False))
    assert list(basic) == ['図面一覧', '図面の関係', 'ケーブル記載図面'] and all(basic[n].equals(sheets[n]) for n in basic)
    assert list(pd.read_excel(io.BytesIO(build_workbook(result, include_details=False)), sheet_name=None)) == list(basic)
    assert len(result['rows']) == 228 and len(result['wires']) == 746           # 芯線照合は結果のデータとして残る


def _dxf_bytes(name):
    for folder in (DATA_405_DIR, DATA_DIR):
        path = os.path.join(folder, name + '.dxf')
        if os.path.exists(path):
            return open(path, 'rb').read()
    raise AssertionError(name)


def test_device_codes_written_in_the_fab_drawing_are_highlighted_m39672(result):
    """守るもの（ユーザー報告: 展開接続図 EE6676-601-02A で M39672 を選ぶと、展開接続図・一覧表の CNDDADC・X1B は強調されるのに、
    製作図 EE3298-551-99C のこの2文字だけ白かった）: 機器符号を製作図の文字とも比べ、一致した文字を ○ で強調する。
    製作図が機器符号を書かない場合は × にしない（比較しない）。この図面だけ線番設定表が無いので、機器符号の根拠は 405・393 の2つ。"""
    from model import cable_focus
    row = row_of(result, 'M39672')
    assert row['cells']['端末1｜機器符号'] == '○' and row['cells']['端末2｜機器符号'] == '○'
    assert '製作図' in basis(result, row, '端末1｜機器符号') and '製作図' in basis(result, row, '端末2｜機器符号')
    secs = {s['drawing']: s for s in cable_focus.focus(result, 'M39672', 'EE6676-601-02A')}
    marks = {(m['text'], m['symbol']) for m in secs['EE3298-551-99C']['marks']}
    assert {('X1B', '○'), ('CNDDADC', '○')} <= marks


def test_tall_connector_frames_are_read_as_terminals_m74001(result):
    """守るもの（ユーザー報告: 展開接続図 EE6888-604-01A の M74001 は、細長い四角形のコネクタ CNESCD・CN1 に芯線が接しているのに端末が
    読めず、機器符号・PIN が ？ だった）: 幅 9 × 高さ約 175 の細長い枠（連絡枠の上限 60 超）を、芯線に直交する向きに限って端末として読む。
    機器符号 CNESCD・CN1 と、枠の中の数字（PIN）が製作図 EE3298-509-02C の PIN と15本とも合う。端末1のユニット SYSTEM I/F BOX は領域で ○。
    端末2のユニット ESC BOX も領域で ○（共有の領域検出が、端子の円が載る隙間・境界を既定で妨げなくなった。DXF-extract-labels v3.24.0。
    それまでは枠が閉じず領域に取れず ×だった）。"""
    row = row_of(result, 'M74001')
    cells = row['cells']
    assert (cells['端末1｜機器符号'], cells['端末2｜機器符号'], cells['芯線｜PIN']) == ('○', '○', '○')
    assert (cells['端末1｜ユニット'], cells['端末2｜ユニット']) == ('○', '○')
    assert '15/15 本' in basis(result, row, '芯線｜PIN')
    occ = [o for d in result['drawings'] if d['drawing_number'] == 'EE6888-604-01A' for o in d['schematic']['occurrences'] if o['cable'] == 'M74001']
    assert [(w['ends']['-']['name'], w['ends']['+']['name']) for o in occ for w in o['wires']].count(('CNESCD', 'CN1')) == 15


def test_connector_circles_on_the_wire_are_the_ends_m74003_to_m74006(result):
    """守るもの（ユーザー報告: 展開接続図 EE6888-604-01A の M74003〜M74006 は、右の端末 CNHVA+・CNVA+・CNVA-・CNHVA- が読めず、先の TB1 が端末になって
    不整合だった）: コネクタ円は直径 3.98（端子円の上限 4.2 以内）で、M74006 では円が HV- から TB1 まで続く1本の線の途中に載る（記号から外へ最初の
    端子円で止める）。左右の機器符号が一覧表と合って ○。端末1 のユニット（SHIELD BOX）は、辺が端子円・コネクタ名で途切れた枠を領域にして ○。端末2（ESC BOX）も領域で ○（DXF-extract-labels v3.24.0 で共有の領域検出が ESC BOX を取れるようになった。それまでは ×。M74006 の △ は誤った円の根拠だった）。"""
    for cable in ('M74003', 'M74004', 'M74005', 'M74006'):
        cells = row_of(result, cable)['cells']
        assert (cells['端末1｜機器符号'], cells['端末2｜機器符号']) == ('○', '○'), cable
        assert (cells['端末1｜ユニット'], cells['端末2｜ユニット']) == ('○', '○'), cable
    names = {w['ends'][s]['name'] for d in result['drawings'] if d['drawing_number'] == 'EE6888-604-01A'
             for o in d['schematic']['occurrences'] if o['cable'] == 'M74006' for w in o['wires'] for s in '-+' if s in w['ends']}
    assert {'CNHV-', 'CNHVA-'} <= names


def test_u_shaped_jumper_and_wildcard_connector_name_m65027(result):
    """守るもの（ユーザー報告: 展開接続図 EE6886-614-01A の M65027 は、機器符号 CNSHP** の端子 5・6 と 8・9 を U 字の線でつなぐジャンパ。
    芯線を4本に数え、端末名を隣のピン番号 `7`・`4` と読み、機器符号・PIN が読めなかった。製作図 EE3298-574-72C は注記の文章ブロックまで ○ で強調された）:
    芯線2本・両端のピン 5/6・8/9・コネクタ名 `CNSHP**`（`*` は一覧表の `CNSHPR1` と一致）。ユニットの `RACK` は領域で取れ、一覧表の `RACK1` と
    食い違うので ×（領域名が一覧表の名前より短いと前方一致の △ にしない）。製作図の強調は `UL1007 AWG18(BU)` だけで、注記ブロックは強調しない。"""
    from model import cable_focus
    row = row_of(result, 'M65027')
    cells = row['cells']
    assert (cells['端末1｜機器符号'], cells['芯線｜PIN'], cells['ケーブル｜芯数'], cells['端末1｜ユニット']) == ('○', '○', '○', '×')
    (occ,) = [o for d in result['drawings'] if d['drawing_number'] == 'EE6886-614-01A' for o in d['schematic']['occurrences'] if o['cable'] == 'M65027']
    assert sorted(tuple(sorted(w['ends'][s]['pin'] for s in '-+')) for w in occ['wires']) == [('5', '6'), ('8', '9')]
    assert {w['ends'][s]['name'] for w in occ['wires'] for s in '-+'} == {'CNSHP**'}
    secs = {s['drawing']: s for s in cable_focus.focus(result, 'M65027', 'EE6886-614-01A')}
    kind = [m['text'] for m in secs['EE3298-574-72C']['marks'] if m['item'] == 'ケーブル｜種類']
    assert kind == ['UL1007 AWG18(BU)']


def test_cable_focus_m65206_acceptance(result):
    """守るもの（ユーザーの目視確認と同じ M65206）: 展開接続図 EE6892-610-01B で M65206 を選ぶと、一覧表 → 線番設定表 → 製作図が並び、
    各図面の強調は照合の結果（×＝製作図の (WH)・展開接続図の (BK) の色、△＝端末2 の ALS1 の近傍）と一致する。全マークが図面の文字に当たる。"""
    from model import cable_focus, cable_preview
    secs = cable_focus.focus(result, 'M65206', 'EE6892-610-01B')
    assert [(s['role'], s['drawing']) for s in secs] == [
        ('展開接続図', 'EE6892-610-01B'), ('ケーブル一覧表', 'EE6892-365-61C'), ('線番設定表', 'EE3298-634-07E'), ('ケーブル製作図', 'EE3298-534-07D')]
    counts = lambda c: ' '.join(f"{k}{c.get(k, 0)}" for k in '×？△○')                  # 件数は focus のデータに残る（見出し・viewer の左タイトルには付けない）
    assert [counts(s['counts']) for s in secs] == ['×1 ？0 △1 ○9', '×0 ？0 △1 ○10', '×0 ？0 △2 ○8', '×1 ？0 △0 ○8']
    symbols = {s['drawing']: {(m['text'], m['symbol']) for m in s['marks']} for s in secs}
    assert ('(WH)', '×') in symbols['EE3298-534-07D'] and ('(BK)', '×') in symbols['EE6892-610-01B']
    assert ('ALS1', '△') in symbols['EE6892-365-61C'] and ('ALS1 R1', '△') in symbols['EE3298-634-07E']
    assert ('M65206', '○') in symbols['EE6892-365-61C']      # 同じ文字の「関連」も付くが、viewer は重いほう（○）を使う
    for s in secs:
        data = cable_preview.build_viewer_data(cable_preview.render_base_svg(_dxf_bytes(s['drawing'])), s['drawing'], s['marks'])
        assert data['missing'] == 0 and data['marked'] and data['count'] > 0, s['drawing']
    # 「関連」（照合の範囲）は viewer に出さない。選ばなかった他のケーブル（M65202 など）の文字も白のまま
    legend = [l[0] for l in cable_preview.build_viewer_data(
        cable_preview.render_base_svg(_dxf_bytes('EE6892-610-01B')), 'x', secs[0]['marks'])['legend']]
    assert legend == ['一致', '一致（根拠が弱い）', '不整合']                     # 凡例は1記号1行・記号の文字は付けない（2026-12-06）


def test_cable_focus_every_cable_of_every_schematic_has_matching_texts(result):
    """守るもの: 展開接続図のどのケーブルを選んでも、読み取りで得たマークが図面の文字（基準点）に当たる（missing が出るのは ATTRIB の文字だけ）。
    選択肢はその図面の抽出結果と一致する。"""
    from model import cable_focus, cable_preview
    total = missing = 0
    for d in result['drawings']:
        s = d.get('schematic')
        if d['set'] != '405' or not s:
            continue
        base = cable_preview.render_base_svg(_dxf_bytes(d['drawing_number']))
        cables = cable_focus.cables_in(result, d['drawing_number'])
        assert cables and set(cables) >= {o['cable'] for o in s['occurrences']}
        for cable in cables:
            for sec in cable_focus.focus(result, cable, d['drawing_number']):
                if sec['drawing'] != d['drawing_number']:
                    continue
                data = cable_preview.build_viewer_data(base, d['drawing_number'], sec['marks'])
                total += len(sec['marks'])
                missing += data['missing']
    assert total > 0 and missing / total < 0.02, (missing, total)


def test_drawing_refs_agree_with_the_references_the_schematic_reader_found(result):
    """守るもの: 画面の「関連図面」（描画した文字から拾う）が、展開接続図として読んだ18枚で、読み取りの図中の参照のパターンと一致する。
    EE6892-405-08A に当たる参照は `-405-08`（アップロードした 405 のセット内）。"""
    from model import cable_focus, cable_preview
    names = [d['drawing_number'] for d in result['drawings']]
    read = [d for d in result['drawings'] if d.get('schematic')]
    assert len(read) == 18
    for d in read:
        texts = [t['text'] for t in cable_preview.render_base_svg(_dxf_bytes(d['drawing_number'])).texts]
        got = {r['pattern'] for r in cable_focus.drawing_refs(texts, names)}
        want = {r['pattern'] for r in d['schematic']['refs']}
        assert got == want, d['drawing_number']
    refs = cable_focus.drawing_refs([t['text'] for t in cable_preview.render_base_svg(_dxf_bytes('EE6892-600-01A')).texts], names)
    assert {r['pattern']: r['matches'] for r in refs}['-405-08'] == ['EE6892-405-08A']


def test_relation_sheet_real_data(result):
    """守るもの: 「図面の関係」は展開接続図 23 枚の行で、M65206 の展開接続図 EE6892-610-01B に一覧表 EE6892-365-61C・線番設定表 EE3298-634-07E・
    製作図 EE3298-534-07D が並ぶ。"""
    frame = dict(preview_sheets(result))['図面の関係']
    assert len(frame) == 23
    row = frame[frame['展開接続図'] == 'EE6892-610-01B'].iloc[0]
    assert 'EE6892-365-61C' in row['ケーブル一覧表'] and 'EE3298-634-07E' in row['線番設定表'] and 'EE3298-534-07D' in row['ケーブル製作図']


def test_cable_shapes_m65206_acceptance(result):
    """守るもの（ユーザーの目視確認と同じ M65206）: 図形の強調。展開接続図 EE6892-610-01B は引出線・楕円が○、芯線2本は ○ と ×（色 (WH)≠(BK)）、
    端末は端子の円（TBR1B）2つとコネクタ枠（CN1。2本の芯線で同じ枠）が○。製作図 EE3298-534-07D の接続の線は ○ と ×。一覧表・線番設定表に図形は無い。
    図形はすべて図面の範囲（viewBox）に載る。"""
    from model import cable_focus, cable_preview
    secs = {s['drawing']: s for s in cable_focus.focus(result, 'M65206', 'EE6892-610-01B')}
    sch = secs['EE6892-610-01B']['shapes']
    assert {(s['kind'], s['symbol']) for s in sch if s['item'] == '図面の対応｜展開接続図'} == {('lines', '○'), ('ellipse', '○')}
    assert sorted(s['symbol'] for s in sch if s['item'] == '芯線') == sorted(['○', '×'])
    assert sorted((s['kind'], s['symbol']) for s in sch if s['kind'] in ('rect', 'circle')) == [('circle', '○')] * 2 + [('rect', '○')]    # 同じコネクタ枠 CN1 は1つにまとまる
    assert sorted(s['symbol'] for s in secs['EE3298-534-07D']['shapes']) == sorted(['○', '×'])
    assert secs['EE6892-365-61C']['shapes'] == [] and secs['EE3298-634-07E']['shapes'] == []
    for name in ('EE6892-610-01B', 'EE3298-534-07D'):
        base = cable_preview.render_base_svg(_dxf_bytes(name))
        paths = cable_preview.shape_paths(base, secs[name]['shapes'])
        nums = [float(v) for p in paths for v in re.findall(r'-?\d+\.\d', p['d'])]
        assert paths and 0 <= min(nums) and max(nums) <= max(base.view_box) * 1.001, name


def test_cable_shapes_never_paint_wires_without_both_ends(result):
    """守るもの（S1）: 展開接続図の芯線の図形は、両端に端末がある芯線だけ。端末の無い芯線（EE6888-650-01C の M06019 が区画の枠線を拾う誤り）は塗らない。
    全展開接続図の全ケーブルで、塗る芯線の数は『両端に端末がある芯線』の数を超えない。"""
    from model import cable_focus
    for d in result['drawings']:
        s = d.get('schematic')
        if d['set'] != '405' or not s:
            continue
        for cable in cable_focus.cables_in(result, d['drawing_number']):
            n_ok = sum(all((w['ends'].get(side) or {}).get('kind') for side in '-+')
                       for o in s['occurrences'] if o['cable'] == cable for w in o['wires'])
            painted = sum(len([x for x in sec['shapes'] if x['item'] == '芯線'])
                          for sec in cable_focus.focus(result, cable, d['drawing_number']) if sec['drawing'] == d['drawing_number'])
            assert painted <= n_ok, (d['drawing_number'], cable, painted, n_ok)
    bad = [sec for sec in cable_focus.focus(result, 'M06019', 'EE6888-650-01C') if sec['drawing'] == 'EE6888-650-01C']
    assert all(x['item'] != '芯線' for sec in bad for x in sec['shapes'])


def test_cable_shape_data_does_not_change_the_existing_counts(result):
    """守るもの: 図形のために足した読み取りの座標は、既存の数（接続 456・描き方の分布）を変えない。"""
    assert sum(len(d['fab_conns']) for d in result['drawings']) == 457      # 456 + EE3298-556-51A の GND-D（表の辺から 0.32 離れた電線）
    hows = {}
    for d in result['drawings']:
        for o in (d.get('schematic') or {}).get('occurrences', []):
            hows[o['how']] = hows.get(o['how'], 0) + 1
    assert hows == {'ellipse': 42, 'single': 32, 'via-line': 25, 'beside': 14, 'capsule': 13}


def test_m65232_two_sections_are_fully_matched_in_the_viewer_data(result):
    """守るもの（ユーザー報告 2026-11-21。EE6892-611-01B の M65232 は1枚の製作図 EE3298-556-51A に2つの区間が描かれる）:
    出現 A（TBPS2R1―TBR1C。表A の `*n`-`*n`・GND・SH）は、芯線4本・ラベル U122・V122・W122・GND・シールドの破線と端の楕円が ○（接地記号は塗らない）、
    出現 B（TBR1C―INPUT。表B の `*n`-PIN `A,B,C` と `GND`-`D`）は、芯線4本（4本目の GND-D は表の辺から 0.32 離れた電線）・INPUT の枠・ピン A〜D が ○。
    一覧表の2行目の ケーブル種類の展開接続図の根拠（ラベルの下の `ACCESSORY CABLE`）・線番・PIN・製作図の `*1`・`SH`・`A`・`D` も ○。"""
    from model import cable_focus
    fab = next(d for d in result['drawings'] if d['drawing_number'] == 'EE3298-556-51A')
    assert any((c.get('端1_線番'), c.get('端2_PIN No.')) == ('GND', 'D') for c in fab['fab_conns'])
    secs = {(s['role'], s['drawing']): s for s in cable_focus.focus(result, 'M65232', 'EE6892-611-01B')}
    sch = secs[('展開接続図', 'EE6892-611-01B')]
    wires = [x for x in sch['shapes'] if x['item'] == '芯線']
    # 製作図の組と展開接続図のピンの組が合うのは1〜3番目（`*n`-`*n` と n-n、`*n`-`A,B,C` と n-A,B,C）。4番目は `GND`-`GND` と 4-4、`GND`-`D` と 4-D で × （ユーザー決定）
    assert sorted(x['symbol'] for x in wires) == ['×', '×'] + ['○'] * 6, [(x['symbol']) for x in wires]
    shield = [x for x in sch['shapes'] if x['item'] == 'シールド']
    assert sorted(x['kind'] for x in shield) == ['ellipse', 'lines'] and {x['symbol'] for x in shield} == {'○'}
    marks = {(m['text'], m['symbol']) for m in sch['marks'] if m['symbol'] != '関連'}
    assert {('U122', '○'), ('V122', '○'), ('W122', '○'), ('GND', '○'), ('A', '○'), ('B', '○'), ('C', '○'), ('D', '×'), ('4', '×'), ('INPUT', '○'), ('ACCESSORY CABLE', '○')} <= marks      # 出現 B のラベルの下の文字も ○
    row2 = next(r for r in result['rows'] if r['ケーブル番号'] == 'M65232' and r['一覧表の行'] == 2)
    assert row2['cells']['芯線｜線番'] == '○' and row2['cells']['芯線｜PIN'] == '×'      # PIN × は `GND`-`D` と 4-D
    # ケーブル種類 ACCESSORY CABLE: 展開接続図（出現 B のラベルの下の文字）も、製作図の `ＡＣＣＥＳＳＯＲＹ＿ＣＡＢＬＥ`（空白がアンダースコア）も ○
    assert row2['cells']['ケーブル｜種類'] == '○' and '製作図 ○' in basis(result, row2, 'ケーブル｜種類')
    fab_marks = {(m['text'], m['symbol']) for m in secs[('ケーブル製作図', 'EE3298-556-51A')]['marks'] if m['symbol'] != '関連'}
    assert {('*1', '○'), ('SH', '○'), ('A', '○')} <= fab_marks


def test_cable_size_is_compared_with_the_awg_written_in_the_fab_drawing(result):
    """守るもの（ユーザー依頼 2026-11-22）: 一覧表のサイズは製作図の AWG の数字（`AWG16`・`18AWG-15C`）と比べる。
    ○69・×1（M39021 は サイズ 26 で図面は `AWG20(GNYE)` だけ）。M65232 の1行目（サイズ 10）は、製作図の小さな JZB ブロックの中の
    `ULシールド線 AWG10-4C` を読めるようになって ○（以前は GNYE の AWG20 だけが見えて ×）。製作図に AWG が無い行・サイズが空の行は比べない（－）。"""
    row = row_of(result, 'M06020', 'EE6888-306-51D', 8)
    assert row['cells']['ケーブル｜サイズ'] == '○' and '製作図 ○' in basis(result, row, 'ケーブル｜サイズ')
    for cable, lst, line in (('M06004', 'EE6888-306-51D', 1), ('M39006', 'EE6892-339-51C', 6), ('M39012', 'EE6892-339-51C', 23),
                             ('M39613', 'EE6892-339-51C', 28), ('M39672', 'EE6892-339-51C', 29), ('M65242', 'EE6892-365-62G', 10)):
        assert row_of(result, cable, lst, line)['cells']['ケーブル｜サイズ'] == '○', cable      # 本体の AWG とアース線の AWG が並ぶ図面
    row = row_of(result, 'M39021', 'EE6892-339-52B', 5)
    assert row['cells']['ケーブル｜サイズ'] == '×' and '図面は AWG20' in basis(result, row, 'ケーブル｜サイズ')
    row = row_of(result, 'M65232', 'EE6892-365-62G', 1)
    assert row['cells']['ケーブル｜サイズ'] == '○' and row_of(result, 'M65232', 'EE6892-365-62G', 2)['cells']['ケーブル｜サイズ'] == '－'
    # viewer: M39006 は サイズ 24 で、図面に `ULシールド線 AWG24-40C`（○）と `UL AWG22 GNYE`（強調しない）がある
    marks = [(m['text'], m['symbol']) for m in row_of(result, 'M39006', 'EE6892-339-51C', 6)['marks'] if m['item'] == 'ケーブル｜サイズ']
    assert ('24', '○') in marks and ('ULシールド線 AWG24-40C', '○') in marks and not any('GNYE' in t for t, _ in marks)


def test_wire_with_a_short_jog_is_read_to_both_connectors_m39065(result):
    """守るもの（ユーザー報告 2026-11-22。EE6888-637-01A の M39065）: 製作図の `5`–`A2` の芯線は、途中に高さ 1.0 の段差（縦の線分）があるが、
    展開接続図でも両端（CNPGIG01S の 5 と CNPG01 の A2）まで読めて PIN が ○。以前は段差の手前で追跡が止まり、`A2` 側の端末が無く × だった
    （芯線｜PIN は ○57・×24 から ○58・×23 になった。変わったのはこの1行だけ）。"""
    row = row_of(result, 'M39065')
    assert row['cells']['芯線｜PIN'] == '○'
    wire = next(w for w in result['wires'] if w['ケーブル番号'] == 'M39065' and w['製作図の端1 PIN'] == '5')
    assert (wire['展開接続図の端- PIN'], wire['展開接続図の端+ PIN'], wire['判定（PIN）']) == ('A2', '5', '○')


def test_m65123_and_m65124_are_read_from_jzb_blocks_wildcards_second_arrows_and_gapped_frames(result):
    """守るもの（ユーザー報告 2026-11-22。EE6888-639-01A の M65123・M65124）:
    ① 製作図 EE3298-553-12D の `ACCESSORY CABLE`・`付属コネクタ` は小さな `JZB_0003`・`JZB_0004` ブロックの中にある。読めて、一覧表の端末2 の部品種別・ケーブル種類が ○
       （以前は JZB をすべて図面枠として読み飛ばし、どちらも ×）。
    ② 展開接続図の `TMP CONTR **\n(EI-R04M)`（2行）は、領域の名称候補 `TMP CONTR ** (EI-R04M)` の位置が取れて強調され、一覧表のモジュール R1 は `**` のワイルドカードで ○。
    ③ M65124 のラベルの引出線は、1つ目の矢印を通り越して2つ目の矢印まで続く。2本の線（`MOTOR`・`MAG BRG`）が読めて、端末1 の機器符号が ○。
    ④ `TMP` の枠（辺が2つのコネクタ枠で途切れる）は、名称候補 `TMP` で領域になり、端末2 のユニットが ○。viewer の `TMP` はユニットの記号（○）で塗る。"""
    row = row_of(result, 'M65123')
    assert (row['cells']['端末2｜部品種別'], row['cells']['ケーブル｜種類'], row['cells']['端末2｜モジュール']) == ('○', '○', '○')
    marks = {(m['drawing'], m['text'], m['symbol']) for m in row['marks']}
    assert {('EE3298-553-12D', '付属コネクタ', '○'), ('EE3298-553-12D', 'ACCESSORY CABLE', '○'),
            ('EE6888-639-01A', 'TMP CONTR ** (EI-R04M)', '○')} <= marks
    row = row_of(result, 'M65124')
    assert (row['cells']['端末1｜機器符号'], row['cells']['端末1｜ユニット'], row['cells']['端末1｜モジュール']) == ('○', '○', '○')
    assert row['cells']['端末2｜ユニット'] == '○' and '領域（TMP）' in basis(result, row, '端末2｜ユニット')
    marks = {(m['drawing'], m['text'], m['symbol']) for m in row['marks']}
    assert {('EE6888-639-01A', 'MOTOR', '○'), ('EE6888-639-01A', 'MAG BRG', '○'), ('EE6888-639-01A', 'TMP', '○')} <= marks
    assert sum(s['item'] == '芯線' for s in row['shapes']) == 2                        # 2本の芯線（図形）



def test_end_names_matching_list_codes_are_green_even_when_the_cell_is_ng_m06021(result):
    """守るもの（ユーザー報告 2026-11-22。EE6888-650-01C の M06021）: 一覧表 EE6888-306-51D の端末2 の機器符号は図面どおり `CNCM11UP,CN11DN` / `CNCM12`
    （`CNCM11DN` ではなく `CN11DN`。一覧表の書き間違い）、端末1 は `CNCM` / `1.25-M4`（圧着端子の型番）。どちらのセルも × のまま（判定は変えない）だが、
    viewer では一覧表の機器符号と合う名前（`CNCM`・`CNCM11UP`・`CNCM12`）は ○、合わない `CNCM11DN` だけが ×。"""
    row = row_of(result, 'M06021')
    assert (row['cells']['端末1｜機器符号'], row['cells']['端末2｜機器符号']) == ('△', '×')     # 端末1: 製作図 EE3298-545-28A に `CNCM` があるので、展開接続図の × は △（2026-12-06 ユーザー決定）
    marks = {(m['text'], m['symbol']) for m in row['marks'] if m['drawing'] == 'EE6888-650-01C' and m['item'].endswith('機器符号')}
    assert marks == {('CNCM', '○'), ('CNCM11UP', '○'), ('CNCM12', '○'), ('CNCM11DN', '×')}


def test_fab_wire_numbers_on_both_tables_and_connector_boxes_are_green_m06021(result):
    """守るもの（ユーザー報告 2026-11-23。M06021）: 製作図 EE3298-545-28A の左の表 CNCM（線番の列だけ1行多い）も1つの表として読み、左右の表の線番
    （CM11UP・N241・CM11DN・CM12）がどちらも ○。展開接続図 EE6888-650-01C のコネクタの枠は、一覧表の機器符号と合う CNCM（6）・CNCM11UP・CNCM12（4）が ○、
    一覧表が `CN11DN` と書かれた CNCM11DN（2）は ×。M06006（見出しが逆の EE3298-537-85C）は、同じ端の線番か PIN No. のどちらかが芯線のピンに合えば一致で ○ のまま。"""
    row = row_of(result, 'M06021')
    fab = {(m['text'], m['symbol'], m['anchor'][0] < 120) for m in row['marks'] if m['drawing'] == 'EE3298-545-28A' and m['item'] == '芯線｜線番'}
    assert fab == {(t, '○', left) for t in ('CM11UP', 'N241', 'CM11DN', 'CM12') for left in (True, False)}
    rects = sorted((s['item'], s['symbol']) for s in row['shapes'] if s['kind'] == 'rect')
    assert rects == sorted([('端末1｜機器符号', '○')] * 6 + [('端末2｜機器符号', '○')] * 4 + [('端末2｜機器符号', '×')] * 2)
    assert row_of(result, 'M06006')['cells']['芯線｜PIN'] == '○'



def test_table_cables_come_from_the_w_no_column_m06004(result):
    """守るもの（ユーザー報告 2026-12-06。M06004）: 線番設定表 EE3298-637-50C の `W No. M06004` は M06004B の行の接続先欄にある参照で、記載ではない。
    一覧表・線番設定表のケーブルは表の W No. 列で数えるので、「ケーブル抽出」に 637-50C の M06004 は無く（M06004B はある）、
    「ケーブル記載図面」の M06004 の線番設定表は EE3805-638-01D だけ（「ケーブル抽出」シートは 2026-12-06 に削除し、同じ抽出結果 `result['extracts']` で確かめる）。他の欄の参照（M39023A・M39023・M03496）・削除線（C35045・M65C85・M65A64）も数えず、
    1セルに2行ある M39946（639-43L）は数える。製作図・405 は文字抽出のまま。"""
    sheets = dict(preview_sheets(result))
    cables = {e['drawing_number']: {c['cable'] for c in e['cables']} for e in result['extracts']['393']}
    assert 'M06004B' in cables['EE3298-637-50C'] and 'M06004' not in cables['EE3298-637-50C']
    assert 'M39946' in cables['EE3298-639-43L'] and 'M65C85' not in cables['EE3298-651-91B']
    rec = sheets['ケーブル記載図面'].set_index('ケーブル番号')
    assert rec.loc['M06004', '線番設定表'] == 'EE3805-638-01D'
    assert 'M03496' not in rec.index and 'C35045' not in rec.index and 'M39023A' not in rec.index


def test_extract_and_compare_counts_use_the_table_cables(result):
    """守るもの: 393 の抽出は 267 → 261 件（ケーブルのある図面は29のまま）、比較は 215 行（両方107・展開接続図だけ3〈M65A64 が増える。一覧表では削除線〉・
    ケーブル図だけ105）。文字抽出そのものの数（267・217）は `test_cable_extraction_real_data_393.py`・`test_cable_compare_real_data.py` が守る。"""
    from model.cable_compare import count_rows
    ex = result['extracts']['393']
    assert sum(len(e['cables']) for e in ex) == 261 and sum(bool(e['cables']) for e in ex) == 29
    assert {e['drawing_number']: len(e['cables']) for e in ex if e['drawing_number'] in (
        'EE3298-637-50C', 'EE3298-639-02G', 'EE3298-639-43L', 'EE3298-651-91B', 'EE3805-638-01D', 'EE6888-306-51D', 'EE6892-339-51C', 'EE6892-365-62G')} == {
        'EE3298-637-50C': 4, 'EE3298-639-02G': 4, 'EE3298-639-43L': 8, 'EE3298-651-91B': 1, 'EE3805-638-01D': 82, 'EE6888-306-51D': 13,
        'EE6892-339-51C': 19, 'EE6892-365-62G': 12}
    rows = result['compare']['rows']
    assert len(rows) == 215 and count_rows(rows) == {'405only': 3, '393only': 105, 'both': 107}
    only_405 = {r['cable'] for r in rows if not r['drawings_393']}
    assert 'M65A64' in only_405


def test_wire_table_is_found_by_the_w_no_column_when_the_fab_note_has_none_m06004(result):
    """守るもの（ユーザー報告 2026-12-06。EE6888-650-01C で M06004 を選ぶと EE3805-638-01D が表示されない）: 製作図 EE3298-594-68C の注記に線番設定表が無いので、
    W No. 列に M06004 がある EE3805-638-01D を線番設定表として特定し、照合にも使う（△。端末・芯数は一覧表と合わず × が出る。ユーザー決定）。
    viewer の「線番設定表」の枠に出る。同じ状態の7行（M06004・M06006・M39012・M39047・M39048・M39056・M39059）は同様。注記が図番を指すのに表が無い M39038 は × のまま。"""
    from model import cable_focus
    row = row_of(result, 'M06004')
    assert row['cells']['図面の対応｜線番設定表'] == '△' and '線番設定表 △ W No. 列で特定（EE3805-638-01D）' in basis(result, row, '図面の対応｜線番設定表')
    assert row['focus']['wires'] == ['EE3805-638-01D'] and row['focus']['sel'] == []
    secs = {s['drawing']: s for s in cable_focus.focus(result, 'M06004', 'EE6888-650-01C')}
    assert secs['EE3805-638-01D']['counts'].get('△') == 1 and secs['EE3805-638-01D']['counts'].get('×') == 2
    by_wno = {r['ケーブル番号'] for r in result['rows'] if r['focus'] and r['cells']['図面の対応｜線番設定表'] == '△'}
    assert by_wno == {'M06004', 'M06006', 'M39012', 'M39047', 'M39048', 'M39056', 'M39059'}
    assert row_of(result, 'M39038')['cells']['図面の対応｜線番設定表'] == '×'
    rel = {r[0]: r for r in consistency.drawing_relations(result['drawings'])}
    assert 'EE3805-638-01D' in rel['EE6888-650-01C'][2]


def test_cable_drawings_sheet_shows_remarks_defects_and_the_yellow_status_m06004_m65206_m39012(result):
    """守るもの（ユーザー依頼 2026-12-06）: ケーブル記載図面の備考・4つの不備の欄。不備は照合明細の比較のうち × ・？・△ だけを `項目: 図面の種別 記号 根拠` で載せ、
    ○ の比較（`端末2 ユニット` の線番設定表 ○ など）は載せない。M06004: 線番設定表不備は `W No. 列で特定（EE3805-638-01D）`（△）、ケーブル一覧表不備は ×。
    M65206: ケーブル製作図不備 `芯線 色: 展開接続図 × 合わない: (WH)`。一覧表の行が2つの M39012 は各行の頭に `EE6892-339-51C 行23 `・`行24 `。
    不備のあるケーブルは 120、不備の欄 170（2026-12-06 の細長い枠の上限 400 で 172 → 169、一部だけ当たった製作図で M65219 の製作図不備が増えて 170）、最大 1819 文字（Excel の1セルの上限 32767 に収まる）。区分の色: 展開接続図はあるが揃っていない68行は黄（青から変更）。"""
    from model import consistency_output as out
    rows = {r['cable']: r for r in CD.cable_drawing_rows(result)}
    defects = CD.cable_defects(result)
    assert len(defects) == 120 and sum(len(v) for v in defects.values()) == 170
    assert max(len(t) for v in defects.values() for t, _ in v.values()) < 32767
    m6004 = rows['M06004']['defects']
    assert m6004['線番設定表不備'] == ('線番設定表 図面の特定: 線番設定表 △ W No. 列で特定（EE3805-638-01D）', '△')
    assert m6004['ケーブル一覧表不備'][1] == '×' and '端末1 機器符号: 線番設定表 × 対応する行が無い' in m6004['ケーブル一覧表不備'][0]
    assert '展開接続図不備' not in m6004 and 'ケーブル製作図不備' not in m6004
    m65206 = rows['M65206']['defects']
    assert m65206['ケーブル製作図不備'] == ('芯線 色: 展開接続図 × 合わない: (WH)', '×')
    assert m65206['ケーブル一覧表不備'] == ('端末2 ユニット: 線番設定表 △ 近似（EE3298-634-07E 表1 行5 ALS1 R1）\n端末2 ユニット: 展開接続図 △ 近傍（ALS1 R1、33）', '△')
    lines = defects['M39012']['ケーブル一覧表不備'][0].split('\n')
    assert lines[0].startswith('EE6892-339-51C 行23 ') and any(x.startswith('EE6892-339-51C 行24 ') for x in lines)
    assert 'M99999' not in defects and not any(c for c in defects if c not in rows)
    from collections import Counter
    assert Counter(r['status'] for r in rows.values()) == {'no405': 105, 'with405': 68, 'all': 39, '405only': 3}
    assert out.CABLE_STATUS_COLORS['with405'] == out.CABLE_STATUS_COLORS['no405'] == ('#FFF6D5', '#9C6500')
    assert (rows['M65206']['remark'], rows['M06004']['remark']) == ('ACCESSORY CABLE', '')                 # 備考は抽出結果の備考（重複なし）
    assert sum(bool(r['remark']) for r in rows.values()) == 13 and set(r['remark'] for r in rows.values()) == {'', 'ACCESSORY CABLE', '(CC050VZRB)'}


def test_multi_values_are_one_per_line_top_aligned_and_drawing_columns_are_one_drawing_wide(result):
    """守るもの（ユーザー指示 2026-12-06）: 全シートの複数データは改行（`、`・` | `・`,` で並べない）、Excel のデータセルは上詰め、図番の列の幅は図番1つ分（14 文字＋2）。
    M39012 の製作図 EE3298-539-02C・EE3298-574-67A は1セルに2行、ケーブル一覧表の `LSSET,LSOP | OSSPD,CATHODE UP` は組ごとに改行（組の中の `,` は残す）、
    照合明細の判断根拠は比較ごとに1行。プレビューの色は Excel の塗りと同じ定義（`sheet_colors()`）。"""
    import openpyxl
    from model import consistency_output as out
    sheets = dict(preview_sheets(result))
    rec = sheets['ケーブル記載図面'].set_index('ケーブル番号')
    assert rec.loc['M39012', 'ケーブル製作図'] == 'EE3298-539-02C\nEE3298-574-67A'
    lst = sheets['ケーブル一覧表']
    assert 'LSSET,LSOP\nOSSPD,CATHODE UP' in set(lst['端末1_ユニット'])
    detail = sheets['照合明細']
    row = detail[(detail['ケーブル番号'] == 'M06004') & (detail['項目'] == '端末1 機器符号')].iloc[0]
    assert row['判断根拠'].split('\n')[:2] == ['線番設定表 × 対応する行が無い（このケーブルの行: 表1 行10）', '展開接続図 ○ 一致']
    for name, frame in sheets.items():                                 # 区切りで並べた複数データが残っていない（図番のリスト・` | `）
        for column in ('展開接続図', 'ケーブル一覧表', '線番設定表', 'ケーブル製作図', '参照した図面', '当たった図面', '端末1_ユニット', '端-_領域', '端+_機器'):
            if column in frame.columns:
                assert not frame[column].astype(str).str.contains('、| \\| ', regex=True).any(), (name, column)
    for column in ('一覧表の値', '線番設定表の値', '製作図の値', '展開接続図の値'):                     # 区切りだけ（`、、、、`）の値は空にする
        assert not detail[column].astype(str).str.fullmatch(r'[、,／ |]+').any(), column
    assert {'線番設定表 *1,*2,*3', '製作図 *1,*2,*3'} <= set(detail['線番設定表の値']) | set(detail['製作図の値'])      # ラベルの後ろに並ぶ値は改行しない
    book = openpyxl.load_workbook(io.BytesIO(build_workbook(result)))
    assert all(c.alignment.vertical == 'top' for ws in book.worksheets for row in ws.iter_rows(min_row=2, max_row=min(ws.max_row, 40)) for c in row)
    ws = book['ケーブル記載図面']
    header = [c.value for c in ws[1]]
    for name in ('展開接続図', 'ケーブル一覧表', '線番設定表', 'ケーブル製作図'):
        width = next(d.width for d in ws.column_dimensions.values() if d.min <= header.index(name) + 1 <= d.max)
        assert 16 <= width < 17, (name, width)
    colored = out.sheet_colors('照合明細', detail)
    assert len(colored) == sum(s in out.SYMBOL_COLORS for s in detail['判定']) * len(detail.columns)


def test_tall_connector_frames_of_386_are_terminals_m39022(result):
    """守るもの（ユーザー報告 2026-12-06）: 展開接続図 EE6889-635-01A（90°回転）の M39022 は、接続先の CND1・CNSEN4 が 幅 9 × 長さ 386 の細長い枠で、
    細長い枠の上限（以前は 350）を超えて端末・PIN が読めず ？ だった。上限を 400 にして、端末（機器符号・ユニット）と PIN が ○。
    読めた展開接続図の端の名前は CND1・CNSEN4 で、37 本の芯線の両端にピンがある。M39021・M39022（339-52B）・M39052（339-53A）・M65250（365-62G）も同じ。"""
    row = row_of(result, 'M39022', 'EE6892-339-52B', 6)
    assert (row['cells']['端末1｜機器符号'], row['cells']['端末2｜機器符号'], row['cells']['端末1｜ユニット'], row['cells']['芯線｜PIN']) == ('○', '○', '○', '○')
    d = next(d for d in result['drawings'] if d['drawing_number'] == 'EE6889-635-01A')
    occ = next(o for o in d['schematic']['occurrences'] if o['cable'] == 'M39022')
    names = {(w['ends'][s]['name']) for w in occ['wires'] for s in '-+' if w['ends'].get(s)}
    assert {'CND1', 'CNSEN4'} <= names and all(w['ends'][s]['pin'] for w in occ['wires'] for s in '-+')
    for cable, lst, line in (('M39021', 'EE6892-339-52B', 5), ('M39052', 'EE6892-339-53A', 2), ('M65250', 'EE6892-365-62G', 12)):
        assert row_of(result, cable, lst, line)['cells']['芯線｜PIN'] in ('○', '×'), cable            # ？ ではなくなった


def test_unreadable_terminal_shows_the_same_text_near_the_cable_symbol_as_a_weak_match(result):
    """守るもの（ユーザー決定 2026-12-06）: 一覧表の接続先（ユニット）・Module No.・コネクタ名称が「？ 読めない」のとき、展開接続図のそのケーブルの**すべての出現**のケーブル記号の中心から
    半径 100 以内に同じ文字（完全一致・GND を含む値は除く）があれば、そのセルを △（一致だが根拠が弱い）にして根拠に `近くに同じ文字（…、距離 n）` を書き、viewer はその文字を黄にする。
    実データで 11 セル（M39012 の `CNTHG`〈`#1780` の横〉、M39007 の `CATHODE COVER`・`MAGNET ROTOR`、M65239 の `OUTPUT`・`RF IN`、M65254 の `OUTPUT`、M06019 の `CN1`、M06006B の `W No.M06006`、
    ユニットが × の M39052 の `CATHODE COVER`・M65213 の `DC PS1 R1(MASTER)`〈ユニットとモジュール〉）。M65215 の `CN7`・M65212 の `CN15` は、コネクタ名が読めるようになって ○ になった（2026-12-06）。
    M65214・M65217・M65218・M65219 の OUTPUT は端子として読めるので出ない（以前は ？ で15セルに含まれていた）。"""
    hits = [d for d in result['details'] if any(c[2].startswith('近くに同じ文字') for c in d['comparisons'])]
    assert len(hits) == 11 and {d['判定'] for d in hits} == {'△'}
    assert not any(d['ケーブル番号'] in ('M65214', 'M65217', 'M65218', 'M65219') for d in hits)
    row = row_of(result, 'M39012', 'EE6892-339-51C', 24)
    assert row['cells']['端末1｜機器符号'] == '△' and '近くに同じ文字（CNTHG、距離 26）' in basis(result, row, '端末1｜機器符号')
    marks = [(m['text'], m['symbol']) for m in row['marks'] if m['item'] == '端末1｜機器符号' and m['drawing'] == 'EE6892-602-01E']
    assert ('CNTHG', '△') in marks
    from model import cable_focus
    sec = {s['drawing']: s for s in cable_focus.focus(result, 'M39012', 'EE6892-602-01E')}['EE6892-602-01E']
    assert any(m['text'] == 'CNTHG' and m['symbol'] == '△' for m in sec['marks'])
    assert any(m['anchor'] == (719.173, 183.5) and m['symbol'] == '○' for m in sec['marks'])           # `#1780` のラベル（照合に使わない出現）も ○
    assert not any(s['item'].endswith('近くの同じ文字') for s in row['shapes'])                      # 図形の枠は足さない（文字の色だけ）


def test_connector_name_beside_a_stacked_frame_is_read_so_m65212_and_m65216_match_m65215_m65216(result):
    """守るもの（ユーザー報告 2026-12-06。EE6892-610-01B の M65212）: コネクタ名が枠の左・下に書かれ、上に別の枠が積まれた図（CN2・CN3・CN7・CN15）で、
    コネクタ名を積まれた枠の名前（`HV INPUT`）にしないで、芯線と反対側の同じ高さの文字から読む。M65212 は端末の機器符号・モジュールがすべて ○、ユニットは `DC PS1 (MASTER)` が ○（領域）、
    `ALS1` が △（近傍）。viewer は `HV INPUT` を強調しない。M65215・M65216 は端末1 の機器符号が ○。端末2 の `DC PS1 (SLAVE)` は × になる
    （展開接続図に SLAVE の領域が検出されない。名前の文字は端から 86 で近傍の 50 を超える）。承知済みの副作用。"""
    row = row_of(result, 'M65212', 'EE6892-365-61C', 5)
    assert [row['cells'][f'端末{i}｜{n}'] for i in (1, 2) for n in ('ユニット', 'モジュール', '機器符号')] == ['△', '○', '○', '○', '○', '○']
    assert '近傍（ALS1 R1' in basis(result, row, '端末1｜ユニット')
    sch = {(m['text'].replace('\n', ' '), m['symbol']) for m in row['marks'] if m['drawing'] == 'EE6892-610-01B'}
    assert ('CN2', '○') in sch and ('CN15', '○') in sch and not any(t == 'HV INPUT' for t, _ in sch)
    for cable, line in (('M65215', 8), ('M65216', 9)):
        row = row_of(result, cable, 'EE6892-365-61C', line)
        assert (row['cells']['端末1｜機器符号'], row['cells']['端末2｜機器符号'], row['cells']['端末1｜ユニット'], row['cells']['端末2｜ユニット']) == ('○', '○', '△', '×'), cable


def test_partly_matched_fab_pattern_uses_the_matched_drawing_and_colors_each_value_m65219(result):
    """守るもの（ユーザー決定 2026-12-06。EE6892-365-61C の M65219: 製作図パターン `EE****-525-10 | EE6882-525-01`。M65218 と違い EE****-525-10 に削除線が無い）:
    製作図のセルは × のまま（根拠は `EE****-525-10: 0件（照合には EE6882-525-01B を使う）`）。当たった EE6882-525-01B は部品種別・種類・線番・PIN の照合に使い、
    viewer は一覧表の製作図パターンを値ごとに色分けする（EE****-525-10 は ×・EE6882-525-01 は ○）。"""
    row = row_of(result, 'M65219', 'EE6892-365-61C', 12)
    assert row['cells']['図面の対応｜製作図'] == '×' and 'EE****-525-10: 0件（照合には EE6882-525-01B を使う）' in basis(result, row, '図面の対応｜製作図')
    assert row['focus']['fabs'] == ['EE6882-525-01B']
    assert (row['cells']['端末2｜部品種別'], row['cells']['ケーブル｜種類'], row['cells']['芯線｜線番']) == ('○', '○', '○')
    marks = {(m['text'], m['symbol']) for m in row['marks'] if m['item'] == '図面の対応｜製作図'}
    assert marks == {('EE****-525-10', '×'), ('EE6882-525-01', '○')}


def test_unit_prefix_and_ng_nearby_texts_and_fab_same_device_code_turn_cells_weak(result):
    """守るもの（ユーザー決定 2026-12-06）: ①ユニット・モジュールが ？ で、近くに `接続先＋Module No.` に前方一致する文字があれば △（M65209・M65238・M65239 の `ALS1 R1`・`RF PS2 R1`・`MBX2 R1`）
    ②ユニットが × でも、近くに括弧を除いて一致する文字があれば △（M65213 の端末2 は `DC PS1 R1(MASTER)` でモジュールも △、M39052 の端末1 の `CATHODE COVER`。
    M39052 の端末2 は `各センサ` が × のまま）③製作図に同じ機器符号があれば、展開接続図の × を △ にする（M06006B・M06020A・M06021・M39007・M65240 の5セル）。
    括弧の語が食い違う × は変えない（M65215・M65216 の SLAVE）。"""
    for cable, lst, line, key in (('M65209', 'EE6892-365-61C', 4, '端末1'), ('M65238', 'EE6892-365-62G', 4, '端末1'), ('M65239', 'EE6892-365-62G', 5, '端末1'), ('M65239', 'EE6892-365-62G', 5, '端末2')):
        row = row_of(result, cable, lst, line)
        assert row['cells'][f'{key}｜ユニット'] == row['cells'][f'{key}｜モジュール'] == '△', cable
        assert '近くに前方一致の文字' in basis(result, row, f'{key}｜ユニット'), cable
    row = row_of(result, 'M65213', 'EE6892-365-61C', 6)
    assert (row['cells']['端末2｜ユニット'], row['cells']['端末2｜モジュール']) == ('△', '△')
    assert '近くに同じ文字（DC PS1 R1(MASTER)' in basis(result, row, '端末2｜ユニット').replace('\n', ' ')
    row = row_of(result, 'M39052', 'EE6892-339-53A', 2)
    assert (row['cells']['端末1｜ユニット'], row['cells']['端末2｜ユニット']) == ('△', '×')
    for cable, lst, line, key in (('M06006B', 'EE6888-306-51D', 10, '端末2'), ('M06020A', 'EE6888-306-51D', 11, '端末1'), ('M06021', 'EE6888-306-51D', 9, '端末1'),
                                 ('M39007', 'EE6892-339-51C', 7, '端末1'), ('M65240', 'EE6892-365-62G', 6, '端末2')):
        row = row_of(result, cable, lst, line)
        assert row['cells'][f'{key}｜機器符号'] == '△' and '製作図に同じ機器符号' in basis(result, row, f'{key}｜機器符号'), cable
    assert row_of(result, 'M65215', 'EE6892-365-61C', 8)['cells']['端末2｜ユニット'] == '×'


def test_oneself_unit_name_near_the_terminal_counts_m39011(result):
    """守るもの（ユーザー報告 2026-12-06。M39011 の BH34）: 端末の近傍（50 以内）に、その端末自身のユニット名があれば、別のケーブルのユニット名（TH01）のほうが近くても △。
    BH13・BH23 と同じ黄色になる。M39010 行13（BH11）・M06004B 行13（`W No.M06004`）も × → △。"""
    for cable, lst, line in (('M39011', 'EE6892-339-51C', 20), ('M39011', 'EE6892-339-51C', 21), ('M39011', 'EE6892-339-51C', 22), ('M39010', 'EE6892-339-51C', 13)):
        assert row_of(result, cable, lst, line)['cells']['端末1｜ユニット'] == '△', (cable, line)
    assert '近傍（BH34' in basis(result, row_of(result, 'M39011', 'EE6892-339-51C', 22), '端末1｜ユニット')
    assert row_of(result, 'M06004B', 'EE6888-306-51D', 13)['cells']['端末2｜ユニット'] == '△'


def test_terminal_circle_stops_the_trace_and_other_unit_terminal_is_not_taken_m65219_m65214(result):
    """守るもの（ユーザー報告 2026-12-06。EE6892-610-01B）: DC PS1 の OUTPUT の端子は `⊘`（縁から外へ斜線が伸びる円）。芯線をたどるとき円の縁で止めるので OUTPUT・ピン `-` が読め、
    MASTER の OUTPUT に着く M65217・M65219 と、SLAVE の M65218 は、展開接続図・一覧表とも端末1（ユニット・モジュール・機器符号）が ○。端末2 のユニットは反対側が `CATHODE` の領域なので ×。
    M65214（一覧表は `DC PS1 (SLAVE)`）は矢印が MASTER 側の記号を指すので、括弧の語（SLAVE と MASTER）が食い違い、ユニットが ×、
    その端の端子（OUTPUT）も採らず ×（`別のユニットの端子`）で、viewer は展開接続図の OUTPUT を強調しない。"""
    from model import cable_focus
    for cable, line in (('M65217', 10), ('M65218', 11), ('M65219', 12)):
        row = row_of(result, cable, 'EE6892-365-61C', line)
        assert (row['cells']['端末1｜ユニット'], row['cells']['端末1｜モジュール'], row['cells']['端末1｜機器符号']) == ('○', '○', '○'), cable
        assert row['cells']['端末2｜ユニット'] == '×', cable
    row = row_of(result, 'M65214', 'EE6892-365-61C', 7)
    assert (row['cells']['端末1｜ユニット'], row['cells']['端末1｜機器符号']) == ('×', '×')
    assert '括弧の中が違う: SLAVE ≠ GEXUS15・MASTER' in basis(result, row, '端末1｜ユニット') and '別のユニットの端子' in basis(result, row, '端末1｜機器符号')
    sec = {s['drawing']: s for s in cable_focus.focus(result, 'M65214', 'EE6892-610-01B')}['EE6892-610-01B']
    assert not any(m['text'] == 'OUTPUT' and m['symbol'] != '関連' for m in sec['marks'])            # 展開接続図の OUTPUT は強調しない（「関連」は viewer に出さない区分）
    assert not any(s['item'] == '端末1｜機器符号' for s in row['shapes'])
    assert [(s['kind'], s['item']) for s in row['shapes']] == [('lines', '図面の対応｜展開接続図')]   # 引出線だけ（MASTER 側の M65219 の記号・芯線・端末の図形は描かない）
