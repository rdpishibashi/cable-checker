// 図面の viewer（表示専用）。ケーブル番号を含む文字を、元の文字の色を変えて赤で示す。
// pan/zoom・全体表示・全画面・別ウィンドウは DXF-extract-labels の label_viewer.js から複製（共有しない）。
// zoom-sens:begin  ズーム感度（回転量に比例）。テストがこの範囲を Node で実行する
var ZOOM_SENS_KEY = 'dxfViewerZoomSensitivity', ZOOM_SENS_MIN = 0.1, ZOOM_SENS_MAX = 3, ZOOM_SENS_DEFAULT = 1;
var zoomSensMem = ZOOM_SENS_DEFAULT;
function clampZoomSens(v) {
  v = Number(v);
  if (!isFinite(v)) return ZOOM_SENS_DEFAULT;
  return Math.round(Math.min(ZOOM_SENS_MAX, Math.max(ZOOM_SENS_MIN, v)) * 10) / 10;
}
function getZoomSens() {
  try { var s = localStorage.getItem(ZOOM_SENS_KEY); if (s !== null) return clampZoomSens(s); } catch (err) {}
  return zoomSensMem;
}
function setZoomSens(v) {
  zoomSensMem = clampZoomSens(v);
  try { localStorage.setItem(ZOOM_SENS_KEY, String(zoomSensMem)); } catch (err) {}
  return zoomSensMem;
}
// 戻り値は viewBox の幅に掛ける倍率（>1 で縮小表示、<1 で拡大表示）
function zoomFactor(e, sens) {
  var d = e.deltaY;
  if (e.deltaMode === 1) d *= 40; else if (e.deltaMode === 2) d *= 800;  // 行・ページ単位をピクセルに換算
  var rate = e.ctrlKey ? 0.01 : 0.002;  // ピンチ（ctrlKey 付き）は1回の回転量が小さいので係数を大きくする
  var x = Math.max(-0.5, Math.min(0.5, d * rate * sens));  // 1回で跳びすぎないよう上限
  return Math.exp(x);
}
// zoom-sens:end

// ズーム感度スライダー（左パネルの「操作」欄と別ウィンドウに出す）。計算部は上の zoom-sens ブロック
const zoomSliderHtml = () => {
  const v = getZoomSens();
  return '<div class="zoom-sens" style="margin-top:6px"><label style="display:flex;align-items:center;gap:6px;margin:0;cursor:default">' +
    '<span>ズーム感度</span><input type="range" data-zoom-sens min="0.1" max="3" step="0.1" value="' + v + '" style="flex:1;min-width:60px">' +
    '<span data-zoom-sens-val>\u00d7' + v.toFixed(1) + '</span></label>' +
    '<div style="color:#888;font-size:11px">タッチパッドで速すぎるときは左へ</div></div>';
};
const bindZoomSlider = (root) => {
  const el = root.querySelector('input[data-zoom-sens]'), out = root.querySelector('[data-zoom-sens-val]');
  if (!el) return;
  el.addEventListener('input', () => { const v = setZoomSens(el.value); el.value = v; if (out) out.textContent = '\u00d7' + v.toFixed(1); });
};

export default function(component) {
  const { data, parentElement } = component;
  const NS = 'http://www.w3.org/2000/svg';
  let S = parentElement.__cv;
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

  if (!S) {
    S = parentElement.__cv = { sig: null, vb: null, vb0: null, drag: null, ovOn: true };
    const wrap = parentElement.querySelector('#cv-wrap');
    wrap.innerHTML =
      '<div class="lv-side" id="cv-side"></div>' +
      '<div class="cv-stage"><svg class="cv-cv" id="cv-cv" xmlns="' + NS + '" preserveAspectRatio="xMidYMid meet">' +
      '<style id="cv-hl"></style><rect id="cv-bg" fill="#000"/><g id="cv-ov"></g><g id="cv-base"></g></svg>' +
      '<div class="cv-note">線幅は拡大しても一定です</div></div>';
    S.wrap = wrap;
    S.svg = parentElement.querySelector('#cv-cv');
    S.side = parentElement.querySelector('#cv-side');
    const svg = S.svg;
    S.apply = () => { svg.setAttribute('viewBox', S.vb.join(' ')); };
    S.ov = svg.querySelector('#cv-ov');
    const pt = S.pt = (e) => {
      const r = svg.getBoundingClientRect();
      const s = Math.max(S.vb[2] / r.width, S.vb[3] / r.height);
      const offx = (r.width - S.vb[2] / s) / 2, offy = (r.height - S.vb[3] / s) / 2;
      return { x: S.vb[0] + (e.clientX - r.left - offx) * s, y: S.vb[1] + (e.clientY - r.top - offy) * s, s };
    };
    svg.addEventListener('wheel', (e) => {
      e.preventDefault();
      const p = pt(e), k = zoomFactor(e, getZoomSens());
      const nw = S.vb[2] * k, nh = S.vb[3] * k;
      if (nw > S.vb0[2] * 20 || nw < S.vb0[2] / 2000) return;
      S.vb = [p.x - (p.x - S.vb[0]) * k, p.y - (p.y - S.vb[1]) * k, nw, nh]; S.apply();
    }, { passive: false });
    svg.addEventListener('pointerdown', (e) => {
      S.drag = { x: e.clientX, y: e.clientY, vb: S.vb.slice(), s: pt(e).s };
      svg.setPointerCapture(e.pointerId); svg.classList.add('drag');
    });
    svg.addEventListener('pointermove', (e) => {
      if (!S.drag) return;
      S.vb = [S.drag.vb[0] - (e.clientX - S.drag.x) * S.drag.s, S.drag.vb[1] - (e.clientY - S.drag.y) * S.drag.s, S.drag.vb[2], S.drag.vb[3]];
      S.apply();
    });
    const end = () => { S.drag = null; svg.classList.remove('drag'); };
    svg.addEventListener('pointerup', end); svg.addEventListener('pointercancel', end);
    svg.addEventListener('dblclick', () => { S.vb = S.vb0.slice(); S.apply(); });
    document.addEventListener('fullscreenchange', () => { if (S.render) S.render(); });
  }

  S.data = data;
  // 外枠の高さを明示する（v2 部品の中では親の高さが確定せず、100% が効かないため）
  if (data.height) S.wrap.style.height = data.height + 'px';

  // 別ウィンドウ（閲覧専用）: 押した時点の図面を複製して新しい窓に書き込む。ズームは全体表示に戻る
  const openPopup = (note) => {
    const tpl = parentElement.querySelector('#cv-popup');
    const w = window.open('', 'cvPopup' + Date.now(), 'width=1280,height=860');
    if (!w) { note.textContent = 'ポップアップがブロックされました。ブラウザーで許可してください'; return; }
    const cv = S.svg.cloneNode(true);
    cv.removeAttribute('style'); cv.setAttribute('class', 'pcv pcv-lv'); cv.setAttribute('data-popup-cv', '');
    cv.setAttribute('viewBox', S.vb0.join(' '));
    const html = '<!doctype html><html><head><meta charset="utf-8"><title>図面</title><style>' +
      tpl.content.querySelector('style').textContent + '</style></head><body><div class="pwrap"><div class="pside">' +
      (S.legendHtml || '') + '<h4>操作</h4><button id="fit">全体表示</button>' +
      zoomSliderHtml() + '<div style="color:#888;margin-top:6px;line-height:1.5">ホイール・ピンチ: 拡大縮小<br>ドラッグ: 移動<br>ダブルクリック: 全体表示</div>' +
      '</div><div class="pstage">' + cv.outerHTML + '<div class="pnote">線幅は拡大しても一定です</div></div></div><script>' +
      tpl.content.querySelector('script').textContent + '<\/script></body></html>';
    try { w.document.open(); w.document.write(html); w.document.close(); }
    catch (err) { w.close(); note.textContent = 'この環境では別ウィンドウを開けません'; }
  };

  // 色を付けた文字の外接矩形（画面座標→ viewBox 座標）に余白をつけて拡大する
  const focusMarked = () => {
    const els = [];
    S.data.items.forEach((c) => S.svg.querySelectorAll('.' + c[0]).forEach((e) => els.push(e)));
    if (S.ovOn) S.ov.querySelectorAll('path').forEach((e) => els.push(e));
    if (!els.length) return;
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    els.forEach((e) => {
      const r = e.getBoundingClientRect();
      if (!r.width && !r.height) return;
      const a = S.pt({ clientX: r.left, clientY: r.top }), b = S.pt({ clientX: r.right, clientY: r.bottom });
      x0 = Math.min(x0, a.x, b.x); y0 = Math.min(y0, a.y, b.y); x1 = Math.max(x1, a.x, b.x); y1 = Math.max(y1, a.y, b.y);
    });
    if (!isFinite(x0)) return;
    const pad = Math.max(x1 - x0, y1 - y0) * 0.1 + 5;
    let w = x1 - x0 + 2 * pad, h = y1 - y0 + 2 * pad;
    const r = S.svg.getBoundingClientRect(), ar = r.width / Math.max(r.height, 1);
    if (w / h < ar) w = h * ar; else h = w / ar;
    S.vb = [(x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - h / 2, w, h]; S.apply();
  };

  const render = () => {
    const d = S.data;
    if (d.empty) { S.wrap.innerHTML = '<div style="padding:16px;color:#aaa">描画対象のエンティティがありません</div>'; return; }
    if (S.sig !== d.sig) {
      S.sig = d.sig;
      S.vb0 = [0, 0, d.viewBox[0], d.viewBox[1]]; S.vb = S.vb0.slice();
      S.svg.querySelector('#cv-bg').setAttribute('width', d.viewBox[0]);
      S.svg.querySelector('#cv-bg').setAttribute('height', d.viewBox[1]);
      S.svg.querySelector('#cv-base').innerHTML = d.svg;
    }
    // 元の文字そのものの色を変える（SVG の文字は1件ごとの CSS クラスを持つ）
    const rules = [];
    d.items.forEach((c) => {
      const col = c[2] || d.color;
      rules.push('#cv-cv .' + c[0] + '{' + c[1] + ':' + col + ';' +
        (c[1] === 'fill' ? 'stroke:' + col + ';stroke-width:0.6px;vector-effect:non-scaling-stroke' : '') + '}');
    });
    S.svg.querySelector('#cv-hl').textContent = rules.join('\n');
    // 図形（線・記号・端末）の重ね書き。色の太線を元の白い図面の下に敷く（白い線と色付きの文字は隠れない）
    const PATH_STYLE = 'fill:none;stroke-width:4px;vector-effect:non-scaling-stroke;stroke-linecap:round;stroke-linejoin:round;opacity:.7;pointer-events:none';
    S.ov.innerHTML = (d.shapes || []).map((s) => '<path d="' + s.d + '" style="' + PATH_STYLE + '" stroke="' + s.color + '"/>').join('');
    S.ov.style.display = S.ovOn ? '' : 'none';
    S.apply();

    // 凡例は1記号1行: 文字があれば色の四角、図形があれば色の線を出し（両方なら 四角・線）、ラベルが続く（記号の文字は付けない）
    S.legendHtml = '<h4>' + esc(d.title || d.fname || '図面') + '</h4>' + (d.legend || []).map((l) =>
      '<div class="lv-row"><span class="lv-marks">' +
      (l[2] ? '<span class="lv-sw" style="background:' + l[1] + '"></span>' : '') +
      (l[3] ? '<span class="lv-line" style="border-top-color:' + l[1] + '"></span>' : '') +
      '</span><span>' + esc(l[0]) + '</span></div>').join('') +
      (d.missing ? '<div class="lv-warn">図面上で見つからない文字 ' + d.missing + ' 件</div>' : '');
    let h = S.legendHtml +
      '<h4>操作</h4><button data-act="fit">全体表示</button>' +
      (d.items.length || (d.shapes || []).length ? '<button data-act="focus">強調箇所</button>' : '') +
      ((d.shapes || []).length ? '<button data-act="ov">図形 ' + (S.ovOn ? 'オフ' : 'オン') + '</button>' : '') + '<button data-act="fs">' +
      (document.fullscreenElement ? '全画面を終了' : '全画面') + '</button><button data-act="pop">別ウィンドウ</button><div id="cv-fsnote" style="color:#e8a"></div>' +
      zoomSliderHtml() + '<div style="color:#888;margin-top:6px;line-height:1.5">ホイール・ピンチ: 拡大縮小<br>ドラッグ: 移動<br>ダブルクリック: 全体表示</div>' +
      (d.hasFont ? '' : '<div class="lv-warn" style="margin-top:8px">日本語フォントが見つからないため、日本語の文字は表示されません。</div>');
    S.side.innerHTML = h;
    bindZoomSlider(S.side);
    S.side.querySelectorAll('button[data-act]').forEach((b) => b.addEventListener('click', () => {
      const act = b.getAttribute('data-act');
      if (act === 'fit') { S.vb = S.vb0.slice(); S.apply(); return; }
      if (act === 'focus') { focusMarked(); return; }
      if (act === 'ov') { S.ovOn = !S.ovOn; render(); return; }
      const note = S.side.querySelector('#cv-fsnote'); note.textContent = '';
      if (act === 'pop') { openPopup(note); return; }
      if (document.fullscreenElement) { document.exitFullscreen(); return; }
      const p = S.wrap.requestFullscreen ? S.wrap.requestFullscreen() : null;
      if (!p) { note.textContent = 'この環境では全画面にできません'; return; }
      p.catch(() => { note.textContent = 'この環境では全画面にできません'; });
    }));
  };
  S.render = render;
  render();
}
