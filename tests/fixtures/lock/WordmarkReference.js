// SPDX-License-Identifier: GPL-3.0-or-later
.pragma library
.import "LockWordmarkData.js" as Data

// The reference renderer takes only the geometry from the current wordmark.
// Recompute its palette, motion and drawing commands independently.
const PIXELS = Data.PIXELS.map(p => p.slice(0, 4));
const W = Data.W, H = Data.H;
const CORNERS = PIXELS.filter(p => p[3] >= 2);

const HOT = ["#b01e78", "#ec2a55", "#ff6a2a", "#ffb62e"];
const BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]];
function hotIndex(x, y, du = 0) {
  const u = Math.max(0, Math.min(1, x / W * 0.8 + (1 - y / H) * 0.2 + du)) * (HOT.length - 1);
  const base = Math.min(Math.floor(u), HOT.length - 2);
  return base + (u - base > (BAYER[y % 4][x % 4] + 0.5) / 16 ? 1 : 0);
}
PIXELS.forEach(p => { p[4] = hotIndex(p[0], p[1]); });
// Intro rows, mirrored: the ribbons come from the right, so each row is ordered right to left.
const ROWS = Array.from({ length: H }, () => []);
PIXELS.forEach(p => ROWS[p[1]].push(p));
ROWS.forEach(r => r.sort((a, b) => b[0] - a[0]));

const frameAt = (t, fps) => Math.floor(t * fps);
const hash = (a, b) => { let x = (a * 374761393 + b * 668265263) | 0; x = (x ^ (x >>> 13)) * 1274126177 | 0; return ((x ^ (x >>> 16)) >>> 0) / 4294967296; };
const swell = (t, period, peakAt) => 0.5 - 0.5 * Math.cos(2 * Math.PI * (frameAt(t, 8) / 8 - peakAt + period / 2) / period);
function breath(p, t) { return { dx: 0, dy: (t % 1.6) < 0.8 ? 0 : -1, du: 0.12 * swell(t % 1.6, 1.6, 1.2) }; }
const WIND = [[0,0,0],[0,0,0],[0,0,0],[0,0,0],[0,0,0],[0,0,0],[1,0,0],[2,1,0],[2,1,0],[2,1,0],[2,1,0],[1,0,0],[1,0,0],[0,0,0]];
function wind(p, t) { const f = WIND[frameAt(t, 6) % WIND.length]; const dx = f[Math.min(2, Math.floor(p[1] / 16))]; return { dx, dy: 0, du: 0.06 * dx }; }
function letters(p, t) { const g = p[2]; const tl = (t + g * 0.27) % 1.6; return { dy: tl < 0.8 ? 0 : -1, du: 0.12 * swell(tl, 1.6, 1.2) }; }
const SPARK = [0, 1, 2, 2, 1, 0];
function sparks(t) {
  const out = [], slot = 0.45;
  for (let k = Math.floor(t / slot) - 2; k <= Math.floor(t / slot); k++)
    for (let lane = 0; lane < 2; lane++) {
      if (hash(k, lane + 7) > 0.5) continue;
      const c = CORNERS[Math.floor(hash(k, lane + 101) * CORNERS.length)];
      const f = frameAt(t - (k * slot + hash(k, lane + 31) * 0.3), 8);
      if (f >= 0 && f < SPARK.length) out.push([c[0], c[1], SPARK[f]]);
    }
  return out;
}
function drawSparks(t) {
  ctx.fillStyle = "#ffffff";
  const dotAt = (x, y) => ctx.fillRect(logo.x + x * logo.s, logo.y + y * logo.s, logo.s, logo.s);
  for (const [x, y, r] of sparks(t)) {
    ctx.globalAlpha = 1; dotAt(x, y);
    for (let d = 1; d <= r; d++) {
      ctx.globalAlpha = d === 1 ? 0.9 : 0.55;
      dotAt(x + d, y); dotAt(x - d, y); dotAt(x, y + d); dotAt(x, y - d);
    }
  }
  ctx.globalAlpha = 1;
}
function boil({ density }) {
  const f = (p, t) => {
    const fr = frameAt(t, 15);
    if (hash(p[0] * 97 + p[1], fr) >= density) return {};
    const up = hash(p[1] * 131 + p[0], fr + 7) < 0.5, base = p[4];
    return { cyc: up ? (base < HOT.length - 1 ? base + 1 : base - 1) : (base > 0 ? base - 1 : base + 1) };
  };
  f.overlay = drawSparks;
  return f;
}
const IDLE = { lake: boil({ density: 0.3 }), letters, breath, wind, still: () => ({}) };

var ctx = null, logo = null, dw = 0, dpr = 1, sw = 0, sh = 0;
var clock = 0, tPhase = 0, particles = null;
var S = {intro: .5, stagger: .15, drainDur: 1};
function clamp01(value) { return Math.max(0, Math.min(1, value)); }
function idleAt(mode, pixel, time) { return IDLE[mode](pixel, time); }
function sparkAt(time) { return sparks(time); }
function colorAt(x, y) { return hotIndex(x, y); }
function introAt(time, setup) {
    const output = [];
    ctx = {fillStyle: "", fillRect: function(x, y, w, h) { output.push([x, y, w, h, this.fillStyle]); }};
    logo = {x: setup.x, y: setup.y, s: 1}; dw = setup.dw;
    drawIntro(time); return output;
}
function beginDrain(setup, width, height, start) {
    logo = {x: setup.x, y: setup.y, s: 1}; dpr = setup.dpr;
    sw = width; sh = height; clock = start; tPhase = start;
    spawnParticles();
}
function drainFrame(dt, elapsed, now) { clock = now; stepParticles(dt, edge()); }
function particleState() { return particles; }
function paintIdle(context, mode, time, setup, ox, oy) {
    ctx = context; logo = {x: setup.x - ox, y: setup.y - oy, s: 1};
    S.idle = mode; drawIdle(time);
}

function waveAt(v, amp) {
  const t = clock;
  return amp * (0.55 * Math.sin(v * 0.0061 + t * 2.3) + 0.30 * Math.sin(v * 0.0137 - t * 3.1 + 1.3) + 0.15 * Math.sin(v * 0.029 + t * 4.7 + 2.1));
}
function edge() {
  const k = clamp01((clock - tPhase) / S.drainDur), e = 0.35 * k + 0.65 * k * k;
  return { b: -70 + (sh + 140) * e, amp: 24 };
}

function spawnParticles() {
  particles = PIXELS.map(p => {
    const order = (H - 1 - p[1]) / H;
    return {
      x: (logo.x + (p[0] + 0.5) * logo.s) / dpr, y: (logo.y + (p[1] + 0.5) * logo.s) / dpr, vx: 0, vy: 0,
      rel: 0.3 * order + 0.08 * hash(p[0] * 7 + 1, p[1] * 13 + 5), margin: 3 + hash(p[0] + 11, p[1] + 17) * 30,
      jx: (hash(p[0] + 3, p[1] + 29) - 0.5) * 50, jy: (hash(p[1] + 5, p[0] + 41) - 0.5) * 50, c: p[4], alive: true };
  });
}
function stepParticles(dt, e) {
  const outside = q => q.y < e.b + waveAt(q.x, e.amp) + q.margin;
  for (const q of particles) {
    if (!q.alive) continue;
    if (clock - tPhase < q.rel && outside(q)) q.rel = clock - tPhase;   // the edge got here first
    const tau = clock - tPhase - q.rel;
    if (tau < 0) continue;
    const drift = 40 + 700 * tau * tau, swirl = 90;
    const fx = q.jx + swirl * (Math.sin(q.y * 0.012 + clock * 1.9) + 0.5 * Math.sin((q.x + q.y) * 0.008 - clock * 2.6));
    const fy = drift + q.jy + swirl * (Math.cos(q.x * 0.011 - clock * 1.6) + 0.5 * Math.cos((q.x - q.y) * 0.009 + clock * 2.2));
    const k = Math.min(1, dt * 5);
    q.vx += (fx - q.vx) * k; q.vy += (fy - q.vy) * k;
    q.x += q.vx * dt; q.y += q.vy * dt;
    const b = e.b + waveAt(q.x, e.amp);
    if (q.y < b + q.margin) q.y = b + q.margin;
    if (q.x < -30 || q.x > sw + 30 || q.y < -30 || q.y > sh + 30) q.alive = false;
  }
}

function drawIntro(t) {
  const fly = S.intro - S.stagger, dt = S.stagger / (H - 1), s = logo.s;
  const head0 = Math.ceil((dw - logo.x) / s) + 1;          // the right screen edge, in wordmark pixels
  for (let j = 0; j < H; j++) {
    const row = ROWS[j], t0 = j * dt;
    if (!row.length || t < t0) continue;
    const n = row.length, v = (head0 + n - 1 - row[n - 1][0]) / fly;
    row.forEach((p, i) => {
      const moving = head0 + i - v * (t - t0);
      const x = moving <= p[0] ? p[0] : Math.ceil(moving);
      const X = logo.x + x * s;
      if (X >= dw) return;
      ctx.fillStyle = HOT[p[4]]; ctx.fillRect(X, logo.y + j * s, s, s);
    });
  }
}

function drawIdle(t) {
  const anim = IDLE[S.idle], s = logo.s;
  for (const p of PIXELS) {
    const m = anim(p, t);
    const idx = m.du ? hotIndex(p[0], p[1], m.du) : p[4];
    ctx.fillStyle = HOT[m.cyc ?? idx];
    ctx.fillRect(logo.x + (p[0] + (m.dx || 0)) * s, logo.y + (p[1] + (m.dy || 0)) * s, s, s);
  }
  if (anim.overlay) anim.overlay(t);
}
