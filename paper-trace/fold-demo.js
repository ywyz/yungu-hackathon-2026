// Camera substitute for folding exercises. Only the painted pixels leave this module.
(() => {
  'use strict';
  const W = 592, H = 414, duration = 12;
  const rad = Math.PI / 180;
  const tl = [0, 0], tr = [W, 0], br = [W, H], bl = [0, H];
  const sheet = [tl, tr, br, bl];
  const ease = (t, a, b) => {
    const u = Math.max(0, Math.min(1, (t - a) / (b - a)));
    return u * u * (3 - 2 * u);
  };
  function shade(c, x, y, dx, dy, ...colors) {
    const paint = c.createLinearGradient(x, y, dx, dy);
    colors.forEach((color, i) => paint.addColorStop(i / (colors.length - 1), color));
    return paint;
  }
  function fill(c, polygon, paint) {
    c.beginPath();
    for (const [x, y] of polygon) c.lineTo(x, y);
    c.closePath();
    c.fillStyle = paint;
    c.fill();
  }
  const paths = new Map();
  function paintPath(c, d, color) {
    if (!paths.has(d)) paths.set(d, new Path2D(d));
    c.fillStyle = color;
    c.fill(paths.get(d));
  }
  let mat;
  function desk() {
    if (mat) return mat;
    mat = typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(1280, 720)
      : document.createElement('canvas');
    mat.width = 1280;
    mat.height = 720;
    const c = mat.getContext('2d');
    c.fillStyle = shade(c, 175, 20, 1120, 690, '#405465', '#334657', '#263949');
    c.fillRect(0, 0, 1280, 720);
    const noise = c.getImageData(0, 0, 1280, 720);
    let seed = 157;
    for (let i = 0; i < noise.data.length; i += 4) {
      seed = (1664525 * seed + 1013904223) >>> 0;
      const delta = (seed >>> 29) - 4;
      for (let j = 0; j < 3; j++) noise.data[i + j] += delta;
    }
    c.putImageData(noise, 0, 0);
    c.shadowColor = '#06162860';
    c.shadowBlur = 12;
    c.shadowOffsetY = 6;
    fill(c, [[1030, 740], [1195, 581], [1320, 615], [1320, 740]], '#7699be');
    fill(c, [[1138, 740], [1285, 522], [1320, 740]], '#52b1a4');
    for (const [x, y, turn, bright, dark] of [
      [165, 215, 48, '#50bea9', '#238479'], [223, 157, 36, '#a29ad7', '#766eb1']
    ]) {
      c.save();
      c.translate(x, y);
      c.rotate(turn * rad);
      c.fillStyle = shade(c, -130, -11, -130, 11, bright, bright, dark);
      c.fillRect(-350, -11, 311, 22);
      c.shadowColor = 'transparent';
      paintPath(c, 'M-39 -11L0 0L-39 11Q-46 6 -39 4Q-46 0 -39 -4Q-46 -8 -39 -11', '#c5956e');
      paintPath(c, 'M-39 -11L0 0L-39 -4Q-46 -8 -39 -11', '#deb489');
      paintPath(c, 'M-12 -3L1 0L-12 3Z', dark);
      c.restore();
    }
    return mat;
  }
  // Each hand has its fingertip at the local origin. The wrist follows the tip.
  function hand(c, [x, y], direction, retreat, mirror = false) {
    if (retreat >= 1) return;
    c.save();
    c.translate(x, y);
    c.rotate(direction * rad);
    c.translate(-1480 * retreat, 0);
    c.scale(.85, mirror ? -.85 : .85);
    const palm = 'M-285 -54L-204 -57Q-157 -83 -89 -63L-37 -45Q6 -31 0 -4Q-4 16 -36 13L-105 4Q-40 25 -48 48Q-56 65 -80 59L-95 57Q-97 74 -117 75L-159 71Q-200 79 -233 47L-285 48Z';
    c.save();
    c.translate(3, mirror ? -9 : 9);
    paintPath(c, palm, '#11111c36');
    c.restore();
    paintPath(c, palm, shade(c, -105, -69, -127, 78, '#f4ac7c', '#e79667', '#cb6749'));
    paintPath(c, 'M-157 -53Q-125 -79 -84 -59L-25 -40Q7 -27 0 -4Q-6 20 -44 12L-106 4Q-157 -12 -157 -53',
      shade(c, -53, -55, -63, 14, '#ef9c69', '#ffb781', '#ec9464'));
    paintPath(c, 'M-44 -26Q-40 -40 -21 -32Q-1 -24 -7 -9Q-11 0 -30 -4Q-50 -7 -44 -26', '#f6bd99');
    paintPath(c, 'M-24 -33Q-1 -24 -7 -9Q-11 -1 -17 -4Q-6 -16 -24 -33', '#fcd0aa');
    paintPath(c, 'M-130 12Q-85 15 -63 33Q-87 18 -130 12M-134 44L-94 55Q-102 59 -134 44', '#c76f51');
    paintPath(c, 'M-1400 -97L-238 -71L-241 69L-1400 110Z', shade(c, 0, -75, 0, 75, '#6db1bf', '#498ca0'));
    paintPath(c, 'M-291 -77L-230 -76L-233 72L-294 69Z', '#95c9ce');
    paintPath(c, 'M-275 -77L-265 -76L-268 71L-278 70Z', '#65a6b6');
    c.restore();
  }
  function pattern(kind, third) {
    const ratio = third ? 1 / 3 : .5;
    if (kind === 'tb') {
      const y = H * ratio, l = [0, y], r = [W, y];
      return {base: [l, r, br, bl], flap: [tl, tr, r, l], axis: l, normal: [0, 1],
        contact: [W * .25, 23], anchor: [W - 22, H * .77], approach: 58};
    }
    if (kind === 'diag') {
      const a = [H, 0];
      return {base: [bl, a, tr, br], flap: [tl, a, bl], axis: bl,
        normal: [Math.SQRT1_2, Math.SQRT1_2],
        contact: [26, 24], anchor: [W - 22, H * .62], approach: 37};
    }
    const x = W * ratio, u = [x, 0], d = [x, H];
    return {base: [u, tr, br, d], flap: [tl, u, d, bl], axis: u, normal: [1, 0],
      contact: [22, H * .63], anchor: [W - 22, H * .42], approach: -22};
  }
  function draw(c, width, height, t, kind = 'lr', color = 'pink', scenario = 'correct') {
    const cover = scenario === 'cover';
    const plan = pattern(kind, scenario === 'third');
    const {base, flap, axis, normal, contact, anchor, approach} = plan;
    const turn = ease(t, .2, 3.5);
    const progress = cover ? 0 : ease(t, 4, 8);
    const angle = Math.PI * progress;
    const lift = Math.sin(angle);
    // Rotate the flap around the crease. Orthographic projection preserves
    // distances along it and scales the perpendicular component by cos(angle).
    const project = ([x, y], shadow = false) => {
      const distance = (axis[0] - x) * normal[0] + (axis[1] - y) * normal[1];
      const swing = distance * (1 - Math.cos(angle));
      const z = shadow ? lift * distance : 0;
      return [x + normal[0] * swing + z * .24, y + normal[1] * swing + z * .32];
    };
    const cream = color === 'cream';
    c.save();
    c.scale(width / 1280, height / 720);
    c.beginPath();
    c.rect(0, 0, 1280, 720);
    c.clip();
    c.drawImage(desk(), 0, 0);
    c.save();
    c.translate(640 - 21 * turn, 360 + 9 * turn);
    c.rotate((-5 + 15 * turn) * rad);
    c.translate(-W / 2, -H / 2);
    const face = cream
      ? shade(c, 45, 0, W, H, '#f9ebc3', '#f4e4b6', '#ead9a7')
      : shade(c, 45, 0, W, H, '#f6a4c5', '#ee91b5', '#e184ac');
    const fixed = progress === 0 ? sheet : base;
    for (const [dx, dy, opacity] of [[7, 12, .09], [5, 8, .13], [3, 5, .18]]) {
      c.save();
      c.translate(dx, dy);
      fill(c, fixed, 'rgba(10,26,40,' + opacity + ')');
      c.restore();
    }
    c.save();
    c.translate(0, 2);
    fill(c, fixed, cream ? '#b69d6e' : '#aa5578');
    c.restore();
    fill(c, fixed, face);
    if (progress > 0) {
      const moving = flap.map(p => project(p));
      fill(c, flap.map(p => project(p, true)), 'rgba(32,20,31,' + (.16 * lift) + ')');
      const verso = cream
        ? shade(c, 0, 0, W, H, '#f2dfad', '#faedc1', '#ecdaaa')
        : shade(c, 0, 0, W, H, '#e480a6', '#f59cbc', '#ea8bad');
      fill(c, moving, progress < .5 ? face : verso);
      if (lift > .001) {
        const [px, py] = project(tl);
        const depth = (px - axis[0]) * normal[0] + (py - axis[1]) * normal[1];
        const shadow = amount => 'rgba(46,24,42,' + (amount * lift) + ')';
        fill(c, moving, shade(c, ...axis, axis[0] + normal[0] * depth,
          axis[1] + normal[1] * depth, shadow(.25), shadow(.19), shadow(.12)));
      }
      // Thin material edge at the free end becomes a visible seam after folding.
      c.save();
      c.beginPath();
      for (const [x, y] of moving) c.lineTo(x, y);
      c.closePath();
      c.clip();
      c.lineWidth = 2;
      c.strokeStyle = 'rgba(255,255,255,' + (.26 * progress) + ')';
      c.stroke();
      c.restore();
    }
    hand(c, anchor, 164, ease(t, 3.8, 5.2), true);
    hand(c, project(contact), approach + 11 * lift,
      cover ? ease(t, 3.8, 5.2) : ease(t, 8, 8.95));
    c.restore();
    if (cover && t >= 4.3 && t <= 8.6) {
      const y = -850 + 810 * (ease(t, 4.3, 5.55) + ease(t, 7.25, 8.6));
      c.fillStyle = '#101b2959';
      c.fillRect(168, y + 11, 950, 800);
      c.fillStyle = shade(c, 160, y, 1030, y + 780, '#6e95a7', '#588191', '#537480');
      c.fillRect(160, y, 950, 800);
    }
    c.restore();
  }
  window.FoldDemo = {duration, draw};
})();
