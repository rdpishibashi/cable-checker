"""芯線を端点でたどり、両端のコネクタ枠（ピン番号・コネクタ名）・端子の円・接地記号を読む。
"""
import math
import re

from .geometry import is_dashed


def axis_rects(g, min_size=2.0, max_size=80.0):
    """軸に平行な線分4本で閉じる矩形（コネクタの枠・端子台など）。(x0, y0, x1, y1) の一覧。"""
    hs, vs = [], []
    for s in g.segs:
        if is_dashed(s):
            continue
        if abs(s.a[1] - s.b[1]) < 0.02:
            hs.append((min(s.a[0], s.b[0]), max(s.a[0], s.b[0]), s.a[1]))
        elif abs(s.a[0] - s.b[0]) < 0.02:
            vs.append((min(s.a[1], s.b[1]), max(s.a[1], s.b[1]), s.a[0]))
    vby = {}
    for lo, hi, x in vs:
        vby.setdefault(round(x, 1), []).append((lo, hi))

    def vcover(x, y0, y1):
        for key in (round(x, 1), round(x + 0.1, 1), round(x - 0.1, 1)):
            for lo, hi in vby.get(key, ()):
                if lo <= y0 + 0.05 and hi >= y1 - 0.05:
                    return True
        return False
    groups = {}
    for lo, hi, y in hs:
        if min_size <= hi - lo <= max_size:
            groups.setdefault((round(lo, 1), round(hi, 1)), []).append(y)
    rects = set()
    for (x0, x1), ys in groups.items():
        ys = sorted(set(round(y, 2) for y in ys))
        for i, ya in enumerate(ys):
            for yb in ys[i + 1:]:
                if yb - ya > max_size:
                    break
                if yb - ya >= min_size and vcover(x0, ya, yb) and vcover(x1, ya, yb):
                    rects.add((x0, ya, x1, yb))
                    break       # ya から見て最初に閉じる矩形だけ
    return sorted(rects)


NARROW_MAX = 15.0      # 細長い枠の短辺の上限
NARROW_LONG_MAX = 400.0  # 細長い枠の長辺の上限（EE6889-635-01A の CND1・CNSEN4 は 幅 9 × 長さ 386。実データの細長い枠は最長 386）


def narrow_rects(g, min_size=2.0, short_max=NARROW_MAX, long_max=NARROW_LONG_MAX, plain_max=60.0):
    """`axis_rects` の上限（plain_max）を超える、細長い矩形のコネクタ枠。(x0, y0, x1, y1) の一覧。

    多ピンのコネクタは、幅 9 × 高さ 175 のような細長い1つの枠で描かれる（EE6888-604-01A の CNESCD・CN1）。
    短辺が short_max 以下・長辺が plain_max 超〜long_max 以下のものだけを返す。どちらの向きの枠も返すので、
    芯線との向きの関係（直交する枠だけを端末にする）は `terminal_at` が見る。"""
    out = []
    for r in axis_rects(g, min_size, long_max):
        w, h = r[2] - r[0], r[3] - r[1]
        if min(w, h) <= short_max and max(w, h) > plain_max:
            out.append(r)
    return out


# 芯線をたどるとき、次の線分に認める最小の長さ。芯線の途中の小さな段差（縦の線分。EE6888-637-01A の M39065 は高さ 1.0）を越えるため、
# 実データで結果が変わらない範囲（0.0〜0.9 で M39065 の1件だけ）のうち、余裕をとって 0.5 にする
MIN_CHAIN_LENGTH = 0.5


def _terminal_circles(g):
    """端子の大きさ（直径 `TERMINAL_CIRCLE_MIN`〜`TERMINAL_CIRCLE_MAX`）の CIRCLE の一覧（図面ごとに一度だけ作る）。"""
    if g.tcircles is None:
        g.tcircles = [c for c in g.curves if c.kind == 'CIRCLE' and TERMINAL_CIRCLE_MIN <= c.size[0] <= TERMINAL_CIRCLE_MAX]
    return g.tcircles


def _on_terminal_circle(g, P, tol=0.3):
    return any(abs(math.dist(P, c.center) - c.size[0] / 2) < tol for c in _terminal_circles(g))


def trace_wire(g, grid, k, start_pt=None, max_steps=60):
    """芯線 k を両方向に端点でつながる線分でたどり、両端点と経路を返す。分岐点で止める。

    **端子の円（直径 1.9〜4.2）の縁に着いたら止める**（理由 `'circle'`）。端子の円 `⊘` は縁から外へ斜線が伸びる記号で（EE6892-610-01B の
    DC PS1 の OUTPUT）、止めないと斜線に乗り移り、端末（円・名前・ピン）が読めない。

    Returns: [(端点, 止まった理由, 経路の線分番号)] × 2
    """
    s = g.segs[k]
    out = []
    for cur, other in ((s.a, s.b), (s.b, s.a)):
        path = [k]
        used = {k}
        reason = 'end'
        for _ in range(max_steps):
            if _on_terminal_circle(g, cur):
                reason = 'circle'
                break
            nxt = []
            for j in grid.near(cur, 0.2):
                if j in used:
                    continue
                t = g.segs[j]
                if is_dashed(t) != is_dashed(s):
                    continue
                if math.dist(t.a, cur) < 0.08:
                    nxt.append((j, t.b))
                elif math.dist(t.b, cur) < 0.08:
                    nxt.append((j, t.a))
            # 同じ色の線を優先（コネクタの矢じりなど別の色の短い線に入らない）
            same = [(j, q) for j, q in nxt if g.segs[j].color == s.color and g.segs[j].length > MIN_CHAIN_LENGTH]
            if len(same) == 1:
                j, cur = same[0]
                path.append(j)
                used.add(j)
                continue
            if len(same) > 1:
                reason = 'branch'
            break
        out.append((cur, reason, path))
    return out


def text_in(g, box, pad=0.0):
    x0, y0, x1, y1 = box
    return [t for t in g.txts if x0 - pad <= t.cx <= x1 + pad and y0 - pad <= t.cy <= y1 + pad]


def _belongs_to_stacked_frame(t, r, frames, horiz):
    """文字 t（枠 r のコネクタ名の候補）が、r のすぐ上（縦の芯線なら左）に積まれた別の枠の中の高さ（縦なら横位置）にあるか。あれば、その枠の名前。"""
    x0, y0, x1, y1 = r
    for o in frames:
        if o == r:
            continue
        if horiz:
            if o[1] >= y1 - 0.5 and o[1] - y1 < 2 and o[0] < x1 and o[2] > x0 and o[1] <= t.cy <= o[3]:
                return True
        elif o[2] <= x0 + 0.5 and x0 - o[2] < 2 and o[1] < y1 and o[3] > y0 and o[0] <= t.cx <= o[2]:
            return True
    return False


def _opposite_side_label(g, r, E, horiz):
    """芯線と反対側の、枠と同じ高さ（縦の芯線なら同じ横位置）にある最も近い文字。枠の中の文字は除く。無ければ None。"""
    x0, y0, x1, y1 = r
    best = None
    for t in g.txts:
        if x0 <= t.cx <= x1 and y0 <= t.cy <= y1:
            continue
        if horiz:
            if not y0 <= t.cy <= y1:
                continue
            gap = (x0 - t.x1) if abs(E[0] - x1) < abs(E[0] - x0) else (t.x0 - x1)
        else:
            if not x0 <= t.cx <= x1:
                continue
            gap = (y0 - t.y1) if abs(E[1] - y1) < abs(E[1] - y0) else (t.y0 - y1)
        if -0.5 <= gap < 4 and (best is None or gap < best[0]):
            best = (gap, t)
    return best[1] if best else None


def terminal_at(g, rects, E, wire_dir, narrow=()):
    """芯線の端点 E のコネクタ枠（E が枠の辺から 1.5 以内）、ピン番号、コネクタ名。

    narrow は `narrow_rects()` の細長い枠。**芯線に直交する向きの枠だけ**を候補に加える（横の芯線なら縦長の枠）。
    芯線に沿う細長い枠は、芯線の途中に置いた配線名の枠（`CM12` など）で、端末ではない。

    コネクタ名は、枠のすぐ上（縦の芯線なら左）の文字。ただし ①その文字が、すぐ上（縦なら左）に積まれた**別の枠**と同じ高さ（縦なら同じ横位置）にあれば、
    その枠の名前なので採らない（EE6892-610-01B の CN2 の上の `HV INPUT`）。②名前が無いときは、芯線と反対側にある、枠と同じ高さ（縦なら同じ横位置）の文字を名前にする
    （CN2 は枠の左、CN15 は枠の下に書かれている）。②は①で外したときと、枠の上に文字が無いときだけ（常に優先すると、ピンの信号名や色ラベルを名前にしてしまう）。"""
    horiz_wire = abs(wire_dir[0]) > abs(wire_dir[1])
    all_rects = list(rects) + list(narrow)
    rects = list(rects) + [r for r in narrow if ((r[3] - r[1]) > (r[2] - r[0])) == horiz_wire]
    best = None
    for r in rects:
        x0, y0, x1, y1 = r
        if not (x0 - 1.5 <= E[0] <= x1 + 1.5 and y0 - 1.5 <= E[1] <= y1 + 1.5):
            continue
        area = (x1 - x0) * (y1 - y0)
        if best is None or area < best[0]:
            best = (area, r)
    if not best:
        return circle_terminal(g, E) or gnd_terminal(g, E)
    r = best[1]
    x0, y0, x1, y1 = r
    horiz = abs(wire_dir[0]) > abs(wire_dir[1])
    inside = text_in(g, r)
    # ピン番号: 枠の中で、芯線の延長線上（横の芯線なら同じ高さ）に最も近い文字
    pin, pin_t = None, None
    if inside:
        key = (lambda t: abs(t.cy - E[1])) if horiz else (lambda t: abs(t.cx - E[0]))
        cand = min(inside, key=key)
        row = (cand.y1 - cand.y0) if horiz else (cand.x1 - cand.x0)
        if key(cand) <= max(1.5, 0.6 * row):
            pin = cand.s
            pin_t = cand
    # コネクタ名: 枠の外で、枠のすぐ上（縦の芯線なら左）にある文字
    name = None
    cands = []
    for t in g.txts:
        if x0 <= t.cx <= x1 and y0 <= t.cy <= y1:
            continue
        if horiz:      # 枠の上
            if t.y0 >= y1 - 0.5 and t.y0 - y1 < 4 and t.x0 < x1 + 2 and t.x1 > x0 - 6:
                cands.append((t.y0 - y1, t))
        else:          # 枠の左（90°の文字）または上
            if t.x1 <= x0 + 0.5 and x0 - t.x1 < 4 and t.y0 < y1 + 2 and t.y1 > y0 - 6:
                cands.append((x0 - t.x1, t))
    name_pt, name_t = None, None
    if cands:
        # 枠からの距離が同じなら、枠の中心に近い文字（`INPUT` の枠の上に `INPUT` と `CP(25A)` が並ぶ図面）
        centre = (lambda t: abs(t.cx - (x0 + x1) / 2)) if horiz else (lambda t: abs(t.cy - (y0 + y1) / 2))
        nt = min(cands, key=lambda c: (round(c[0], 1), centre(c[1])))[1]
        if not _belongs_to_stacked_frame(nt, r, all_rects, horiz):
            name, name_pt, name_t = nt.s, (nt.cx, nt.cy), nt
    if name is None:
        nt = _opposite_side_label(g, r, E, horiz)
        if nt is not None:
            name, name_pt, name_t = nt.s, (nt.cx, nt.cy), nt
    return {'rect': r, 'pin': pin, 'connector': name, 'kind': 'box', 'name_pt': name_pt, 'pin_t': pin_t, 'name_t': name_t}


TERMINAL_CIRCLE_MAX = 4.2   # 端子円の直径の上限（コネクタの円は直径 3.98 のものがある）
TERMINAL_CIRCLE_MIN = 1.9   # 芯線の途中で止める端子円の直径の下限（接続点の黒丸 0.5〜1.0 は除く）


def clip_at_terminal_circle(g, E, side, horiz, box, tol=0.3):
    """芯線の端 E より手前（ケーブル記号 box の側）に、線の上に載った端子円があれば、その円の縁（記号に向いた側）を端として返す。無ければ E。

    コネクタの円が、記号から端子台まで通る1本の長い線の途中に載る図がある（EE6888-604-01A の M74006: CNHV- の円から CNHVA- の円までが
    HV- から TB1 まで続く1本の線の一部）。線の端まで進むと、ケーブルの端末ではなく先の端子台（TB1）を拾うので、記号から外へ向かって
    最初に出会う端子円で止める。side は '-'（記号の左／下）か '+'（右／上）、horiz は芯線が横向きか。"""
    x0, y0, x1, y1 = box
    along = 0 if horiz else 1                 # 芯線に沿う軸
    lo, hi = (x0, x1) if horiz else (y0, y1)
    found = []
    for c in g.curves:
        d = c.size[0]
        if c.kind != 'CIRCLE' or not (TERMINAL_CIRCLE_MIN <= d <= TERMINAL_CIRCLE_MAX):
            continue
        if abs(c.center[1 - along] - E[1 - along]) > tol:
            continue
        a = c.center[along]
        if side == '-' and E[along] - tol <= a < lo:
            found.append((-a, a + d / 2))
        elif side == '+' and hi < a <= E[along] + tol:
            found.append((a, a - d / 2))
    if not found:
        return E
    edge = min(found)[1]
    return (edge, E[1]) if horiz else (E[0], edge)


def circle_terminal(g, E):
    """芯線の端が小さな円（端子台の端子・ブレーカーの極）に触れるとき、端子番号と機器名。

    端子番号 = 円から 4 以内の3文字以下の文字。機器名 = 同じ x に並ぶ円の列の一番上の円の上 6 以内の、
    英字を含む3文字以上の文字（括弧で始まる定格 `(75A)` は除く）。
    """
    circ = None
    for c in g.curves:
        if c.kind == 'CIRCLE' and c.size[0] <= TERMINAL_CIRCLE_MAX:
            r = c.size[0] / 2
            if abs(math.dist(E, c.center) - r) < 0.3 or math.dist(E, c.center) < r:
                circ = c
                break
    if circ is None:
        return None
    cx, cy = circ.center
    near = [t for t in g.txts if len(t.s) <= 3 and math.dist((t.cx, t.cy), (cx, cy)) < 4]
    pin_t = min(near, key=lambda t: math.dist((t.cx, t.cy), (cx, cy))) if near else None
    pin = pin_t.s if pin_t else None
    col = [c for c in g.curves if c.kind == 'CIRCLE' and abs(c.center[0] - cx) < 0.15 and c.size[0] <= TERMINAL_CIRCLE_MAX]
    col.sort(key=lambda c: c.center[1])
    top = circ
    for c in col:                       # 上へ間隔 7 以内で続く円
        if c.center[1] > top.center[1] and c.center[1] - top.center[1] <= 7.5:
            top = c
    tx, ty = top.center
    cands = [t for t in g.txts if len(t.s) >= 3 and re.search('[A-Z]', t.s) and not t.s.startswith('(')
             and 0 <= t.y0 - ty <= 6 and t.x0 - 3 <= tx <= t.x1 + 3]
    nt = min(cands, key=lambda t: t.y0 - ty) if cands else None
    return {'rect': None, 'pin': pin, 'connector': nt.s if nt else None, 'kind': 'circle', 'center': (cx, cy), 'radius': circ.size[0] / 2,
            'name_pt': (nt.cx, nt.cy) if nt else None, 'pin_t': pin_t, 'name_t': nt}


def wire_label_texts(g, k, sym_box=None):
    """芯線 k の上（横の線）・左（縦の線）にある文字（線番・色）。記号の近くを優先して、近い順。文字 T のリスト。"""
    s = g.segs[k]
    horiz = abs(s.a[1] - s.b[1]) < 0.05
    out = []
    for t in g.txts:
        if horiz:
            lo, hi = sorted((s.a[0], s.b[0]))
            if lo - 0.5 <= t.cx <= hi + 0.5 and 0 <= t.y0 - s.a[1] <= 1.5 and not t.vertical:
                out.append((abs(t.cx - (sym_box[0] + sym_box[2]) / 2) if sym_box else 0, t.s, t))
        else:
            lo, hi = sorted((s.a[1], s.b[1]))
            if lo - 0.5 <= t.cy <= hi + 0.5 and 0 <= s.a[0] - t.x1 <= 1.5 and t.vertical:
                out.append((abs(t.cy - (sym_box[1] + sym_box[3]) / 2) if sym_box else 0, t.s, t))
    return [t for _d, _s, t in sorted(out, key=lambda v: (v[0], v[1]))]


def inner_point(term, E, wire_dir=None):
    """コネクタ枠の、ケーブルと反対側のすぐ外の点（ユニットの中）。円の端子は円の中心の反対側。

    枠のどの辺から出るかは、芯線の向き（wire_dir）で決める（細長い枠は中心への向きで決めると、辺の向きを取り違える）。
    wire_dir が無いときは、枠の中心への向きで決める。"""
    if term and term.get('rect'):
        x0, y0, x1, y1 = term['rect']
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        dx, dy = cx - E[0], cy - E[1]
        horiz = abs(wire_dir[0]) > abs(wire_dir[1]) if wire_dir is not None else abs(dx) >= abs(dy)
        if horiz:
            return (x1 + 0.6, E[1]) if dx > 0 else (x0 - 0.6, E[1])
        return (E[0], y1 + 0.6) if dy > 0 else (E[0], y0 - 0.6)
    if term and term.get('center'):
        cx, cy = term['center']
        return (2 * cx - E[0], 2 * cy - E[1])
    return E


def gnd_terminal(g, E, r=7.0):
    """接地記号の端: 端点の近く（r 以内）に文字 `GND`・`PE`・`FG` がある。"""
    cands = [t for t in g.txts if t.s.strip() in ('GND', 'PE', 'FG', 'E')
             and math.dist((t.cx, t.cy), E) < r]
    if not cands:
        return None
    t = min(cands, key=lambda t: math.dist((t.cx, t.cy), E))
    return {'rect': None, 'pin': None, 'connector': t.s.strip(), 'kind': 'gnd', 'name_pt': (t.cx, t.cy), 'pin_t': None, 'name_t': t}
