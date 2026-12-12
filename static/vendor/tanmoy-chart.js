/* Copied from tmmity3-max/tradingjournalwithtanmoy (public/tanmoy-chart.js) with one addition for the
 * swing dashboard: data.extra = {lines, levels, marks, segs} is drawn on the price pane (moving averages,
 * entry / stop / target levels, buy and sell marks, pattern lines), and the readout shows the extra lines. */
/* TANMOY SETUP chart: a canvas chart ported from India Base Scanner (web/app.js PriceChart),
 * without its SMA lines and Ichimoku view, plus the Rohit Setup overlays.
 *   Price pane:  candles or OHLC bars, Bollinger Bands (20, 2), 20 SMA, 40 EMA, bases as boxes
 *                with their pivot and breakout marker, drawings (tanmoy-draw.js), last-price tag
 *   Volume pane: volume bars, EMA of volume, HVY / HVQ tags, relative volume, "E" earnings badges
 *   RMI pane:    RMI line and its 9 EMA, zero line, New Buy / New Sell marks
 *   RS pane:     RS line vs an index, its average, dots at new RS highs (pink = before price), RS score
 * Sniper Entry/Exit layout (data.sniper from sniper-calc.js): the same panes, but the price pane shows
 * EMA 9 / 21 with their ribbon, VWAP, BUY / SELL labels, black signal bars and orange retest bars, the
 * latest trade's entry, stop and five targets, and the indicator's dashboard (bottom left).
 * SEPA BREAKOUT SETUP layout (data.mama): the same panes, with EMA 50 (the SEPA Trend Template rows live in the page's fundamentals box), the EMA 200 / 50 trend background and the
 * no signal labels, stop lines or shift zones on price (kept clean); Settings > Backtest shows the 52-week-high
 * breakout signals' trade statistics (breakout-signals.js).
 * Momentum Shift (data.mshift from momshift-calc.js, also in the MaMA layout): a Momentum pane at the bottom
 * (momentum, its gradient fill, orange average, ▲ ▼ shifts) and, on price, ▲ ▼ △ ▽ marks and shift zones.
 * Scroll or pinch to zoom, drag to pan, drag / scroll the price scale to stretch it,
 * double-click to reset; keys + - arrows A (auto) L (log) 0 (reset). */
(function () {
  'use strict';
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const nf0 = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });
  const nf2 = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const signed = (v) => (v >= 0 ? '+' : '') + v.toFixed(2);
  const COL = { bb: '#F59E0B', sma: '#F59E0B', ema: '#2563EB', rmi: '#16A34A', rmiS: '#DC2626', zero: '#2563EB', vma: '#FF9800', hvy: '#26C6DA', earn: '#7C3AED' };

  function niceTicks(lo, hi, count) {
    const raw = (hi - lo) / count, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const stepV = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) || raw;
    const out = [];
    for (let t = Math.ceil(lo / stepV) * stepV; t <= hi; t += stepV) out.push(+t.toFixed(6));
    return out;
  }
  function logTicks(lo, hi, count) {
    const out = [];
    for (let k = Math.floor(Math.log10(lo)) - 1; k <= Math.ceil(Math.log10(hi)); k++)
      for (const m of [1, 1.5, 2, 3, 5, 7]) { const t = m * Math.pow(10, k); if (t >= lo && t <= hi) out.push(t); }
    if (out.length <= count) return out.length >= 4 ? out : niceTicks(lo, hi, count);
    const stepK = Math.ceil(out.length / count);
    return out.filter((_, i) => i % stepK === 0);
  }
  function fmtAxis(v) {
    if (Math.abs(v) >= 100000) return nf0.format(Math.round(v / 1000)) + 'k';
    if (Math.abs(v) >= 1000) return nf0.format(v);
    return nf2.format(v).replace(/\.00$/, '');
  }

  // Pane sizes (price, volume, RMI, RS) as weights; dragged by the lines between the panes, kept in this browser
  const PANE_KEY = 'tc-panes', PANE_DEF = { price: 52, vol: 12, rmi: 18, rs: 18, mom: 18 }, PANE_MIN = 30;
  function loadPanes(key = PANE_KEY, def = PANE_DEF) {
    try {
      const j = JSON.parse(localStorage.getItem(key) || 'null');
      if (j && ['price', 'vol', 'rmi', 'rs'].every((k) => j[k] > 0)) return Object.assign({}, def, j);   // panes added later get their default
    } catch (e) { /* bad JSON */ }
    return Object.assign({}, def);
  }
  // Sniper Entry/Exit colours (TradingView's color.green / red / lime / maroon / orange, the indicator's turquoise)
  const SN = { g: '#4CAF50', r: '#FF5252', lime: '#00E676', maroon: '#880E4F', orange: '#FF9800', blue: '#2962FF', tq: '#40E0D0',
    t3: 'rgb(0,150,0)', t4: 'rgb(0,100,0)', t5: 'rgb(0,70,0)', gray: '#787B86', dash: '#FFF9C4' };

  class Chart {
    constructor(canvas, opts = {}) {
      this.cv = canvas; this.ctx = canvas.getContext('2d');
      this.readout = opts.readout || null;
      this.onScale = opts.onScale || null;
      this.c = null; this.hover = -1; this.hoverY = -1;
      this.auto = true; this.log = false; this.yLo = 0; this.yHi = 1;
      this.pointers = new Map();
      this.type = opts.type || 'candles';
      this.showBases = opts.bases !== false;
      this.simple = !!opts.simple;                       // card view (the half chart beside a scanner table): no RMI pane
      this.snipMode = opts.snipDash || 'compact';        // Sniper dashboard: 'compact' | 'full' | 'off'
      this.onSnipDash = opts.onSnipDash || null;
      this.onBar = opts.onBar || null;                  // called with the hovered (or last) bar index when it changes
      this._bar = -2;
      this.mamaBT = !!opts.mamaBT;                       // MaMA layout: show the backtest
      this.drawLayer = null; this.geo = null;
      this.panes = loadPanes();
      this.bind();
      new ResizeObserver(() => this.draw()).observe(canvas);
    }

    /** c: {symbol, interval, d, o, h, l, c, v, ov: {bbU, bbL, sma20, ema40, rmi, rmiS, act}, rs, vx, bases}. keep: keep the view (live refresh). */
    setData(c, keep) {
      const prevN = this.n, wasEnd = this.c && this.end >= prevN;
      this.c = c; this.hover = -1; this._bar = -2;
      if (this.drawLayer) this.drawLayer.setData(c);
      if (keep && prevN) {
        const add = this.n - prevN;
        if (wasEnd && add) { this.start += add; this.end += add; }
        this.clampX(); this.draw();
      } else { this.auto = true; this.reset(); }
      this.emit();
    }
    clear() { this.c = null; this.geo = null; this.draw(); }
    /** Earnings dates (ISO strings) for the "E" markers in the volume pane; est = the expected (not yet announced) one. */
    setEarnings(dates, est) { this.earnDates = Array.isArray(dates) ? dates.slice().sort() : []; this.earnEst = est || null; this.draw(); }
    /** Earnings dates placed on bars: [{i, d, future}]. Future dates sit past the last bar. */
    earnings() {
      const c = this.c, list = this.earnDates || [];
      if (!c || !list.length) return [];
      const n = this.n, wk = c.interval === '1wk', last = c.d[n - 1], out = [];
      const day = (s) => Date.parse(s + 'T00:00:00Z') / 864e5;
      for (const d of list) {
        if (d < c.d[0]) continue;
        if (d > last && !(wk && day(d) - day(last) < 7)) {
          let k = 0;                                   // bars ahead: weekdays (daily) or weeks
          if (wk) k = Math.ceil((day(d) - day(last) - 6) / 7);
          else for (let t = day(last) + 1; t <= day(d); t++) { const w = new Date(t * 864e5).getUTCDay(); if (w && w < 6) k++; }
          out.push({ i: n - 1 + Math.max(1, k), d, future: true });
          continue;
        }
        let j = 0;
        if (wk) { j = n - 1; while (j > 0 && c.d[j] > d) j--; }
        else { while (j < n - 1 && c.d[j] < d) j++; }
        if (!out.length || out[out.length - 1].i !== j) out.push({ i: j, d, future: false });
      }
      return out;
    }
    emit() { if (this.onScale) this.onScale({ auto: this.auto, log: this.log }); }
    get n() { return this.c ? this.c.c.length : 0; }
    /** Readout text: the results date on the hovered bar, else the next one coming up. */
    earnText(hv) {
      const ed = (d) => new Date(d + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
      const earn = this.earnings();
      const hx = hv >= 0 && this.earnStep ? (hv - this.start + 0.5) * this.earnStep : null;
      const near = hx == null ? null : (this.earnHit || []).filter((h) => !h.e.future && Math.abs(h.x - hx) <= 9)
        .sort((p, q) => Math.abs(p.x - hx) - Math.abs(q.x - hx))[0];
      const on = near ? near.e : hv >= 0 && earn.find((e) => !e.future && e.i === hv);
      if (on) return `<span class="tc-k-earn">Results <b>${ed(on.d)}</b></span>`;
      const next = earn.find((e) => e.future);
      if (!next) return '';
      return `<span class="tc-k-earn">${next.d === this.earnEst ? 'Expected results' : 'Next results'} <b>${ed(next.d)}</b></span>`;
    }
    get lead() { return 3; }
    defaultBars() { return Math.min(this.n, this.c && this.c.interval === '1wk' ? 156 : 250); }
    reset() { this.auto = true; this.show(this.defaultBars()); this.emit(); }
    show(bars) {
      if (!this.c) return;
      bars = Math.min(this.n, bars);
      this.end = this.n + this.lead; this.start = this.end - bars - this.lead;
      this.auto = true; this.clampX(); this.draw(); this.emit();
    }
    setAuto(v) { this.auto = v; this.draw(); this.emit(); }
    setLog(v) {
      const lo = this.inv(this.yLo), hi = this.inv(this.yHi);
      this.log = v; this.yLo = this.fwd(lo); this.yHi = this.fwd(hi);
      this.draw(); this.emit();
    }
    setType(t) { this.type = t === 'bars' ? 'bars' : 'candles'; this.draw(); }
    setBases(on) { this.showBases = !!on; this.draw(); }
    setSnipDash(m) { this.snipMode = m; this.draw(); }
    setMamaBT(on) { this.mamaBT = !!on; this.draw(); }
    fwd(p) { return this.log ? Math.log(Math.max(p, 1e-6)) : p; }
    inv(v) { return this.log ? Math.exp(v) : v; }
    // Widest view: all bars plus room on the right
    maxSpan() { return Math.round(this.n * 1.5) + 20; }
    clampX() {
      const n = this.n, span = Math.max(15, Math.min(this.maxSpan(), this.end - this.start));
      // the right edge may run past the last bar by up to 80% of the view, so the last bar can sit
      // at the middle of the chart or further left (room to draw targets / projections)
      const maxEnd = n + this.lead + Math.max(6, span * 0.8);
      if (this.end - span > n - 5) this.end = n - 5 + span;          // keep a few bars on screen
      this.start = this.end - span;
      if (this.end > maxEnd) { this.end = maxEnd; this.start = this.end - span; }
      if (this.start < -span * 0.5) { this.start = -span * 0.5; this.end = this.start + span; }
    }
    zoom(factor, anchor = 0.85) {
      if (!this.c) return;
      const span = this.end - this.start, a = this.start + span * anchor;
      const ns = Math.max(15, Math.min(this.maxSpan(), span * factor));
      this.start = a - ns * anchor; this.end = this.start + ns;
      this.clampX(); this.draw();
    }
    zoomY(factor) {
      const mid = (this.yLo + this.yHi) / 2, half = (this.yHi - this.yLo) / 2 * factor;
      this.yLo = mid - half; this.yHi = mid + half;
      if (this.auto) { this.auto = false; this.emit(); }
      this.draw();
    }
    setSimple(v) { this.simple = !!v; this.draw(); }
    pan(bars) { if (!this.c) return; this.start += bars; this.end += bars; this.clampX(); this.draw(); }

    axisW() { return this.simple ? 52 : 64; }
    plotW() { return this.cv.clientWidth - this.axisW(); }
    paneKeys() {
      let k = this.c && this.c.rs ? ['price', 'vol', 'rmi', 'rs'] : ['price', 'vol', 'rmi'];
      if (this.simple) k = k.filter((x) => x !== 'rmi');
      return this.c && this.c.mshift ? k.concat('mom') : k;
    }
    paneWeights() {
      const w = Object.assign({}, this.panes);
      if (!(this.c && this.c.rs)) w.rmi += w.rs;          // no RS pane: RMI takes its room
      if (this.simple) { w.price += w.rmi * 0.6; w.rs += w.rmi * 0.4; }   // card view: the RMI room goes to price and RS
      return w;
    }
    layout() {
      const H = this.cv.clientHeight, hasRS = !!(this.c && this.c.rs);
      const dateH = 16, gap = this.simple ? 6 : 10, keys = this.paneKeys(), w = this.paneWeights();
      const avail = Math.max(keys.length * PANE_MIN, H - dateH - gap * (keys.length - 1));
      const sum = keys.reduce((a, k) => a + w[k], 0), hs = {};
      let used = 0;
      keys.forEach((k, i) => {
        hs[k] = i === keys.length - 1 ? avail - used : Math.max(PANE_MIN, Math.round(avail * w[k] / sum));
        used += hs[k];
      });
      // y of each line between two panes (middle of the gap), with the panes above / below it
      const splits = [];
      let y = 0;
      keys.forEach((k, i) => {
        y += hs[k];
        if (k === 'vol') y += dateH;                       // the date row, under the volume bars
        if (i < keys.length - 1) { splits.push({ y: y + gap / 2, a: k, b: keys[i + 1] }); y += gap; }
      });
      return { H, dateH, gap, priceH: hs.price, volH: hs.vol, rmiH: hs.rmi || 0, rsH: hasRS ? hs.rs : 0, momH: hs.mom || 0, hasRS, avail, hs, splits };
    }
    splitAt(x, y) {
      if (x > this.plotW()) return null;
      return this.layout().splits.find((s) => Math.abs(y - s.y) <= 6) || null;
    }
    resetPanes() {
      this.panes = Object.assign({}, PANE_DEF);
      try { localStorage.removeItem(PANE_KEY); } catch (e) { /* ignore */ }
      this.draw();
    }
    xToIndex(x) { return Math.floor(this.start + x / this.plotW() * (this.end - this.start)); }
    inPriceAxis(x, y) { return x > this.plotW() && y < this.layout().priceH; }

    bind() {
      const cv = this.cv;
      cv.addEventListener('wheel', (e) => {
        if (!this.c) return;
        e.preventDefault();
        if (this.inPriceAxis(e.offsetX, e.offsetY)) { this.zoomY(e.deltaY > 0 ? 1.08 : 1 / 1.08); return; }
        if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) {
          const d = e.shiftKey ? e.deltaY : e.deltaX;
          this.pan(d / this.plotW() * (this.end - this.start));
        } else this.zoom(e.deltaY > 0 ? 1.12 : 1 / 1.12, Math.min(1, Math.max(0, e.offsetX / this.plotW())));
      }, { passive: false });
      cv.addEventListener('pointerdown', (e) => {
        if (!this.c) return;
        try { cv.setPointerCapture(e.pointerId); } catch (err) { /* pointer already gone */ }
        cv.focus({ preventScroll: true });
        const sp = this.pointers.size === 0 && this.splitAt(e.offsetX, e.offsetY);
        if (sp) {
          const L = this.layout();
          this.split = { id: e.pointerId, y: e.offsetY, a: sp.a, b: sp.b, ha: L.hs[sp.a], hb: L.hs[sp.b], avail: L.avail };
          return;
        }
        const sb = this.snipBox;   // click the Sniper dashboard: switch between its short and full view
        if (sb && this.pointers.size === 0 && e.offsetX >= sb.x && e.offsetX <= sb.x + sb.w && e.offsetY >= sb.y && e.offsetY <= sb.y + sb.h) {
          this.snipMode = this.snipMode === 'full' ? 'compact' : 'full';
          if (this.onSnipDash) this.onSnipDash(this.snipMode);
          this.draw(); return;
        }
        if (this.drawLayer && this.pointers.size === 0 && this.drawLayer.down(e)) { this.drawing = e.pointerId; return; }
        this.pointers.set(e.pointerId, { x: e.offsetX, y: e.offsetY });
        if (this.inPriceAxis(e.offsetX, e.offsetY) && this.pointers.size === 1) { this.axisDrag = { y: e.offsetY, lo: this.yLo, hi: this.yHi }; return; }
        this.drag = { x: e.offsetX, y: e.offsetY, start: this.start, end: this.end, lo: this.yLo, hi: this.yHi };
        if (this.pointers.size === 2) this.pinch = { d: this.pinchDist(), start: this.start, end: this.end, mid: this.pinchMid() };
        cv.classList.add('grabbing');
      });
      cv.addEventListener('pointermove', (e) => {
        if (!this.c) return;
        const x = e.offsetX, y = e.offsetY;
        if (this.split) {
          if (this.split.id !== e.pointerId) return;
          const S = this.split, tot = S.ha + S.hb;
          const ha = Math.max(PANE_MIN, Math.min(tot - PANE_MIN, S.ha + (y - S.y)));
          const ws = this.paneWeights(), keys = this.paneKeys(), sum = keys.reduce((a, k) => a + ws[k], 0);
          const wa = ha / S.avail * sum, wb = (tot - ha) / S.avail * sum;
          this.panes[S.a] = wa;
          if (S.b === 'rmi' && !this.c.rs) this.panes.rmi = Math.max(1, wb - this.panes.rs); else this.panes[S.b] = wb;
          this.draw(); return;
        }
        cv.classList.toggle('on-split', this.pointers.size === 0 && !this.drawing && !!this.splitAt(x, y));
        if (this.drawLayer && this.pointers.size === 0 && this.drawLayer.move(e, this.drawing === e.pointerId)) {
          this.hover = x > this.plotW() ? -1 : this.xToIndex(x); this.hoverY = y; this.draw(); return;
        }
        if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, { x, y });
        cv.classList.toggle('on-axis', this.inPriceAxis(x, y));
        if (this.axisDrag) {
          const f = Math.exp((y - this.axisDrag.y) / 160);
          const mid = (this.axisDrag.lo + this.axisDrag.hi) / 2, half = (this.axisDrag.hi - this.axisDrag.lo) / 2 * f;
          this.yLo = mid - half; this.yHi = mid + half;
          if (this.auto) { this.auto = false; this.emit(); }
          this.draw(); return;
        }
        if (this.pinch && this.pointers.size === 2) {
          const f = this.pinch.d / Math.max(10, this.pinchDist());
          const span = this.pinch.end - this.pinch.start, a = this.pinch.mid / this.plotW();
          const ns = Math.max(15, Math.min(this.maxSpan(), span * f)), anchorIdx = this.pinch.start + span * a;
          this.start = anchorIdx - ns * a; this.end = this.start + ns;
          this.clampX(); this.draw(); return;
        }
        if (this.drag && this.pointers.size === 1) {
          const dx = x - this.drag.x, per = (this.drag.end - this.drag.start) / this.plotW();
          this.start = this.drag.start - dx * per; this.end = this.drag.end - dx * per;
          this.clampX();
          if (!this.auto) {
            const dy = y - this.drag.y, pp = (this.drag.hi - this.drag.lo) / this.layout().priceH;
            this.yLo = this.drag.lo + dy * pp; this.yHi = this.drag.hi + dy * pp;
          }
        }
        this.hover = x > this.plotW() ? -1 : this.xToIndex(x); this.hoverY = y;
        this.draw();
      });
      const up = (e) => {
        if (this.split && this.split.id === e.pointerId) {
          this.split = null;
          try { localStorage.setItem(PANE_KEY, JSON.stringify(this.panes)); } catch (err) { /* storage full */ }
          return;
        }
        if (this.drawing === e.pointerId) { this.drawing = null; this.drawLayer.up(e); return; }
        this.pointers.delete(e.pointerId);
        if (this.pointers.size < 2) this.pinch = null;
        if (this.pointers.size === 0) { this.drag = null; this.axisDrag = null; cv.classList.remove('grabbing'); }
      };
      cv.addEventListener('pointerup', up);
      cv.addEventListener('pointercancel', up);
      cv.addEventListener('pointerleave', (e) => { if (e.pointerType === 'mouse') { this.hover = -1; this.hoverY = -1; if (this.drawLayer) this.drawLayer.hoverIt = null; this.draw(); } });
      cv.addEventListener('dblclick', (e) => {
        if (this.splitAt(e.offsetX, e.offsetY)) { this.resetPanes(); return; }
        if (this.drawLayer && this.drawLayer.dblclick(e)) return;
        if (this.inPriceAxis(e.offsetX, e.offsetY)) this.setAuto(true); else this.reset();
      });
      cv.addEventListener('keydown', (e) => {
        if (e.altKey || e.ctrlKey || e.metaKey) return;      // Alt+key picks drawing tools
        const k = e.key;
        if (k === '+' || k === '=') this.zoom(1 / 1.25);
        else if (k === '-' || k === '_') this.zoom(1.25);
        else if (k === 'ArrowLeft') this.pan(-(this.end - this.start) * 0.1);
        else if (k === 'ArrowRight') this.pan((this.end - this.start) * 0.1);
        else if (k === 'ArrowUp' && e.shiftKey) this.zoomY(1 / 1.1);   // plain ↑ ↓ step to the next stock (page-wide)
        else if (k === 'ArrowDown' && e.shiftKey) this.zoomY(1.1);
        else if (k === 'a' || k === 'A') this.setAuto(!this.auto);
        else if (k === 'l' || k === 'L') this.setLog(!this.log);
        else if (k === '0') this.reset();
        else return;
        e.preventDefault();
      });
    }
    pinchDist() { const [a, b] = [...this.pointers.values()]; return Math.hypot(a.x - b.x, a.y - b.y); }
    pinchMid() { const [a, b] = [...this.pointers.values()]; return (a.x + b.x) / 2; }

    /** Momentum Shift on the price pane: ▲ ▼ (△ ▽ when the shift starts beyond zero) and the shift zones. */
    drawMomShift(Q, g) {
      const ctx = this.ctx, c = this.c, { X, Y, i0, i1, plotW, font } = g;
      const rgba = (hexc, a) => `rgba(${parseInt(hexc.slice(1, 3), 16)},${parseInt(hexc.slice(3, 5), 16)},${parseInt(hexc.slice(5, 7), 16)},${a})`;
      const all = Q.zones.concat(Q.open);
      // fills between neighbouring levels of one set, then the level lines (fainter for the nearer levels)
      const byG = {};
      for (const z of all) (byG[z.g] = byG[z.g] || {})[z.k] = z;
      for (const gid in byG) {
        const G = byG[gid];
        for (let k = 0; k < 5; k++) {
          const a = G[k], b = G[k + 1]; if (!a || !b) continue;
          const xa = Math.max(a.x1, b.x1), xb = Math.min(a.x2, b.x2);
          if (xb <= xa || xb < i0 - 1 || xa > i1 + 30) continue;
          ctx.fillStyle = rgba(a.up ? Q.colors.up : Q.colors.dn, 0.1 + 0.05 * k);
          const x0 = Math.max(-5, X(xa)), x1 = Math.min(plotW, X(xb));
          ctx.fillRect(x0, Math.min(Y(a.y), Y(b.y)), x1 - x0, Math.abs(Y(a.y) - Y(b.y)));
        }
      }
      for (const z of all) {
        const lo = Math.min(z.x1, z.x2), hi = Math.max(z.x1, z.x2);
        if (hi < i0 - 1 || lo > i1 + 30) continue;
        const y = Math.round(Y(z.y)) + 0.5;
        ctx.strokeStyle = rgba(z.up ? Q.colors.up : Q.colors.dn, 0.4 + 0.1 * z.k); ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(Math.max(-5, X(z.x1)), y); ctx.lineTo(Math.min(plotW, X(z.x2)), y); ctx.stroke();
      }
      // numbers 1-5 on the newest set's open levels
      ctx.font = `600 10px ${font}`; ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
      for (const z of Q.open) {
        if (z.g !== Q.lastGroup || !z.k) continue;
        const x = X(z.x1);
        if (x < 0 || x > plotW + 2) continue;
        ctx.fillStyle = rgba(z.up ? Q.colors.up : Q.colors.dn, 0.4 + 0.1 * z.k);
        ctx.fillText(String(z.k), Math.min(x, plotW) - 2, Y(z.y));
      }
      // the ▲ ▼ shift marks are drawn in the Momentum pane only (on price they read as extra entry signals)
      ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.font = `11px ${font}`;
    }

    /** SEPA layout on the price pane: no signal labels (kept clean); Settings > Backtest shows the
     *  breakout signals' trade statistics. Daily charts only. */
    drawMama(M, g) {
      const ctx = this.ctx, c = this.c, { X, Y, i0, i1, n, plotW, priceH, font } = g;
      ctx.font = `600 9px ${font}`; ctx.textBaseline = 'bottom'; ctx.textAlign = 'right';
      ctx.fillStyle = '#009688'; ctx.fillText('☼☾', plotW - 6, priceH - 4);
      const T = M.sig;
      if (!T) { ctx.textAlign = 'left'; ctx.textBaseline = 'middle'; ctx.font = `11px ${font}`; return; }
      const COLS = { teal: '#009688', red: '#F23645' };
      // no BUY / EXIT / SL labels or stop line on the chart: it stays clean (the signals still feed Settings > Backtest)
      ctx.textAlign = 'left';
      if (!this.mamaBT) { ctx.font = `11px ${font}`; return; }
      // trade statistics of these signals over the loaded history
      const S = T.stats, f1 = (v) => v.toFixed(1), O = S.open;
      const lines = [
        `Signal backtest | 1D | ${f1(S.years)} yrs | long only`,
        `Trades : ${S.trades} | Win rate : ${f1(S.winRate)}% | Profit factor : ${S.pf === Infinity ? '∞' : S.pf.toFixed(2)}`,
        `Avg win : +${f1(S.avgWin)}% | Avg loss : ${f1(S.avgLoss)}% | Compounded : ${f1(S.gain)}%`,
        O ? `Open ${O.kind} : entry ${O.entry.toFixed(2)} | stop ${O.stop.toFixed(2)} | ${O.unreal >= 0 ? '+' : ''}${f1(O.unreal)}%` : 'Status : flat',
      ];
      ctx.font = `10px ${font}`;
      const lh = 13, pad = 6, w = Math.max(...lines.map((t) => ctx.measureText(t).width)) + pad * 2, hgt = lines.length * lh + pad;
      if (w + 20 > plotW || hgt + 10 > priceH) { ctx.font = `11px ${font}`; return; }
      const x = Math.max(4, Math.min(X(n - 1 + 5), plotW - w - 4)), yc = Y(c.c[n - 1]);
      const y = Math.max(4, Math.min(yc - hgt / 2, priceH - hgt - 4));
      ctx.fillStyle = S.gain > 0 ? COLS.teal : S.gain < 0 ? COLS.red : '#787B86'; ctx.globalAlpha = 0.92;
      ctx.beginPath(); ctx.roundRect ? ctx.roundRect(x, y, w, hgt, 4) : ctx.rect(x, y, w, hgt); ctx.fill(); ctx.globalAlpha = 1;
      ctx.fillStyle = '#fff'; ctx.textBaseline = 'middle';
      lines.forEach((t, k) => ctx.fillText(t, x + pad, y + pad / 2 + k * lh + lh / 2));
      ctx.font = `11px ${font}`;
    }

    /** Sniper Entry/Exit on the price pane: BUY / SELL labels, the latest trade's lines and labels, the dashboard. */
    drawSniper(S, g) {
      const ctx = this.ctx, c = this.c, { X, Y, step, i0, i1, n, plotW, priceH, font } = g;
      // BUY under the bar, SELL over it (TradingView's labelup / labeldown)
      ctx.font = `600 10px ${font}`; ctx.textBaseline = 'middle'; ctx.textAlign = 'center';
      const tagShape = (x, y, text, bg, below) => {
        const w = ctx.measureText(text).width + 10, h = 16, a = 5, top = below ? y + a : y - a - h;
        ctx.fillStyle = bg; ctx.beginPath();
        if (below) { ctx.moveTo(x, y); ctx.lineTo(x + a, top); ctx.lineTo(x + w / 2, top); ctx.lineTo(x + w / 2, top + h); ctx.lineTo(x - w / 2, top + h); ctx.lineTo(x - w / 2, top); ctx.lineTo(x - a, top); }
        else { ctx.moveTo(x, y); ctx.lineTo(x + a, top + h); ctx.lineTo(x + w / 2, top + h); ctx.lineTo(x + w / 2, top); ctx.lineTo(x - w / 2, top); ctx.lineTo(x - w / 2, top + h); ctx.lineTo(x - a, top + h); }
        ctx.closePath(); ctx.fill();
        ctx.fillStyle = '#fff'; ctx.fillText(text, x, top + h / 2 + 0.5);
      };
      for (const i of S.buy) if (i >= i0 && i <= i1) tagShape(X(i), Y(c.l[i]) + 3, 'BUY', SN.g, true);
      for (const i of S.sell) if (i >= i0 && i <= i1) tagShape(X(i), Y(c.h[i]) - 3, 'SELL', SN.r, false);
      ctx.textAlign = 'left';
      // the latest trade: entry (blue), stop (red), TP1-5 (green, turquoise once reached), from the signal bar to the right
      const T = S.trade;
      if (T) {
        const x0 = Math.max(0, X(T.i)), lv = [
          { p: T.entry, col: SN.blue, w: 2, txt: 'ENTRY: ' + T.entry.toFixed(2), lab: SN.blue },
          { p: T.sl, col: SN.r, w: 2, txt: 'SL: ' + T.sl.toFixed(2), lab: SN.r },
        ];
        const tc = [SN.g, SN.g, SN.t3, SN.t4, SN.t5], tw = [1, 1, 2, 2, 3];
        T.t.forEach((p, k) => lv.push({ p, col: T.hit[k] ? SN.tq : tc[k], w: tw[k], dash: k < 2, lab: tc[k],
          txt: (k === 2 ? 'TP3 (1:3 RR): ' : `TP${k + 1}: `) + p.toFixed(2) + (T.hit[k] && k ? ' 🔥' : '') }));
        ctx.font = `600 10px ${font}`;
        const lx = Math.min(X(n - 1 + 12), plotW - 4);   // labels 12 bars right of the last bar, kept on screen
        for (const L of lv) {
          const y = Math.round(Y(L.p)) + 0.5;
          if (y < -10 || y > priceH + 10) continue;
          ctx.strokeStyle = L.col; ctx.lineWidth = L.w; ctx.setLineDash(L.dash ? [5, 4] : []);
          ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(plotW, y); ctx.stroke(); ctx.setLineDash([]);
          const w = ctx.measureText(L.txt).width + 10, x = Math.max(4, Math.min(Math.max(x0, lx), plotW - w - 2));
          ctx.fillStyle = L.lab; ctx.beginPath(); ctx.moveTo(x - 5, y); ctx.lineTo(x, y - 8); ctx.lineTo(x + w, y - 8); ctx.lineTo(x + w, y + 8); ctx.lineTo(x, y + 8); ctx.closePath(); ctx.fill();
          ctx.fillStyle = '#fff'; ctx.fillText(L.txt, x + 5, y + 0.5);
        }
      }
      // dashboard, bottom left: the indicator's 16-row table, or (default) just its scores, bias and status
      this.snipBox = null;
      if (this.snipMode === 'off') return;
      const D = S.dash, f1 = (v) => (v == null ? '–' : v.toFixed(1)), f2 = (v) => (v == null ? '–' : v.toFixed(2));
      const biasCol = D.bias === 'STRONG BULL' ? SN.g : D.bias === 'STRONG BEAR' ? SN.r : SN.gray;
      const stCol = { 'NEW BUY': SN.g, 'NEW SELL': SN.r, 'ACTIVE BUY': SN.lime, 'ACTIVE SELL': SN.maroon }[D.status] || SN.gray;
      const ltfLabel = this.c.interval === '1wk' ? '1D RSI' : '15m RSI';
      const rows = [
        ['BULL SCORE', Math.round(D.bull) + '%', '#fff', SN.g, '#fff'],
        ['BEAR SCORE', Math.round(D.bear) + '%', '#fff', SN.r, '#fff'],
        ['MARKET BIAS', D.bias, '#fff', '#000', '#fff', biasCol],
        ['Price/VWAP', D.aboveVwap ? 'ABOVE' : 'BELOW', D.aboveVwap ? SN.g : SN.r],
        ['RSI (14)', f1(D.rsi), D.rsi > 50 ? SN.g : SN.r],
        ['MACD Trend', D.macd > D.macdSig ? 'BULL' : 'BEAR', D.macd > D.macdSig ? SN.g : SN.r],
        ['ADX Power', f1(D.adx), D.adx > 25 ? SN.g : SN.gray],
        ['EMA Cross', D.emaBull ? 'BULL' : 'BEAR', D.emaBull ? SN.g : SN.r],
        ['ATR 14', f2(D.atr), '#000'],
        ['Vol Status', D.volHigh ? 'HIGH' : 'LOW', D.volHigh ? SN.g : SN.gray],
        [ltfLabel, D.ltfRsi == null ? 'n/a' : f1(D.ltfRsi), D.ltfRsi == null ? SN.gray : D.ltfRsi > 50 ? SN.g : SN.r],
        ['MACD Main', f2(D.macd), '#000'],
        ['MACD Sig', f2(D.macdSig), '#000'],
        ['Trend Str', D.adx > 25 ? 'STRONG' : 'WEAK', D.adx > 25 ? SN.g : SN.r],
        ['Status', D.status, stCol],
        ['Sniper Mode', 'KHANSAAB V.02', SN.blue],
      ];
      const full = this.snipMode === 'full' && priceH >= 17 * 15 + 16;   // the full table only when it fits
      if (!full) rows.splice(3, 13, rows[14]);   // BULL, BEAR, BIAS, Status
      rows.push([full ? '▴ less' : this.snipMode === 'full' ? '▾ more (taller chart)' : '▾ more', '', SN.gray]);
      const rh = full ? 15 : 14, pad = 5;
      ctx.font = `600 10px ${font}`;
      const cw0 = Math.max(...rows.map((r) => ctx.measureText(r[0]).width)) + pad * 2;
      const cw1 = Math.max(...rows.map((r) => ctx.measureText(r[1]).width)) + pad * 2;
      const hgt = rows.length * rh;
      if (hgt + 16 > priceH || cw0 + cw1 + 16 > plotW) return;   // too small to show it
      const bx = 8, by = priceH - hgt - 8;
      this.snipBox = { x: bx, y: by, w: cw0 + cw1, h: hgt };
      ctx.globalAlpha = full ? 1 : 0.92;
      rows.forEach((r, k) => {
        const y = by + k * rh, head = k < 3;
        ctx.fillStyle = head ? r[3] : SN.dash; ctx.fillRect(bx, y, cw0, rh);
        ctx.fillStyle = head ? (r[5] || r[3]) : SN.dash; ctx.fillRect(bx + cw0, y, cw1, rh);
        ctx.strokeStyle = 'rgba(120,123,134,.4)'; ctx.lineWidth = 1; ctx.strokeRect(bx + 0.5, y + 0.5, cw0 + cw1 - 1, rh - 1);
        ctx.textAlign = 'left'; ctx.fillStyle = head ? r[2] : k === rows.length - 1 ? SN.gray : '#000'; ctx.fillText(r[0], bx + pad, y + rh / 2 + 0.5);
        ctx.textAlign = 'right'; ctx.fillStyle = head ? r[4] : r[2]; ctx.fillText(r[1], bx + cw0 + cw1 - pad, y + rh / 2 + 0.5);
      });
      ctx.globalAlpha = 1; ctx.textAlign = 'left'; ctx.font = `11px ${font}`;
      if (D.checks < 7 && full) { ctx.fillStyle = SN.gray; ctx.font = `9px ${font}`; ctx.fillText(`scores out of ${D.checks} checks`, bx, by - 6); ctx.font = `11px ${font}`; }
    }

    /** Swing dashboard overlays: lines [{label, color, data, width, dash}], levels [{price, color, label}],
     *  marks [{i, price, kind: 'buy' | 'sell', text}], segs [{i0, p0, i1, p1, color}]. */
    drawExtra(E, g) {
      const ctx = this.ctx, { X, Y, step, i0, i1, plotW, font, line } = g;
      for (const L of E.lines || []) line(L.data, L.color || '#2563EB', Y, L.width || 1.3, L.dash);
      for (const s of E.segs || []) {
        if (Math.max(s.i0, s.i1) < i0 - 1 || Math.min(s.i0, s.i1) > i1 + 1) continue;
        ctx.strokeStyle = s.color || '#7C3AED'; ctx.lineWidth = 1.6; ctx.setLineDash([]);
        ctx.beginPath(); ctx.moveTo(X(s.i0), Y(s.p0)); ctx.lineTo(X(s.i1), Y(s.p1)); ctx.stroke();
      }
      ctx.font = `600 10px ${font}`; ctx.textBaseline = 'bottom';
      for (const v of E.levels || []) {
        const y = Math.round(Y(v.price)) + 0.5;
        ctx.strokeStyle = v.color || '#2563EB'; ctx.lineWidth = 1.2; ctx.setLineDash([6, 4]);
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(plotW, y); ctx.stroke(); ctx.setLineDash([]);
        const t = `${v.label || ''} ${nf2.format(v.price)}`.trim(), tw = ctx.measureText(t).width;
        ctx.fillStyle = v.color || '#2563EB'; ctx.fillText(t, plotW - tw - 6, y - 2);
      }
      ctx.textBaseline = 'middle'; ctx.textAlign = 'center';
      for (const m of E.marks || []) {
        if (m.i < i0 - 1 || m.i > i1 + 1) continue;
        const buy = m.kind !== 'sell', x = X(m.i), r = Math.max(4, Math.min(7, step * 0.45));
        const y = buy ? Y(this.c.l[m.i]) + r + 6 : Y(this.c.h[m.i]) - r - 6;
        ctx.fillStyle = buy ? '#16A34A' : '#DC2626'; ctx.beginPath();
        if (buy) { ctx.moveTo(x, y - r); ctx.lineTo(x + r, y + r); ctx.lineTo(x - r, y + r); }
        else { ctx.moveTo(x, y + r); ctx.lineTo(x + r, y - r); ctx.lineTo(x - r, y - r); }
        ctx.closePath(); ctx.fill();
        if (m.text && step > 3) ctx.fillText(m.text, x, buy ? y + r + 8 : y - r - 8);
      }
      ctx.textAlign = 'left'; ctx.font = `11px ${font}`;
    }

    draw() {
      const cv = this.cv, ctx = this.ctx, c = this.c;
      const dpr = window.devicePixelRatio || 1, W = cv.clientWidth, H = cv.clientHeight;
      if (!W || !H) return;
      cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      if (!c) { if (this.readout) this.readout.textContent = ''; return; }

      const n = this.n, ov = c.ov || {};
      const plotW = this.plotW(), axisX = plotW + 6;
      const { dateH, gap, priceH, volH, rmiH, rsH, momH, hasRS } = this.layout();
      const span = this.end - this.start, step = plotW / span;
      const bw = Math.max(1, Math.min(14, step * 0.7));
      const X = (i) => (i - this.start + 0.5) * step;
      const i0 = Math.max(0, Math.floor(this.start)), i1 = Math.min(n - 1, Math.ceil(this.end));
      if (i1 < i0) return;

      let vMax = 0;
      for (let i = i0; i <= i1; i++) vMax = Math.max(vMax, c.v[i] || 0);
      if (this.auto) {
        let lo = Infinity, hi = -Infinity;
        for (let i = i0; i <= i1; i++) { lo = Math.min(lo, c.l[i]); hi = Math.max(hi, c.h[i]); }
        const L = this.fwd(lo), Hh = this.fwd(hi), pad = (Hh - L) * 0.07 || Math.abs(Hh) * 0.05;
        this.yLo = L - pad; this.yHi = Hh + pad;
      }
      const S = c.sniper || null;                                    // the Sniper Entry/Exit layout
      const M = c.mama || null;                                      // the MaMA layout
      const yLo = this.yLo, yHi = this.yHi, padT = 4;
      const Y = (p) => padT + (yHi - this.fwd(p)) / (yHi - yLo) * (priceH - padT);
      const priceAt = (y) => this.inv(yHi - (y - padT) / (priceH - padT) * (yHi - yLo));
      const lo = this.inv(yLo), hi = this.inv(yHi);

      const ink = css('--tc-ink'), ink3 = css('--tc-ink-3'), grid = css('--tc-grid'), up = css('--tc-up'), down = css('--tc-down');
      const surface = css('--tc-surface'), font = css('--tc-body') || 'sans-serif';
      ctx.font = `11px ${font}`; ctx.textBaseline = 'middle';

      ctx.strokeStyle = grid; ctx.fillStyle = ink3; ctx.lineWidth = 1;
      const ticks = this.log ? logTicks(lo, hi, 7) : niceTicks(lo, hi, 6);
      for (const t of ticks) {
        const y = Math.round(Y(t)) + 0.5;
        if (y < 0 || y > priceH) continue;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(plotW, y); ctx.stroke();
        ctx.fillText(fmtAxis(t), axisX, y);
      }
      ctx.beginPath(); ctx.moveTo(plotW + 0.5, 0); ctx.lineTo(plotW + 0.5, H); ctx.stroke();

      const line = (arr, color, y, width, dash) => {
        if (!arr) return;
        ctx.strokeStyle = color; ctx.lineWidth = width; ctx.setLineDash(dash || []); ctx.beginPath();
        let on = false;
        for (let i = Math.max(0, i0 - 1); i <= Math.min(n - 1, i1 + 1); i++) {
          const v = arr[i];
          if (v === null || v === undefined || Number.isNaN(v)) { on = false; continue; }
          const px = X(i), py = y(v);
          on ? ctx.lineTo(px, py) : ctx.moveTo(px, py); on = true;
        }
        ctx.stroke(); ctx.setLineDash([]);
      };

      // ---- price pane ----
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, plotW, priceH); ctx.clip();
      const baseMarks = [];
      if (this.showBases && !S && !M) for (const b of c.bases || []) {
        if (b.i1 < i0 - 1 || b.i0 > i1 + 1) continue;
        const x0 = X(b.i0) - step / 2, x1 = X(b.i1) + step / 2, yT = Y(b.p), yB = Y(b.l);
        ctx.fillStyle = ink; ctx.globalAlpha = b.bo ? 0.06 : 0.09;
        ctx.fillRect(x0, yT, x1 - x0, yB - yT);
        ctx.globalAlpha = 1;
        ctx.strokeStyle = up; ctx.lineWidth = 1.2; ctx.setLineDash([4, 3]);
        const yy = Math.round(yT) + 0.5;
        ctx.beginPath(); ctx.moveTo(x0, yy); ctx.lineTo(b.bo ? x1 : plotW, yy); ctx.stroke();
        ctx.setLineDash([]);
        baseMarks.push({ b, x0, x1, yT });
      }
      // Bollinger Bands, 20 SMA, 40 EMA (the Rohit Setup overlays)
      if (ov.bbU && ov.bbL && !S && !M) {
        ctx.fillStyle = COL.bb; ctx.globalAlpha = 0.06; ctx.beginPath();
        let started = false, back = [];
        for (let i = Math.max(0, i0 - 1); i <= Math.min(n - 1, i1 + 1); i++) {
          if (ov.bbU[i] == null || ov.bbL[i] == null) continue;
          started ? ctx.lineTo(X(i), Y(ov.bbU[i])) : ctx.moveTo(X(i), Y(ov.bbU[i])); started = true; back.push(i);
        }
        for (let k = back.length - 1; k >= 0; k--) ctx.lineTo(X(back[k]), Y(ov.bbL[back[k]]));
        if (started) { ctx.closePath(); ctx.fill(); }
        ctx.globalAlpha = 1;
      }
      if (!S && !M) {
        line(ov.bbU, COL.bb, Y, 1); line(ov.bbL, COL.bb, Y, 1);
        line(ov.sma20, COL.sma, Y, 1.2, [5, 4]);
        line(ov.ema40, COL.ema, Y, 2);
      }
      if (M && M.bg) {
        // trend background: green above EMA 200 and 50, yellow above EMA 200 only, red below EMA 200
        const BG = { g: 'rgba(29,191,110,0.10)', y: 'rgba(245,197,24,0.13)', r: 'rgba(224,49,49,0.09)' };
        for (let i = Math.max(0, i0 - 1); i <= Math.min(n - 1, i1 + 1); i++) {
          const k = M.bg[i]; if (!k) continue;
          ctx.fillStyle = BG[k]; ctx.fillRect(X(i) - step / 2, 0, step + 0.5, priceH);
        }
      }
      if (M) {
        // EMA 50: the line the setup's EXIT watches (two closes below it)
        const E = (M.sig && M.sig.e50) || M.e50;
        if (M.e21) line(M.e21, '#FF9800', Y, 1.5);   // EMA 21 (orange)
        if (E) line(E, '#2962FF', Y, 2);
      }
      if (S) {
        // EMA 9 / 21 ribbon (green while 9 is above 21), split where the colour changes
        const lo0 = Math.max(1, i0 - 1), hi0 = Math.min(n - 1, i1 + 1);
        ctx.globalAlpha = 0.45;
        for (let i = lo0; i <= hi0; i++) {
          const a0 = S.ema9[i - 1], b0 = S.ema21[i - 1], a1 = S.ema9[i], b1 = S.ema21[i];
          if (a0 == null || b0 == null || a1 == null || b1 == null) continue;
          ctx.fillStyle = a1 > b1 ? SN.g : SN.r; ctx.beginPath();
          ctx.moveTo(X(i - 1), Y(a0)); ctx.lineTo(X(i), Y(a1)); ctx.lineTo(X(i), Y(b1)); ctx.lineTo(X(i - 1), Y(b0)); ctx.closePath(); ctx.fill();
        }
        ctx.globalAlpha = 0.8;
        line(S.ema9, SN.g, Y, 1); line(S.ema21, SN.r, Y, 1);
        ctx.globalAlpha = 1;
        // VWAP: green while the close is above it
        ctx.lineWidth = 2;
        for (let i = Math.max(1, i0); i <= Math.min(n - 1, i1 + 1); i++) {
          ctx.strokeStyle = c.c[i] > S.vwap[i] ? SN.g : SN.r;
          ctx.beginPath(); ctx.moveTo(X(i - 1), Y(S.vwap[i - 1])); ctx.lineTo(X(i), Y(S.vwap[i])); ctx.stroke();
        }
      }

      const tick = Math.max(1.5, Math.min(6, step * 0.4));
      for (let i = i0; i <= i1; i++) {
        const o = c.o[i], cl = c.c[i], pt = S && S.paint[i], col = pt === 'sig' ? '#000' : pt === 'retest' ? SN.orange : cl >= o ? up : down;
        ctx.strokeStyle = col; ctx.fillStyle = col;
        const x = Math.round(X(i)) + 0.5;
        if (this.type === 'bars') {
          ctx.lineWidth = step > 6 ? 1.5 : 1; ctx.beginPath();
          ctx.moveTo(x, Y(c.h[i])); ctx.lineTo(x, Y(c.l[i]));
          const yo = Math.round(Y(o)) + 0.5, yc = Math.round(Y(cl)) + 0.5;
          ctx.moveTo(x - tick, yo); ctx.lineTo(x, yo); ctx.moveTo(x, yc); ctx.lineTo(x + tick, yc);
          ctx.stroke();
        } else {
          ctx.lineWidth = 1;
          ctx.beginPath(); ctx.moveTo(x, Y(c.h[i])); ctx.lineTo(x, Y(c.l[i])); ctx.stroke();
          const top = Y(Math.max(o, cl)), h = Math.max(1, Math.abs(Y(o) - Y(cl)));
          ctx.fillRect(X(i) - bw / 2, top, bw, h);
        }
      }
      if (S) this.drawSniper(S, { X, Y, step, i0, i1, n, plotW, priceH, font });
      if (M) this.drawMama(M, { X, Y, step, i0, i1, n, plotW, priceH, font });
      if (c.mshift && !M) this.drawMomShift(c.mshift, { X, Y, step, i0, i1, n, plotW, priceH, font });

      if (c.extra) this.drawExtra(c.extra, { X, Y, step, i0, i1, n, plotW, priceH, font, line });

      for (const { b, x0, x1, yT } of baseMarks) {
        ctx.fillStyle = b.bo ? ink3 : up;
        const text = b.bo ? b.t : `${b.t} · pivot ₹${nf2.format(b.p)}`;
        const tx = Math.max(4, Math.min(x0 + 3, plotW - ctx.measureText(text).width - 6));
        if (x1 - x0 > 28 || !b.bo) ctx.fillText(text, tx, Math.max(8, yT - 8));
        if (b.bo) {
          const x = X(b.i1), y = Y(c.h[b.i1]) - 9, r = 5;
          ctx.beginPath(); ctx.moveTo(x, y - r); ctx.lineTo(x + r, y + r * 0.8); ctx.lineTo(x - r, y + r * 0.8); ctx.closePath();
          ctx.fillStyle = up; ctx.strokeStyle = up; ctx.lineWidth = 1.3;
          b.sq ? ctx.stroke() : ctx.fill();
        }
      }
      ctx.restore();

      // ---- volume pane ----
      const vTop = priceH + gap;
      ctx.strokeStyle = grid; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(0, vTop - gap / 2 + 0.5); ctx.lineTo(plotW, vTop - gap / 2 + 0.5); ctx.stroke();
      ctx.save(); ctx.beginPath(); ctx.rect(0, vTop, plotW, volH); ctx.clip();
      for (let i = i0; i <= i1; i++) {
        const h = ((c.v[i] || 0) / (vMax || 1)) * volH;
        ctx.globalAlpha = 0.55;
        ctx.fillStyle = c.c[i] >= c.o[i] ? up : down;
        ctx.fillRect(X(i) - bw / 2, vTop + volH - h, bw, h);
      }
      ctx.globalAlpha = 1;
      const VX = c.vx || { ma: null, hv: [], rv: [] };
      const VY = (v) => vTop + volH - (v / (vMax || 1)) * volH;
      line(VX.ma, COL.vma, VY, 1.3);
      ctx.font = `600 9px ${font}`; ctx.textBaseline = 'bottom';
      let nextFreeX = -1e9;
      for (let i = i0; i <= i1; i++) {
        const f = VX.hv[i];
        if (!f || (f === 1 && step < 3)) continue;
        const tag = f === 2 ? 'HVY' : 'HVQ', tw = ctx.measureText(tag).width, x = X(i) - tw / 2;
        if (x < nextFreeX) continue;
        ctx.fillStyle = f === 2 ? COL.hvy : ink3;
        ctx.fillText(tag, x, Math.max(vTop + 10, VY(c.v[i]) - 2));
        nextFreeX = x + tw + 3;
      }
      // earnings: an "E" badge at the foot of the volume pane (hollow = upcoming)
      const earn = this.earnings(), ER = 7;
      this.earnHit = []; this.earnStep = step;
      ctx.font = `700 9px ${font}`; ctx.textBaseline = 'middle'; ctx.textAlign = 'center';
      for (const e of earn) {
        const x = X(e.i), y = vTop + volH - ER - 2;
        if (x < -ER || x > plotW + ER) continue;
        ctx.beginPath(); ctx.arc(x, y, ER, 0, Math.PI * 2);
        ctx.fillStyle = e.future ? surface : COL.earn; ctx.fill();
        ctx.strokeStyle = COL.earn; ctx.lineWidth = 1.2; ctx.stroke();
        ctx.fillStyle = e.future ? COL.earn : '#fff'; ctx.fillText('E', x, y + 0.5);
        this.earnHit.push({ x, y, e });
      }
      ctx.textAlign = 'left';
      ctx.font = `11px ${font}`; ctx.textBaseline = 'middle';
      ctx.restore();
      ctx.fillStyle = ink3;
      ctx.fillText('Volume', axisX, vTop + 8);
      const rv = VX.rv[n - 1];
      if (rv != null) { ctx.fillStyle = rv >= 1.5 ? up : ink3; ctx.fillText(`${rv.toFixed(2)}×`, axisX, vTop + 22); }
      if (!vMax) { ctx.fillStyle = ink3; ctx.fillText('No volume data', 8, vTop + volH / 2); }

      // ---- RMI pane (none in the card view) ----
      const dTop = vTop + volH;                          // date row: under the volume bars
      const mTop = dTop + dateH + gap;
      if (rmiH) {
      ctx.strokeStyle = grid; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(0, mTop - gap / 2 + 0.5); ctx.lineTo(plotW, mTop - gap / 2 + 0.5); ctx.stroke();
      let mlo = Infinity, mhi = -Infinity;
      for (let i = i0; i <= i1; i++) for (const v of [ov.rmi && ov.rmi[i], ov.rmiS && ov.rmiS[i]]) if (v != null) { mlo = Math.min(mlo, v); mhi = Math.max(mhi, v); }
      if (mlo < Infinity) {
        mlo = Math.min(mlo, 0); mhi = Math.max(mhi, 0);
        const pad = (mhi - mlo) * 0.08 || 1; mlo -= pad; mhi += pad;
        const MY = (v) => mTop + (mhi - v) / ((mhi - mlo) || 1) * rmiH;
        ctx.save(); ctx.beginPath(); ctx.rect(0, mTop - 2, plotW, rmiH + 4); ctx.clip();
        const yz = Math.round(MY(0)) + 0.5;
        ctx.strokeStyle = COL.zero; ctx.lineWidth = 1; ctx.setLineDash([2, 3]);
        ctx.beginPath(); ctx.moveTo(0, yz); ctx.lineTo(plotW, yz); ctx.stroke(); ctx.setLineDash([]);
        line(ov.rmiS, COL.rmiS, MY, 1.6);
        line(ov.rmi, COL.rmi, MY, 1.8);
        if (ov.act && step >= 2.5) {             // New Buy / New Sell: small triangles on the RMI line
          for (let i = i0; i <= i1; i++) {
            const a = ov.act[i];
            if (a !== 'New Buy' && a !== 'New Sell') continue;
            const x = X(i), y = MY(ov.rmi[i]), buy = a === 'New Buy', r = 4;
            ctx.fillStyle = buy ? up : down; ctx.beginPath();
            if (buy) { ctx.moveTo(x, y + 4); ctx.lineTo(x + r, y + 4 + r * 1.6); ctx.lineTo(x - r, y + 4 + r * 1.6); }
            else { ctx.moveTo(x, y - 4); ctx.lineTo(x + r, y - 4 - r * 1.6); ctx.lineTo(x - r, y - 4 - r * 1.6); }
            ctx.closePath(); ctx.fill();
          }
        }
        ctx.restore();
        ctx.fillStyle = ink3; ctx.fillText('RMI', axisX, mTop + 8);
        const lr = ov.rmi[n - 1], ls = ov.rmiS[n - 1];
        if (lr != null) { ctx.fillStyle = COL.rmi; ctx.fillText(lr.toFixed(2), axisX, mTop + 22); }
        if (ls != null) { ctx.fillStyle = COL.rmiS; ctx.fillText(ls.toFixed(2), axisX, mTop + 36); }
      }
      }

      // ---- RS pane ----
      if (hasRS) {
        const R = c.rs, rsA = R.rsv, ma = R.rsma, rTop = rmiH ? mTop + rmiH + gap : mTop;
        let rlo = Infinity, rhi = -Infinity;
        for (let i = i0; i <= i1; i++) for (const v of [rsA[i], ma[i]]) if (v != null) { rlo = Math.min(rlo, v); rhi = Math.max(rhi, v); }
        ctx.strokeStyle = grid; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(0, rTop - gap / 2 + 0.5); ctx.lineTo(plotW, rTop - gap / 2 + 0.5); ctx.stroke();
        if (rlo < Infinity) {
          const pad = (rhi - rlo) * 0.08; rlo -= pad; rhi += pad;
          const RY = (v) => rTop + (rhi - v) / ((rhi - rlo) || 1) * rsH;
          ctx.save(); ctx.beginPath(); ctx.rect(0, rTop - 2, plotW, rsH + 4); ctx.clip();
          line(ma, css('--tc-rs-ma'), RY, 1.2);
          line(rsA, css('--tc-rs'), RY, 1.8);
          for (let i = i0; i <= i1; i++) {
            if (!R.rshi[i] || rsA[i] == null) continue;
            ctx.fillStyle = R.rslead[i] ? css('--tc-rs-lead') : css('--tc-rs');
            ctx.beginPath(); ctx.arc(X(i), RY(rsA[i]), 2.6, 0, Math.PI * 2); ctx.fill();
          }
          ctx.restore();
          ctx.fillStyle = ink3; ctx.fillText('RS line', axisX, rTop + 8);
          if (R.rsScore != null) {
            const txt = `RS score ${R.rsScore >= 0 ? '+' : ''}${R.rsScore.toFixed(1)}% vs ${R.name || 'index'}`, col = R.rsScore >= 0 ? up : down;
            ctx.font = `600 11.5px ${font}`;
            const tw = ctx.measureText(txt).width + 12, tx = 8, ty = rTop + 10;
            ctx.fillStyle = surface; ctx.globalAlpha = 0.85; ctx.fillRect(tx, ty - 9, tw, 18); ctx.globalAlpha = 1;
            ctx.strokeStyle = col; ctx.lineWidth = 1; ctx.strokeRect(tx + 0.5, ty - 8.5, tw - 1, 17);
            ctx.fillStyle = col; ctx.fillText(txt, tx + 6, ty + 0.5);
            ctx.font = `11px ${font}`;
          }
        }
      }

      // ---- Momentum Shift pane ----
      const Q = c.mshift;
      if (Q && momH) {
        const qTop = (rmiH ? mTop + rmiH + gap : mTop) + (hasRS ? rsH + gap : 0);
        ctx.strokeStyle = grid; ctx.lineWidth = 1;
        ctx.beginPath(); ctx.moveTo(0, qTop - gap / 2 + 0.5); ctx.lineTo(plotW, qTop - gap / 2 + 0.5); ctx.stroke();
        let qlo = 0, qhi = 0;
        for (let i = i0; i <= i1; i++) for (const v of [Q.mom[i], Q.ma[i]]) if (v != null) { qlo = Math.min(qlo, v); qhi = Math.max(qhi, v); }
        const qp = (qhi - qlo) * 0.12 || 1; qlo -= qp; qhi += qp;
        const QY = (v) => qTop + (qhi - v) / ((qhi - qlo) || 1) * momH;
        ctx.save(); ctx.beginPath(); ctx.rect(0, qTop - 2, plotW, momH + 4); ctx.clip();
        const y0 = QY(0);
        // fill between momentum and zero in its gradient colour, stronger towards the 150-bar extreme
        for (let i = Math.max(1, i0); i <= Math.min(n - 1, i1 + 1); i++) {
          const a = Q.mom[i - 1], b = Q.mom[i], col = Q.color[i];
          if (a == null || b == null || !col) continue;
          const ext = b > 0 ? Q.hi[i] : Q.lo[i], g = ctx.createLinearGradient(0, QY(ext || b), 0, y0);
          g.addColorStop(0, `rgba(${col.join(',')},.9)`); g.addColorStop(1, `rgba(${col.join(',')},.05)`);
          ctx.fillStyle = g; ctx.beginPath();
          ctx.moveTo(X(i - 1), y0); ctx.lineTo(X(i - 1), QY(a)); ctx.lineTo(X(i), QY(b)); ctx.lineTo(X(i), y0); ctx.closePath(); ctx.fill();
        }
        ctx.strokeStyle = ink3; ctx.globalAlpha = 0.6; ctx.setLineDash([4, 4]);
        ctx.beginPath(); ctx.moveTo(0, Math.round(y0) + 0.5); ctx.lineTo(plotW, Math.round(y0) + 0.5); ctx.stroke();
        ctx.setLineDash([]); ctx.globalAlpha = 1;
        line(Q.mom, ink, QY, 1.2);
        line(Q.ma, Q.colors.ma, QY, 2);
        ctx.font = `11px ${font}`; ctx.textAlign = 'center';
        for (const m of Q.marks) {
          if (!m.strong || m.i < i0 || m.i > i1 || Q.mom[m.i] == null) continue;
          ctx.fillStyle = m.up ? Q.colors.up : Q.colors.dn;
          ctx.textBaseline = m.up ? 'top' : 'bottom';
          ctx.fillText(m.up ? '▲' : '▼', X(m.i), QY(Q.mom[m.i]) + (m.up ? 3 : -3));
        }
        ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.restore();
        ctx.fillStyle = ink3; ctx.fillText('Momentum', axisX, qTop + 8);
        const lm = Q.mom[n - 1], la = Q.ma[n - 1];
        if (lm != null) { ctx.fillStyle = lm >= 0 ? Q.colors.up : Q.colors.dn; ctx.fillText(fmtAxis(lm), axisX, qTop + 22); }
        if (la != null) { ctx.fillStyle = Q.colors.ma; ctx.fillText(fmtAxis(la), axisX, qTop + 36); }
      }

      // ---- date axis: a row right under the volume bars (as on TradingView) ----
      ctx.strokeStyle = grid; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(0, dTop + 0.5); ctx.lineTo(plotW, dTop + 0.5); ctx.stroke();
      ctx.fillStyle = ink3; ctx.textBaseline = 'alphabetic';
      let lastKey = '', nextFree = 0;
      const yearsOnly = c.interval === '1wk' ? span > 90 : span > 420;
      for (let i = i0; i <= i1; i++) {
        const key = yearsOnly ? c.d[i].slice(0, 4) : c.d[i].slice(0, 7);
        if (key !== lastKey && i > i0) {
          const dt = new Date(c.d[i] + 'T00:00:00');
          const label = dt.getMonth() === 0 || yearsOnly ? String(dt.getFullYear()) : dt.toLocaleDateString('en-IN', { month: 'short' });
          const w = ctx.measureText(label).width, x = X(i) - w / 2;
          if (x >= nextFree && x > 0 && x + w < plotW) { ctx.fillText(label, x, dTop + dateH - 3); nextFree = x + w + 12; }
        }
        lastKey = key;
      }

      // ---- last price tag ----
      ctx.textBaseline = 'middle';
      const tag = (y, text, bg, fg) => {
        const th = 18, tw = this.axisW() - 2;
        ctx.fillStyle = bg; ctx.fillRect(plotW + 1, y - th / 2, tw, th);
        ctx.fillStyle = fg; ctx.fillText(text, axisX, y);
      };
      const lastC = c.c[n - 1], lastY = Y(lastC);
      if (lastY >= 0 && lastY <= priceH) {
        const col = lastC >= c.o[n - 1] ? up : down;
        ctx.strokeStyle = col; ctx.globalAlpha = 0.5; ctx.setLineDash([2, 3]);
        ctx.beginPath(); ctx.moveTo(0, Math.round(lastY) + 0.5); ctx.lineTo(plotW, Math.round(lastY) + 0.5); ctx.stroke();
        ctx.setLineDash([]); ctx.globalAlpha = 1;
        tag(lastY, fmtAxis(lastC), col, '#fff');
      }

      // ---- drawings ----
      this.geo = { X, Y, priceAt, plotW, priceH, step, start: this.start, axisW: this.axisW(), mini: false };
      if (this.drawLayer) this.drawLayer.render(ctx, this.geo);
      ctx.font = `11px ${font}`; ctx.textBaseline = 'middle';

      const bar = this.hover >= i0 && this.hover <= i1 ? this.hover : n - 1;   // the page's SEPA rows follow this bar
      if (this.onBar && bar !== this._bar) { this._bar = bar; this.onBar(bar); }

      // ---- crosshair ----
      const hv = this.hover >= i0 && this.hover <= i1 ? this.hover : -1;
      if (hv >= 0) {
        ctx.strokeStyle = ink3; ctx.globalAlpha = 0.7; ctx.setLineDash([3, 3]);
        const x = Math.round(X(hv)) + 0.5;
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
        if (this.hoverY >= 0 && this.hoverY <= priceH) {
          const yy = Math.round(this.hoverY) + 0.5;
          ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(plotW, yy); ctx.stroke();
          ctx.setLineDash([]); ctx.globalAlpha = 1;
          tag(this.hoverY, fmtAxis(priceAt(this.hoverY)), ink, surface);
        }
        ctx.setLineDash([]); ctx.globalAlpha = 1;
        // the hovered bar's date on the date row
        const dl = new Date(c.d[hv] + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: '2-digit' });
        const dw = ctx.measureText(dl).width + 12, dx = Math.max(0, Math.min(plotW - dw, x - dw / 2));
        ctx.fillStyle = ink; ctx.fillRect(dx, dTop + 1, dw, dateH - 1);
        ctx.fillStyle = surface; ctx.textBaseline = 'middle'; ctx.fillText(dl, dx + 6, dTop + dateH / 2 + 0.5);
        // the hovered bar's % change from the bar before, just above its high (below its low if there is no room)
        if (hv > 0 && c.c[hv - 1]) {
          const pc = (c.c[hv] / c.c[hv - 1] - 1) * 100, txt = `${pc >= 0 ? '+' : ''}${pc.toFixed(2)}%`;
          ctx.font = `600 11px ${font}`;
          const tw = ctx.measureText(txt).width + 10, th = 16, yh = Y(c.h[hv]), yl = Y(c.l[hv]);
          let ty = yh - th - 6;
          if (ty < 2) ty = yl + 6;
          if (ty + th <= priceH) {
            const tx = Math.max(1, Math.min(plotW - tw - 1, x - tw / 2));
            ctx.fillStyle = surface; ctx.globalAlpha = 0.9;
            ctx.beginPath(); if (ctx.roundRect) ctx.roundRect(tx, ty, tw, th, 3); else ctx.rect(tx, ty, tw, th); ctx.fill();
            ctx.globalAlpha = 1; ctx.fillStyle = pc >= 0 ? up : down; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
            ctx.fillText(txt, tx + tw / 2, ty + th / 2 + 0.5);
            ctx.textAlign = 'left';
          }
          ctx.font = `11px ${font}`;
        }
      }
      if (!this.auto || this.log) {
        const badge = [this.auto ? '' : 'Fixed scale', this.log ? 'Log scale' : ''].filter(Boolean).join(', ');
        ctx.fillStyle = ink3; ctx.textBaseline = 'top';
        ctx.fillText(badge, plotW - ctx.measureText(badge).width - 6, 4);
      }
      if (this.readout) {
        const i = hv >= 0 ? hv : n - 1;
        const chg = i > 0 ? (c.c[i] / c.c[i - 1] - 1) * 100 : 0;
        const date = new Date(c.d[i] + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
        const v2 = (a) => (a && a[i] != null ? nf2.format(a[i]) : '–');
        const mv = (a) => (a && i > 0 && a[i - 1] != null ? nf2.format(a[i - 1]) : '–');   // plotted one bar right
        const mm = M ? (M.e21 ? `<span style="color:#FF9800">EMA 21 <b>${v2(M.e21)}</b></span> ` : '') + `<span style="color:#2962FF">EMA 50 <b>${v2((M.sig && M.sig.e50) || M.e50)}</b></span>` : '';
        const sn = S ? `<span style="color:${SN.g}">EMA 9 <b>${v2(S.ema9)}</b></span><span style="color:${SN.r}">EMA 21 <b>${v2(S.ema21)}</b></span>` +
          `<span style="color:${S.vwap[i] < c.c[i] ? SN.g : SN.r}">VWAP <b>${v2(S.vwap)}</b></span>` : '';
        this.readout.innerHTML =
          `<span><b>${date}</b></span><span>O <b>${nf2.format(c.o[i])}</b></span><span>H <b>${nf2.format(c.h[i])}</b></span>` +
          `<span>L <b>${nf2.format(c.l[i])}</b></span><span>C <b>${nf2.format(c.c[i])}</b></span>` +
          `<span class="${chg >= 0 ? 'ms-up' : 'ms-down'}">${signed(chg)}%</span><span>Vol <b>${nf0.format(c.v[i] || 0)}</b></span>` +
          (c.extra && c.extra.lines ? c.extra.lines.filter((L) => L.label).map((L) => `<span style="color:${L.color}">${L.label} <b>${v2(L.data)}</b></span>`).join('') : (S ? sn : M ? mm : `<span class="tc-k-ema">40 EMA <b>${v2(ov.ema40)}</b></span><span class="tc-k-sma">20 SMA <b>${v2(ov.sma20)}</b></span>`)) +
          this.earnText(hv);   // RMI reads on its own pane, not in this line
      }
    }
  }

  window.TanmoyChart = Chart;
})();
