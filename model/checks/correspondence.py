"""項目グループ「図面の対応」（一覧表・製作図・線番設定表・展開接続図）のセル。"""

from ..cell_values import SEP, values as _values
from ..symbols import NG, OK, UNREAD, WEAK
from .cell import Cell
from .items import B_BY_WNO, B_MATCH, B_MISSING, B_UNREAD
from .occurrences import schematic_names


def correspondence_cells(ctx, row, ch, list_name, pick):
    """図面の対応（一覧表・製作図・線番設定表・展開接続図）のセル。線番設定表は3つの比較（図面・記載・注記の製作図）に分ける。"""
    cable = row['ケーブル番号']
    list_cell = Cell('一覧表').add('一覧表', OK, f'{list_name} 行{row["行"]}').source(list_name)
    fab_cell = Cell('製作図').value('一覧表', SEP.join(ch['fab_patterns']))
    if not ch['fab_patterns']:
        fab_cell.note = '製作図パターンが空'
    elif ch['fab_problem'] is None:
        names = '、'.join(d['drawing_number'] for d in ch['fabs'])
        fab_cell.add('製作図', OK, f'パターン {len(ch["fab_patterns"])}件が各1件に当たる（{names}）').value('製作図', names)
        fab_cell.source(*(d['drawing_number'] for d in ch['fabs']))
    else:
        used = '、'.join(d['drawing_number'] for d in ch['fabs'])
        fab_cell.add('製作図', NG, f'パターン {ch["fab_problem"]}' + (f'（照合には {used} を使う）' if used else ''))
        if used:
            fab_cell.value('製作図', used)
        fab_cell.source(*(d['drawing_number'] for d in ch['fabs']))

    w_fig, w_row, w_note = Cell('線番設定表 図面の特定'), Cell('線番設定表 記載'), Cell('線番設定表 注記の製作図')
    wire_names = '、'.join(d['drawing_number'] for d in ch['wires']) if ch['wire_ok'] else ''
    if not ch['fab_ok']:
        for c in (w_fig, w_row, w_note):
            c.note = '製作図の図面が特定できない'
    elif ch['wire_by_wno']:
        w_fig.add('線番設定表', WEAK, f'{B_BY_WNO}（{wire_names}）').value('線番設定表', wire_names).source(*(d['drawing_number'] for d in ch['wires']))
        w_row.source(*(d['drawing_number'] for d in ch['wires']))
        w_row.add('線番設定表', OK, f'{len(ch["mine"])}行').value('線番設定表', f'{len(ch["mine"])}行')
        w_note.source(*(d['drawing_number'] for d in ch['wires']))
        w_note.note = '製作図の注記に線番設定表が無い（W No. 列で特定した表の注記の製作図は比べない）'
    elif not ch['notes']:
        for c in (w_fig, w_row, w_note):
            c.note = '製作図の注記に線番設定表が無い'
    else:
        w_fig.value('製作図', '、'.join(ch['notes']))
        if ch['wire_ok']:
            w_fig.add('線番設定表', OK, f'パターン {"、".join(ch["notes"])} が各1件に当たる（{wire_names}）')
            w_fig.value('線番設定表', wire_names).source(*(d['drawing_number'] for d in ch['wires']))
            w_row.source(*(d['drawing_number'] for d in ch['wires']))
            if ch['mine']:
                w_row.add('線番設定表', OK, f'{len(ch["mine"])}行').value('線番設定表', f'{len(ch["mine"])}行')
            else:
                w_row.add('線番設定表', NG, f'{wire_names} に {cable} の行が無い')
            wire_fab = [p for d in ch['wires'] for p in d['wire_notes']]
            w_note.source(*(d['drawing_number'] for d in ch['wires']))
            w_note.value('一覧表', SEP.join(ch['fab_patterns'])).value('線番設定表', SEP.join(wire_fab))
            if not wire_fab:
                w_note.note = '線番設定表の注記に製作図が無い'
            elif set(wire_fab) & set(ch['fab_patterns']):
                w_note.add('線番設定表', OK, f'{B_MATCH}（{"、".join(wire_fab)}）')
            else:
                w_note.add('線番設定表', NG, f'線番設定表の注記 {"、".join(wire_fab)} ≠ 一覧表 {"、".join(ch["fab_patterns"])}')
        else:
            w_fig.add('線番設定表', NG, f'パターン {ch["wire_problem"]}')
            w_row.note = w_note.note = '線番設定表の図面が特定できない'
            w_fig.source(*(d['drawing_number'] for d in ch['wires']))

    sch_cell = Cell('展開接続図').value('一覧表', SEP.join(_values(row.get('接続図パターン'))))
    patterns = _values(row.get('接続図パターン'))
    if not ctx.schematics_read:
        sch_cell.note = '展開接続図の図面が読み取られていない（入力ファイルに含まれていない）'
    elif not patterns:
        sch_cell.note = '接続図パターンが空'
    else:
        names = schematic_names(ctx, patterns)
        if not names:
            sch_cell.add('展開接続図', NG, f'入力ファイルに含まれていない（パターン {"、".join(patterns)}: 0件）')
        else:
            read = [n for n in names if ctx.by_name_405[n].get('schematic') is not None]
            unreadable = [n for n in read if ctx.by_name_405[n]['schematic']['error'] or ctx.by_name_405[n]['schematic']['no_text']]
            sch_cell.source(*names).value('展開接続図', '、'.join(names))
            if pick is not None:
                sch_cell.add('展開接続図', OK, f'{pick["drawing"]["drawing_number"]} に出現あり（{pick["occ"]["how"]}）')
            elif unreadable and len(unreadable) == len(read):
                sch_cell.add('展開接続図', UNREAD, f'{B_UNREAD}（{"、".join(unreadable)} は文字が無い・読めない図面）')
            elif not read:
                sch_cell.add('展開接続図', UNREAD, f'{B_UNREAD}（{"、".join(names)}）')
            else:
                sch_cell.add('展開接続図', NG, f'{B_MISSING}（{"、".join(names)} に {cable} の出現が無い）')
    return {'一覧表': [list_cell], '製作図': [fab_cell], '線番設定表': [w_fig, w_row, w_note], '展開接続図': [sch_cell]}
