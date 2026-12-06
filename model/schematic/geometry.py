"""展開接続図（405）の読み取りの土台: DXF を1回走査して文字・線分・円弧・円を集め（`collect`・`load`）、幾何の補助（距離・角度・格子 `Grid`）を持つ。
他の `schematic/` のモジュールを import しない（最下層）。
"""
import math
import unicodedata
from dataclasses import dataclass, field

import ezdxf
import ezdxf.path

from ..drawing_geometry import norm, text_anchor


EPS = 0.05


@dataclass
class T:
    s: str
    x0: float
    y0: float
    x1: float
    y1: float
    rot: float          # 度（0〜360）
    h: float
    src: str
    color: int = 0
    ref: tuple = None   # 文字の基準点（drawing_geometry.text_anchor）

    @property
    def cx(self):
        return (self.x0 + self.x1) / 2

    @property
    def cy(self):
        return (self.y0 + self.y1) / 2

    @property
    def vertical(self):
        r = self.rot % 180
        return 45 < r < 135


@dataclass
class S:
    a: tuple
    b: tuple
    color: int
    layer: str
    src: str
    linetype: str = ''

    @property
    def length(self):
        return math.dist(self.a, self.b)

    def dir(self):
        L = self.length or 1
        return ((self.b[0] - self.a[0]) / L, (self.b[1] - self.a[1]) / L)


@dataclass
class Curve:
    """ARC・ELLIPSE・CIRCLE。点列で近似して交点を取る。"""
    kind: str
    center: tuple
    pts: list            # 近似点列
    closed: bool
    color: int
    layer: str
    src: str
    size: tuple = (0, 0)  # 外接矩形の幅・高さ


@dataclass
class Geo:
    txts: list = field(default_factory=list)
    segs: list = field(default_factory=list)
    curves: list = field(default_factory=list)
    leaders: list = field(default_factory=list)   # [(頂点列, src)]
    error: str = ''
    tcircles: list = None                          # 端子の大きさの円（`_terminal_circles` が初回に作る）


def _text_box(e):
    t = e.dxftype()
    if t in ('TEXT', 'ATTRIB'):
        s = e.dxf.text
        h = e.dxf.height
        wf = e.dxf.get('width', 1.0)
        w = sum(h if unicodedata.east_asian_width(c) in 'WF' else 0.6 * h for c in s) * wf
        ha, va = e.dxf.get('halign', 0), e.dxf.get('valign', 0)
        ref = e.dxf.align_point if (ha or va) and e.dxf.hasattr('align_point') else e.dxf.insert
        dx = {1: -w / 2, 4: -w / 2, 2: -w}.get(ha, 0)
        dy = -h / 2 if (va == 2 or ha == 4) else (-h if va == 3 else 0)
        rot = e.dxf.get('rotation', 0)
        local = (dx, dy, dx + w, dy + h)
        return s, (ref.x, ref.y), local, rot, h
    s = e.plain_text()
    h = e.dxf.char_height
    lines = s.split('\n')
    w = max(sum(h if unicodedata.east_asian_width(c) in 'WF' else 0.7 * h for c in ln) for ln in lines) if lines else 0
    w = min(w, e.dxf.get('width', 0) or w)
    hh = h * (1 + 1.6 * (len(lines) - 1))
    ap = e.dxf.get('attachment_point', 1)
    col, row = (ap - 1) % 3, (ap - 1) // 3
    x0 = -w * col / 2
    y1 = hh * row / 2
    try:
        rot = e.get_rotation()
    except Exception:
        rot = e.dxf.get('rotation', 0)
    return s, (e.dxf.insert.x, e.dxf.insert.y), (x0, y1 - hh, x0 + w, y1), rot, h


def _rot_box(ref, local, rot):
    c, s = math.cos(math.radians(rot)), math.sin(math.radians(rot))
    xs, ys = [], []
    for lx, ly in ((local[0], local[1]), (local[2], local[1]), (local[0], local[3]), (local[2], local[3])):
        xs.append(ref[0] + lx * c - ly * s)
        ys.append(ref[1] + lx * s + ly * c)
    return min(xs), min(ys), max(xs), max(ys)


def _hidden_layers(doc):
    return {la.dxf.name for la in doc.layers if not la.is_on() or la.is_frozen()}


def collect(doc):
    msp = doc.modelspace()
    hidden = _hidden_layers(doc)
    g = Geo()

    def is_hidden(e):
        return bool(e.dxf.get('invisible', 0)) or e.dxf.get('layer', '0') in hidden

    def color(e):
        c = e.dxf.get('color', 256)
        if c in (0, 256):
            try:
                c = doc.layers.get(e.dxf.layer).color
            except Exception:
                c = 7
        return c

    def walk(ents, src, depth):
        for e in ents:
            if is_hidden(e):
                continue
            t = e.dxftype()
            lay = e.dxf.get('layer', '0')
            if t in ('TEXT', 'MTEXT', 'ATTRIB'):
                s, ref, local, rot, h = _text_box(e)
                if s.strip():
                    x0, y0, x1, y1 = _rot_box(ref, local, rot)
                    g.txts.append(T(norm(s), x0, y0, x1, y1, rot % 360, h, src, color(e), text_anchor(e)))
            elif t == 'LINE':
                a, b = e.dxf.start, e.dxf.end
                if math.dist((a.x, a.y), (b.x, b.y)) > EPS:
                    g.segs.append(S((a.x, a.y), (b.x, b.y), color(e), lay, src, e.dxf.get('linetype', '')))
            elif t in ('LWPOLYLINE', 'POLYLINE'):
                pts = [(v.x, v.y) for v in ezdxf.path.make_path(e).flattening(0.05)]
                for p, q in zip(pts, pts[1:]):
                    if math.dist(p, q) > EPS:
                        g.segs.append(S(p, q, color(e), lay, 'poly:' + src))
            elif t in ('ARC', 'ELLIPSE', 'CIRCLE'):
                try:
                    pts = [(v.x, v.y) for v in e.flattening(0.02)]
                except Exception:
                    continue
                closed = t == 'CIRCLE' or (t == 'ELLIPSE' and abs((e.dxf.end_param - e.dxf.start_param) % (2 * math.pi)) < 1e-6)
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                c = e.dxf.center
                g.curves.append(Curve(t, (c.x, c.y), pts, closed, color(e), lay, src,
                                      (max(xs) - min(xs), max(ys) - min(ys))))
            elif t == 'LEADER':
                g.leaders.append(([(v[0], v[1]) for v in e.vertices], src))
            elif t == 'INSERT' and depth < 8:
                for a in e.attribs:
                    walk([a], e.dxf.name, depth + 1)
                try:
                    walk(list(e.virtual_entities()), e.dxf.name, depth + 1)
                except Exception:
                    pass
    walk(msp, 'msp', 0)
    # 同じ位置に重なった同一の線分（2重に描かれた線。602-01E のヒーターの配線など）は1本にする。
    # 残すと、たどる途中で「分岐」と見て止まる
    seen, uniq = set(), []
    for sg in g.segs:
        key = tuple(sorted(((round(sg.a[0], 2), round(sg.a[1], 2)), (round(sg.b[0], 2), round(sg.b[1], 2)))))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(sg)
    g.segs = uniq
    return g


def load(path, doc=None):
    """DXF を読んで (Geo, 文書) を返す。`doc`（解析済みの文書）が渡されたら `path` を読み直さない（読み取りのみ）。"""
    if doc is None:
        try:
            doc = ezdxf.readfile(path)
        except Exception as e:
            return Geo(error=str(e)), None
    return collect(doc), doc


def pt_seg_dist(p, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return math.dist(p, a)
    t = max(0, min(1, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.dist(p, (ax + t * dx, ay + t * dy))


def box_seg_dist(t, s):
    """文字の外接矩形と線分の距離（0 なら重なる）。"""
    corners = [(t.x0, t.y0), (t.x1, t.y0), (t.x0, t.y1), (t.x1, t.y1)]
    edges = list(zip(corners, corners[1:] + corners[:1]))
    # 線分の端が矩形の中
    for p in (s.a, s.b):
        if t.x0 <= p[0] <= t.x1 and t.y0 <= p[1] <= t.y1:
            return 0.0
    d = min(pt_seg_dist(c, s.a, s.b) for c in corners)
    d = min(d, pt_seg_dist(s.a, *_box_edge_near(t, s.a)), pt_seg_dist(s.b, *_box_edge_near(t, s.b)))
    return d


def _box_edge_near(t, p):
    # 点 p に最も近い矩形の辺
    edges = [((t.x0, t.y0), (t.x1, t.y0)), ((t.x1, t.y0), (t.x1, t.y1)),
             ((t.x1, t.y1), (t.x0, t.y1)), ((t.x0, t.y1), (t.x0, t.y0))]
    return min(edges, key=lambda e: pt_seg_dist(p, *e))


def angle_between(u, v):
    c = abs(u[0] * v[0] + u[1] * v[1])
    return math.degrees(math.acos(max(-1, min(1, c))))


class Grid:
    def __init__(self, segs, cell=5.0):
        self.cell = cell
        self.g = {}
        for i, s in enumerate(segs):
            x0, x1 = sorted((s.a[0], s.b[0]))
            y0, y1 = sorted((s.a[1], s.b[1]))
            for gx in range(int(x0 // cell), int(x1 // cell) + 1):
                for gy in range(int(y0 // cell), int(y1 // cell) + 1):
                    self.g.setdefault((gx, gy), []).append(i)

    def near(self, p, r=0.5):
        out = set()
        c = self.cell
        for gx in range(int((p[0] - r) // c), int((p[0] + r) // c) + 1):
            for gy in range(int((p[1] - r) // c), int((p[1] + r) // c) + 1):
                out.update(self.g.get((gx, gy), ()))
        return out


def bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs), max(ys))


def is_dashed(s):
    return 'DASH' in (s.linetype or '').upper() or 'HIDDEN' in (s.linetype or '').upper()
