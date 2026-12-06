"""項目グループ「端末1・2」（ユニット・モジュール・機器符号）のセル。線番設定表・展開接続図・製作図の3つの根拠を比べ、読めない端末は近くの文字で補う。"""

from ..cell_values import codes as _codes, nfkc_squash as _nfkc_squash, SEP, side as _side, values as _values
from ..symbols import NA, NG, OK, SEVERITY, UNREAD, WEAK
from .cell import Cell, lightest
from .context import wire_where
from .items import (B_APPROX, B_DEVICE, B_DEVICE_APPROX, B_DIRECTION, B_EMPTY, B_FAB_SAME_CODE, B_GND, B_GND_EXCLUDED, B_MATCH,
                    B_NEAR_PREFIX, B_NEAR_TEXT, B_NEARBY, B_NO_ROW, B_OTHER_UNIT, B_PAREN_MISMATCH, B_REGION, B_REGION_APPROX, B_UNREAD)
from .keys import code_match, module_key, module_tokens, paren_words, term_match, unit_key, unit_kind
from .occurrences import side_evidence


def _unit_405_found(ctx, u, m, ev, gnd):
    """展開接続図で、ユニット名 u（＋モジュール m）が端末の位置に当たるか。上から順に、最初に決まったもの。

    Returns: (記号, 根拠, ユニットを決めた文字 または None)
    """
    want = {u} | ({u + m} if m else set())
    for n in ev['regions']:
        if unit_key(n) in want:
            return OK, f'{B_REGION}（{n}）', n
    for n in ev['regions']:
        if unit_key(n).startswith(u):
            return WEAK, f'{B_REGION_APPROX}（{n}）', n
    for t in ev['devices']:
        if unit_key(t) in want:
            return WEAK, f'{B_DEVICE}（{t}）', t
    for t in ev['devices']:
        if len(u) >= 3 and unit_key(t).startswith(u):
            return WEAK, f'{B_DEVICE_APPROX}（{t}）', t
    # 最終判断: 機器符号のラベルの近くにある、一覧表に出てくるユニット名のラベルのうち最も近いもの
    near = [(dist, first, full) for first, (dist, full) in ev['nearby'].items() if unit_key(first) in ctx.unit_keys]
    nearest = min(near) if near else None
    if nearest and unit_key(nearest[1]) in want:
        return WEAK, f'{B_NEARBY}（{nearest[1]}、{nearest[0]:.0f}）', nearest[2]
    if gnd:
        return NA, B_GND_EXCLUDED, None
    # 最も近いのは別のユニット名でも、近傍（NEAR_LABEL_DIST 以内）にこの端末自身のユニット名があれば △（M39011 の BH34: 別ケーブルの TH01 のほうが近い）
    own = [x for x in near if unit_key(x[1]) in want]
    if own:
        d = min(own)
        return WEAK, f'{B_NEARBY}（{d[1]}、{d[0]:.0f}）', d[2]
    detail = [f'端末を含む領域: {"、".join(ev["regions"][:4]) or "なし"}']
    if ev['devices']:
        detail.append(f'機器: {"、".join(ev["devices"][:4])}')
    if nearest:
        detail.append(f'最も近いユニット名: {nearest[1]}（{nearest[0]:.0f}）')
    return NG, '合わない（' + '／'.join(detail) + '）', None


def _unit_405_one(ctx, uv, m, ev, gnd):
    """展開接続図で、一覧表のユニット名 uv（＋モジュール m）が端末の位置に当たるか（`_unit_405_found`）。

    決まった文字（領域名・機器・近傍）と一覧表の名前の**両方に括弧の語**があり共通の語が無いときは、ユニットが違う（DC PS1 (SLAVE) と DC PS1 R1(MASTER)）ので ×。
    Returns: (記号, 根拠, ユニットを決めた文字 または None, 括弧の語が違って × にしたときの決まった文字〈そうでなければ ''〉)"""
    sym, basis, text = _unit_405_found(ctx, unit_key(uv), m, ev, gnd)
    if sym in (OK, WEAK) and text:
        lw, nw = paren_words(uv), paren_words(text)
        if lw and nw and not (lw & nw):
            return NG, f"合わない（{B_PAREN_MISMATCH}: {'・'.join(sorted(lw))} ≠ {'・'.join(sorted(nw))}。{text}）", None, text
    return sym, basis, text, ''


def terminal_cells(ctx, row, i, sel, mine, pick, fabs=(), fab_ok=False):
    """端末 i（1・2）の ユニット・モジュール・機器符号 のセル。fabs・fab_ok は解決した製作図（機器符号を製作図の文字とも比べる）。"""
    unit_cell, mod_cell, code_cell = Cell(f'端末{i} ユニット'), Cell(f'端末{i} モジュール'), Cell(f'端末{i} 機器符号')
    units = _values(row.get(f'端末{i}_ユニット'))
    module = row.get(f'端末{i}_モジュール') or ''
    m = module_key(module)
    codes = _codes(row.get(f'端末{i}_機器符号'))
    gnd = 'GND' in _nfkc_squash(row.get(f'端末{i}_機器符号'))
    unit_cell.value('一覧表', SEP.join(units))
    mod_cell.value('一覧表', module)
    code_cell.value('一覧表', SEP.join(codes))
    _compare_wire_table(unit_cell, mod_cell, code_cell, i, sel, mine, units, m, codes)
    if pick is not None:
        for c in (unit_cell, mod_cell, code_cell):
            c.source(pick['drawing']['drawing_number'])
        _compare_schematic_code(code_cell, pick, i, codes, gnd)
        _compare_schematic_unit(ctx, unit_cell, mod_cell, code_cell, pick, i, units, m, codes, gnd)
    _compare_fab_drawing(code_cell, codes, fabs, fab_ok)
    _finish(unit_cell, mod_cell, code_cell, units, m, codes)
    return unit_cell, mod_cell, code_cell


def _compare_wire_table(unit_cell, mod_cell, code_cell, i, sel, mine, units, m, codes):
    """線番設定表（選んだ行の、この端末に対応する接続先）とユニット・モジュール・機器符号を比べる。"""
    if mine:
        for c in (unit_cell, mod_cell, code_cell):
            c.source(*(sorted({x['drawing']['drawing_number'] for x in sel}) or sorted({d['drawing_number'] for d, _ in mine})))
        if not sel:
            where = '、'.join(f'表{r["表"]} 行{r["行"]}' for _d, r in mine[:6])
            if units:
                unit_cell.add('線番設定表', NG, f'{B_NO_ROW}（このケーブルの行: {where}）')
            if codes:
                code_cell.add('線番設定表', NG, f'{B_NO_ROW}（このケーブルの行: {where}）')
        else:
            unit_kinds, mod_marks, code_marks, shown = [], [], [], []
            for x in sel:
                unit, term = x['sides'][_side(x['orient'], i)]
                shown.append(f'{unit}{" " + term if term else ""}（{wire_where(x)}）')
                if units:
                    unit_kinds.append((unit_kind(unit, units), wire_where(x), unit))
                if m:
                    tokens = module_tokens(unit)
                    if m in tokens:
                        mod_marks.append((OK, wire_where(x)))
                    elif tokens:
                        mod_marks.append((NG, wire_where(x) + f'（{"、".join(sorted(tokens))}）'))
                if term and codes:
                    code_marks.append((OK if term_match(term, codes) else NG, wire_where(x), term))
            unit_cell.value('線番設定表', ' ／ '.join(shown))
            code_cell.value('線番設定表', ' ／ '.join(f'{x["sides"][_side(x["orient"], i)][1]}' for x in sel
                                                      if x['sides'][_side(x["orient"], i)][1]))
            if unit_kinds:
                best = lightest(unit_kinds, key=lambda k: {'一致': 0, '近似': 1, '': 2}[k[0]])
                sym = {'一致': OK, '近似': WEAK, '': NG}[best[0]]
                unit_cell.add('線番設定表', sym, f'{ {"一致": B_MATCH, "近似": B_APPROX, "": "合わない"}[best[0]] }（{best[1]} {best[2]}）')
            if mod_marks:
                best = lightest(mod_marks, key=lambda k: SEVERITY[k[0]])
                mod_cell.add('線番設定表', best[0], f'{"一致" if best[0] == OK else "別のモジュール"}（{best[1]}）')
            if code_marks:
                best = lightest(code_marks, key=lambda k: SEVERITY[k[0]])
                code_cell.add('線番設定表', best[0], f'{B_MATCH if best[0] == OK else "合わない"}（端子台 {best[2]}、{best[1]}）')


def _compare_schematic_code(code_cell, pick, i, codes, gnd):
    """展開接続図の端のコネクタ名・機器名と、一覧表の機器符号を比べる。"""
    orient = pick['orient']
    side = orient['sides'][i]
    names = orient['names'][side]
    code_cell.value('展開接続図', SEP.join(dict.fromkeys(names)))
    if codes:
        if not orient['names']['-'] and not orient['names']['+']:
            code_cell.add('展開接続図', UNREAD, f'{B_UNREAD}（端のコネクタ名・機器名が取れない）')
        elif not names:
            code_cell.add('展開接続図', UNREAD, f'{B_UNREAD}（この側の端のコネクタ名・機器名が取れない）')
        elif orient['match'][i]:
            code_cell.add('展開接続図', OK, B_GND if gnd else B_MATCH)
        else:
            code_cell.add('展開接続図', NG, f'合わない（{"、".join(dict.fromkeys(names))}）')


def _compare_schematic_unit(ctx, unit_cell, mod_cell, code_cell, pick, i, units, m, codes, gnd):
    """展開接続図の端末の位置（領域・機器・近傍）と、一覧表のユニット・モジュールを比べる。ユニットが別（括弧の語が違う）なら、その端の端子は採らない（機器符号を ×）。

    ユニットを決めた文字は `unit_cell.decided` に残す（viewer の強調が使う。照合を二重にしない）。"""
    orient, occ = pick['orient'], pick['occ']
    side = orient['sides'][i]
    ev = side_evidence(occ, side)
    shown = [n for n in (ev['regions'][:3] + ev['devices'][:3]) if n]
    unit_cell.value('展開接続図', '／'.join(shown))
    decided = []
    if units:
        if not orient['known']:
            unit_cell.add('展開接続図', UNREAD, B_DIRECTION)
            mod_cell.add('展開接続図', UNREAD, B_DIRECTION)
        elif not ev['labelled'] and not ev['regions']:
            unit_cell.add('展開接続図', UNREAD, f'{B_UNREAD}（端末のラベルが取れない）')
            mod_cell.add('展開接続図', UNREAD, f'{B_UNREAD}（端末のラベルが取れない）')
        else:
            other_units = []
            for uv in units:
                sym, basis, text, other = _unit_405_one(ctx, uv, m, ev, gnd)
                other_units.append(other)
                unit_cell.add('展開接続図', sym, basis if len(units) == 1 else f'{uv}: {basis}')
                if text:
                    decided.append(text)
                    unit_cell.decided.append((sym, text))
            if other_units and all(other_units):
                # ユニットの値がすべて「括弧の中が違う」で ×＝この端は別のユニット（DC PS1 (SLAVE) の端末に MASTER の OUTPUT）。端子も採らない
                code_cell.other_unit = True
                if codes:
                    code_cell.remove_comparisons(lambda x: x[0] == '展開接続図')
                    code_cell.add('展開接続図', NG, f"{B_OTHER_UNIT}（{'、'.join(dict.fromkeys(other_units))}）")
            if m:
                title = pick['title']
                if any(m in _nfkc_squash(t) for t in decided) or (decided and m in _nfkc_squash(title)):
                    mod_cell.add('展開接続図', OK, '一致（ユニットの文字）' if any(m in _nfkc_squash(t) for t in decided)
                                 else '一致（図面タイトル）')
                elif any('*' in t for t in decided):
                    # 図面のユニット名の `*`（`TMP CONTR **`）はモジュールの伏せ字。文字数はモジュールと一致しないことがあるので、数は問わない
                    mod_cell.add('展開接続図', OK, '一致（ユニットの文字のワイルドカード）')
                elif decided:
                    others = set().union(*(module_tokens(t) for t in decided))
                    if others:
                        mod_cell.add('展開接続図', NG, f'別のモジュール（{"、".join(sorted(others))}）')
                    else:
                        mod_cell.add('展開接続図', UNREAD, f'モジュールの記載が見つからない（{"、".join(decided)}）')
                elif unit_cell.symbol == UNREAD:
                    mod_cell.add('展開接続図', UNREAD, B_UNREAD)


def _compare_fab_drawing(code_cell, codes, fabs, fab_ok):
    """ケーブル製作図（機器符号は、製作図の文字1つ全体と一致するか。部品種別のような部分一致にはしない）と比べる。"""
    # 製作図の多くは機器符号を書かない様式なので、無いことは不整合の根拠にしない: すべて見つかれば ○、そうでなければ比較しない。
    if codes and fab_ok and fabs:
        texts = [t for d in fabs for t, _ in d.get('fab_text_refs', [])]
        if all(code_match(c, texts) for c in codes):
            code_cell.source(*(d['drawing_number'] for d in fabs))
            code_cell.value('製作図', '、'.join(codes))
            code_cell.add('製作図', OK, B_MATCH)
            # 製作図に同じ機器符号があれば、展開接続図の × は根拠の弱い一致 △ にする（別のユニットの端子は、端子を採らない × なので除く）
            for x in code_cell.remove_comparisons(lambda x: x[0] == '展開接続図' and x[1] == NG and B_OTHER_UNIT not in x[2]):
                code_cell.add('展開接続図', WEAK, f'{B_FAB_SAME_CODE}（{x[2]}）')


def _finish(unit_cell, mod_cell, code_cell, units, m, codes):
    """一覧表の値が空の項目は比較を捨てて理由を `一覧表の値が空` にし、比較が1つも無い項目には理由を付ける。"""
    if not units:
        unit_cell.clear(B_EMPTY)
    if not m:
        mod_cell.clear(B_EMPTY)
    if not codes:
        code_cell.clear(B_EMPTY)
    if not unit_cell.comparisons and not unit_cell.note:
        unit_cell.note = '根拠となる図面が無い'
    if not mod_cell.comparisons and not mod_cell.note:
        mod_cell.note = '根拠が無い'
    if not code_cell.comparisons and not code_cell.note:
        code_cell.note = '根拠が無い'


def near_text_hints(row, i, pick, unit_cell, mod_cell, code_cell):
    """端末 i のユニット・モジュール・機器符号が「？ 読めない」のとき、展開接続図の**このケーブルのすべての出現**のケーブル記号の中心から半径内
    （`schematic.reader.NEAR_TEXT_RADIUS`）に、一覧表の値と同じ文字（完全一致。NFKC・空白・大小文字を無視。`GND` を含む値は除く）があれば、
    そのセルの展開接続図の「？」の比較を「近くに同じ文字」の △（一致だが根拠が弱い）に置き換え、viewer 用に `cell.near` へ入れる。
    同じ文字（基準点）が複数の出現から見つかったら最も近い距離。照合に使わない出現（`#1780` のような `]` 形の記号）の近くも探す。

    ユニット・モジュールにはさらに2つ（括弧の語が食い違う文字は当てない）:
    ・ユニットまたはモジュールが ？ で、モジュールがあるとき、`接続先＋モジュール` に**前方一致**する文字（括弧の補足を除いて比べる。`DC PS1 (MASTER)`＋`R1` と `DC PS1 R1(MASTER) (GEXUS15)`）
      があれば、その ？ を `近くに前方一致の文字` の △ にする。
    ・ユニットの展開接続図の比較が × のとき（括弧の語の食い違いによる × は除く）、`接続先` または `接続先＋モジュール` に**括弧を除いて一致**する文字があれば、その × を
      `近くに同じ文字（…。元の根拠）` の △ にする。複数のユニットの値は、その × を出した値ごとに探す。`接続先＋モジュール` で当たったときは、モジュールに展開接続図の比較が無ければそれも △。"""
    if pick is None:
        return
    best = {}
    for occ in pick['drawing']['schematic']['occurrences']:
        if occ['cable'] != row['ケーブル番号']:
            continue
        for t in occ.get('_near_texts') or []:
            if t['anchor'] not in best or t['dist'] < best[t['anchor']]['dist']:
                best[t['anchor']] = t
    near = sorted(best.values(), key=lambda t: t['dist'])
    if not near:
        return
    for cell, field, getter in ((unit_cell, f'端末{i}_ユニット', _values), (mod_cell, f'端末{i}_モジュール', _values), (code_cell, f'端末{i}_機器符号', _codes)):
        if cell.symbol != UNREAD:
            continue
        found = []
        for value in getter(row.get(field)):
            key = _nfkc_squash(value)
            if not key or 'GND' in key:
                continue
            found += [t for t in near if _nfkc_squash(t['text']) == key and t not in found]
        if found:
            cell.remove_comparisons(lambda x: x[0] == '展開接続図' and x[1] == UNREAD)
            for t in found:
                cell.add('展開接続図', WEAK, f"{B_NEAR_TEXT}（{t['text']}、距離 {round(t['dist'])}）")
                cell.add_near(t['text'], t['anchor'])
    _near_unit_hints(row, i, near, unit_cell, mod_cell)


def _near_unit_hints(row, i, near, unit_cell, mod_cell):
    """`near_text_hints` のユニット・モジュールの2つの規則（接続先＋モジュールの前方一致 ？→△、括弧を除いた一致 ×→△）。"""
    units = _values(row.get(f'端末{i}_ユニット'))
    m = module_key(row.get(f'端末{i}_モジュール') or '')

    def texts(u, concat_only, exact):
        """一覧表のユニット名 u に当たる近くの文字（括弧の語が食い違うものを除く）。Returns: [(文字, 接続先＋モジュールで当たったか)]。"""
        key = unit_key(u)
        if not key or 'GND' in key:
            return []
        lw = paren_words(u)
        out = []
        for t in near:
            nk, nw = unit_key(t['text']), paren_words(t['text'])
            if lw and nw and not (lw & nw):
                continue
            by_concat = bool(m) and (nk == key + m if exact else nk.startswith(key + m))
            by_unit = not concat_only and nk == key
            if by_concat or by_unit:
                out.append((t, by_concat))
        return out

    def swap(cell, drop, found, word, prefix, note=''):
        cell.remove_comparisons(lambda x: x in drop)
        for t, _ in found:
            cell.add('展開接続図', WEAK, f"{prefix}{word}（{t['text']}、距離 {round(t['dist'])}{note}）")
            cell.add_near(t['text'], t['anchor'])

    # ？ のユニット・モジュール: 接続先＋モジュールに前方一致する文字
    if m and UNREAD in (unit_cell.symbol, mod_cell.symbol):
        found = [x for u in units for x in texts(u, True, False)]
        for cell in (unit_cell, mod_cell):
            if found and cell.symbol == UNREAD:
                swap(cell, [x for x in cell.comparisons if x[0] == '展開接続図' and x[1] == UNREAD], found, B_NEAR_PREFIX, '')
    # × のユニット: 括弧を除いて一致する文字（× を出した値ごと）
    ng = [x for x in unit_cell.comparisons if x[0] == '展開接続図' and x[1] == NG and B_PAREN_MISMATCH not in x[2]]
    by_concat = []
    for x in ng:
        for u in units:
            if len(units) == 1 or x[2].startswith(f'{u}: '):
                found = texts(u, False, True)
                if found:
                    prefix = '' if len(units) == 1 else f'{u}: '
                    swap(unit_cell, [x], found, B_NEAR_TEXT, prefix, '。' + (x[2][len(prefix):] if prefix else x[2]))
                    by_concat += [t for t, c in found if c]
    if by_concat and not any(k == '展開接続図' for k, _s, _b in mod_cell.comparisons):
        for t in by_concat:
            mod_cell.add('展開接続図', WEAK, f"{B_NEAR_TEXT}（{t['text']}、距離 {round(t['dist'])}）")
            mod_cell.add_near(t['text'], t['anchor'])
