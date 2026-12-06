"""ケーブル記号（楕円・長円・円筒の2つの楕円・1本の線）と、それを横切る芯線、破線のシールドを探す。
"""
import math
import re

from .geometry import angle_between, bbox, is_dashed, pt_seg_dist


def _near_curves(g, P, tol=0.4):
    return [c for c in g.curves if min(math.dist(P, q) for q in c.pts) < tol]


def _arc_mid_dir(c):
    m = c.pts[len(c.pts) // 2]
    v = (m[0] - c.center[0], m[1] - c.center[1])
    L = math.hypot(*v) or 1
    return (v[0] / L, v[1] / L)


def capsule_from_arc(g, grid, arc):
    """長円 = 向かい合う2つの円弧（同じ半径・同じ軸上）。相方の円弧を探して外接矩形を返す。"""
    m = _arc_mid_dir(arc)
    r = math.dist(arc.center, arc.pts[0])
    best = None
    for c in g.curves:
        if c is arc or c.kind != 'ARC':
            continue
        if abs(math.dist(c.center, c.pts[0]) - r) > 0.05:
            continue
        mc = _arc_mid_dir(c)
        if mc[0] * m[0] + mc[1] * m[1] > -0.95:
            continue
        v = (c.center[0] - arc.center[0], c.center[1] - arc.center[1])
        along = -(v[0] * m[0] + v[1] * m[1])          # 相方は開いた側（-m 方向）にある
        perp = abs(v[0] * m[1] - v[1] * m[0])
        if along <= 0 or perp > 0.1:
            continue
        if best is None or along < best[0]:
            best = (along, c)
    if best:
        return bbox(list(arc.pts) + list(best[1].pts))
    return _capsule_bfs(g, grid, arc)


CAPSULE_JOIN_TOL = 0.3     # 円弧と線の端点のずれの許容（実データで 0.2 ずれる筒がある）


def _trace_outline(g, grid, color, seeds, pts, seen_c, limit=40):
    """同じ色の円弧・線を、端点（ずれ CAPSULE_JOIN_TOL 以内）でたどった点の集まり（limit 要素まで）。"""
    todo = list(seeds)
    seen_s = set()
    while todo and len(seen_c) + len(seen_s) < limit:
        p = todo.pop()
        for k in grid.near(p, CAPSULE_JOIN_TOL + 0.1):
            s = g.segs[k]
            if k in seen_s or s.color != color or is_dashed(s):
                continue
            for a, b in ((s.a, s.b), (s.b, s.a)):
                if math.dist(a, p) < CAPSULE_JOIN_TOL:
                    seen_s.add(k)
                    pts += [a, b]
                    todo.append(b)
        for c in g.curves:
            if id(c) in seen_c or c.kind != 'ARC' or c.color != color:
                continue
            for q in (c.pts[0], c.pts[-1]):
                if math.dist(q, p) < CAPSULE_JOIN_TOL:
                    seen_c.add(id(c))
                    pts += c.pts
                    todo += [c.pts[0], c.pts[-1]]
    return pts


def _capsule_bfs(g, grid, arc, limit=40):
    """角を丸めた長円（四分円＋線）: 同じ色の円弧・線を端点でたどった外接矩形（limit 要素まで）。"""
    pts = _trace_outline(g, grid, arc.color, [arc.pts[0], arc.pts[-1]], list(arc.pts), {id(arc)}, limit)
    return bbox(pts)


CONTINUATION = re.compile(r'\*\d+')   # 筒の切れ目の続き印（`*1`）


def continued_capsules(g, grid, box, color, end_tol=4.0):
    """細長い筒（長円）の開いた端に続き印（`*1`）があるとき、同じ続き印が付いた別の筒の外接矩形を返す。

    図面が長いケーブルを途中で切って別の場所に続きを描く描き方（M65235）。続き印は筒の幅と同じ間隔の2本の線の端にある。
    Returns: [(x0, y0, x1, y1)]
    """
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if min(w, h) <= 0 or max(w, h) < 3 * min(w, h):
        return []
    vertical = h >= w
    ends = [((x0 + x1) / 2, y0), ((x0 + x1) / 2, y1)] if vertical else [(x0, (y0 + y1) / 2), (x1, (y0 + y1) / 2)]
    marks = [t for t in g.txts if CONTINUATION.fullmatch(t.s.strip())
             and any(math.dist((t.cx, t.cy), e) <= end_tol for e in ends)]
    width = min(w, h)
    out = []
    for m in marks:
        for o in g.txts:
            if o is m or o.s.strip() != m.s.strip() or math.dist((o.cx, o.cy), (m.cx, m.cy)) < 1.0:
                continue
            seeds = []
            for k, s in enumerate(g.segs):
                if s.color != color or is_dashed(s):
                    continue
                d = s.dir()
                if not ((abs(d[0]) < 0.01) if vertical else (abs(d[1]) < 0.01)):      # 筒の長辺の向き（縦長なら縦線、横長なら横線）だけ
                    continue
                near = min((s.a, s.b), key=lambda p: math.dist(p, (o.cx, o.cy)))
                if math.dist(near, (o.cx, o.cy)) <= end_tol:
                    seeds.append((k, near))
            for i, (k1, p1) in enumerate(seeds):
                for k2, p2 in seeds[i + 1:]:
                    gap = abs(p1[0] - p2[0]) if vertical else abs(p1[1] - p2[1])
                    if 1.0 <= gap <= width + 0.2:      # 筒の幅（切れ目の印で外接矩形がやや広がるので、上限だけ見る）
                        pts = _trace_outline(g, grid, color, [p1, p2], [p1, p2, g.segs[k1].a, g.segs[k1].b,
                                                                         g.segs[k2].a, g.segs[k2].b], set())
                        out.append(bbox(pts))
    return out


def _symbol_at(g, grid, P):
    """点 P にある楕円（閉じた ELLIPSE）か長円（ARC＋線）の外接矩形。"""
    for c in _near_curves(g, P):
        if c.kind == 'ELLIPSE' and c.closed:
            return bbox(c.pts), 'ellipse', c.color
    for c in _near_curves(g, P):
        if c.kind == 'ARC':
            return capsule_from_arc(g, grid, c), 'capsule', c.color
    return None


def _collinear_run(g, grid, k, gap=6.0):
    """線分 k と同じ直線上で、隙間 gap 以内につながる線分（破線）をまとめた両端点。"""
    s = g.segs[k]
    d = s.dir()
    n = (-d[1], d[0])
    off = s.a[0] * n[0] + s.a[1] * n[1]
    proj = lambda p: p[0] * d[0] + p[1] * d[1]
    cands = []
    for j, t in enumerate(g.segs):
        if sc_angle(t.dir(), d) < 2 and abs(t.a[0] * n[0] + t.a[1] * n[1] - off) < 0.1:
            lo, hi = sorted((proj(t.a), proj(t.b)))
            cands.append((lo, hi))
    lo, hi = sorted((proj(s.a), proj(s.b)))
    changed = True
    while changed:
        changed = False
        for a, b in cands:
            if a <= hi + gap and b >= lo - gap and (a < lo or b > hi):
                lo, hi = min(lo, a), max(hi, b)
                changed = True
    pt = lambda t: (d[0] * t + n[0] * off, d[1] * t + n[1] * off)
    return pt(lo), pt(hi)


def sc_angle(u, v):
    return angle_between(u, v)


def find_symbols(g, grid, lab):
    """ケーブル番号の矢印の先から、ケーブル記号の外接矩形の一覧と種類を返す。

    Returns: (symbols, how)  symbols=[(x0,y0,x1,y1)]、how='ellipse'/'capsule'/'via-line'/'single'/'none'
    """
    a = lab.get('arrow')
    if not a:
        return nearby_symbols(g, lab)
    P = a['tip']
    hit = _symbol_at(g, grid, P)
    if hit:
        syms = [{'box': hit[0], 'color': hit[2], 'shape': hit[1]}]
        if hit[1] == 'capsule':
            syms += [{'box': b, 'color': hit[2], 'shape': 'capsule'} for b in continued_capsules(g, grid, hit[0], hit[2])]
        return syms, hit[1]
    skip = set(lab.get('chain', [])) | set(a.get('heads', ()))
    lines = [k for k in grid.near(P, 0.5) if k not in skip and pt_seg_dist(P, g.segs[k].a, g.segs[k].b) < 0.3]
    # 矢印に垂直な線（シールドの破線・円筒の側面・芯線）を優先
    lines.sort(key=lambda k: -sc_angle(g.segs[k].dir(), a['dir']))
    for k in lines:
        e0, e1 = _collinear_run(g, grid, k)
        syms = []
        for e in (e0, e1):
            for r in (0.4, 1.5):
                h = _symbol_at(g, grid, e)
                if h is None:
                    # 端の近くの楕円
                    for c in g.curves:
                        if c.kind == 'ELLIPSE' and c.closed and min(math.dist(e, q) for q in c.pts) < r:
                            h = (bbox(c.pts), 'ellipse', c.color)
                            break
                if h:
                    syms.append({'box': h[0], 'color': h[2], 'shape': h[1]})
                    break
        if syms:
            return syms, 'via-line'
    if lines:
        return [{'wire': lines[0]}], 'single'
    return [], 'none'


def wires_through(g, sym, min_out=0.3, sym_color=None):
    """外接矩形 sym の長い方向に沿う中心線を、垂直に横切る線分（芯線）の番号。

    楕円・長円の芯線は記号の短い方向に貫く。端が記号の中で止まる線（ドレイン線の点など）も、
    中心線に届いていれば採る。
    """
    x0, y0, x1, y1 = sym
    w, h = x1 - x0, y1 - y0
    out = []
    if h >= w:   # 縦長 → 横の芯線
        cx = (x0 + x1) / 2
        for k, s in enumerate(g.segs):
            if s.color == sym_color:
                continue
            if is_dashed(s) and min(abs(s.a[1] - y0), abs(s.a[1] - y1)) < 0.3:
                continue
            if abs(s.a[1] - s.b[1]) < 0.05 and y0 - 0.05 <= s.a[1] <= y1 + 0.05:
                lo, hi = sorted((s.a[0], s.b[0]))
                if lo <= cx <= hi and (lo < x0 - min_out or hi > x1 + min_out):
                    out.append(k)
    else:
        cy = (y0 + y1) / 2
        for k, s in enumerate(g.segs):
            if s.color == sym_color:
                continue
            if is_dashed(s) and min(abs(s.a[0] - x0), abs(s.a[0] - x1)) < 0.3:
                continue
            if abs(s.a[0] - s.b[0]) < 0.05 and x0 - 0.05 <= s.a[0] <= x1 + 0.05:
                lo, hi = sorted((s.a[1], s.b[1]))
                if lo <= cy <= hi and (lo < y0 - min_out or hi > y1 + min_out):
                    out.append(k)
    return out


def nearby_symbols(g, lab, max_d=12.0):
    """引出線の無いケーブル番号（円筒の横に置くだけ）: 文字の中心から max_d 以内で最も近い閉じた楕円と、
    同じ中心線上の同じ大きさの楕円（円筒のもう一方の端）。"""
    t = lab['txt']
    P = (t.cx, t.cy)
    ells = [c for c in g.curves if c.kind == 'ELLIPSE' and c.closed]
    if not ells:
        return [], 'none'
    def dist(c):
        x0, y0, x1, y1 = bbox(c.pts)
        dx = max(x0 - P[0], 0, P[0] - x1)
        dy = max(y0 - P[1], 0, P[1] - y1)
        return math.hypot(dx, dy)
    # 円筒の端の楕円は文字の上下にある。文字の向きと平行に並ぶ楕円の組を探す
    best = None
    down = (math.sin(math.radians(t.rot)), -math.cos(math.radians(t.rot)))   # 文字の「下」の向き
    for c in ells:
        if (c.center[0] - P[0]) * down[0] + (c.center[1] - P[1]) * down[1] <= 0:
            continue
        for c2 in ells:
            if c2 is c:
                continue
            same = abs(c.size[0] - c2.size[0]) < 0.2 and abs(c.size[1] - c2.size[1]) < 0.2
            if not same:
                continue
            if t.vertical and abs(c.center[0] - c2.center[0]) < 0.2 and c.center[1] > c2.center[1]:
                ylo, yhi = c2.center[1], c.center[1]
                xs = bbox(c.pts)
                if ylo <= P[1] <= yhi:
                    d = min(abs(P[0] - xs[0]), abs(P[0] - xs[2]))
                    if d < max_d and (best is None or d < best[0]):
                        best = (d, c, c2)
            if not t.vertical and abs(c.center[1] - c2.center[1]) < 0.2 and c.center[0] > c2.center[0]:
                xlo, xhi = c2.center[0], c.center[0]
                ys = bbox(c.pts)
                if xlo <= P[0] <= xhi:
                    d = min(abs(P[1] - ys[1]), abs(P[1] - ys[3]))
                    if d < max_d and (best is None or d < best[0]):
                        best = (d, c, c2)
    if best:
        return [{'box': bbox(best[1].pts), 'color': best[1].color, 'shape': 'ellipse'},
                {'box': bbox(best[2].pts), 'color': best[2].color, 'shape': 'ellipse'}], 'beside'
    return [], 'none'


SHIELD_END_TOL = 1.5     # 破線の端が記号の端（長い向きの両端の中心）に着いたとみなす距離


def find_shield(g, grid, box):
    """楕円・長円のケーブル記号の長い向きの両端から、同じ直線上に伸びる破線（シールド）と、その先の閉じた楕円を返す。

    シールドの破線は、記号の上下（縦長なら。横長なら左右）の端から出て、隙間 6 以内でつながり、反対側のシールドの端の楕円に着く
    （EE6892-611-01B の M65232）。芯線そのものが破線の図面（610-01B の ACCESSORY CABLE）は、破線が記号の端ではなく中心を通るので対象外。
    接地記号・文字は含めない。
    Returns: {'lines': [[(始点), (終点)], ...], 'ellipses': [(x0, y0, x1, y1), ...]} または None。"""
    x0, y0, x1, y1 = box
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    vertical = (y1 - y0) >= (x1 - x0)
    ends = [(cx, y0), (cx, y1)] if vertical else [(x0, cy), (x1, cy)]
    lines, ellipses, seen = [], [], set()
    for k, s in enumerate(g.segs):
        if not is_dashed(s):
            continue
        if not (abs(s.a[1] - s.b[1]) < 0.05 if vertical else abs(s.a[0] - s.b[0]) < 0.05):
            continue                                       # 縦長の記号なら横線、横長なら縦線だけ（記号の長い向きに直交するシールド）
        near = min((s.a, s.b), key=lambda p: min(math.dist(p, e) for e in ends))
        if min(math.dist(near, e) for e in ends) > SHIELD_END_TOL:
            continue
        e0, e1 = _collinear_run(g, grid, k)
        key = (round(e0[0], 1), round(e0[1], 1), round(e1[0], 1), round(e1[1], 1))
        if key in seen:
            continue
        seen.add(key)
        far = max((e0, e1), key=lambda p: min(math.dist(p, e) for e in ends))
        for c in g.curves:
            if c.kind == 'ELLIPSE' and c.closed and min(math.dist(far, q) for q in c.pts) < SHIELD_END_TOL:
                lines.append([tuple(e0), tuple(e1)])
                ellipses.append(bbox(c.pts))
                break
    if not lines:
        return None
    return {'lines': lines, 'ellipses': list(dict.fromkeys(ellipses))}
