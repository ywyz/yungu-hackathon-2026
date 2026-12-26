// Synthetic camera source. Geometry is returned for offline evaluation only.
// The tracker gets pixels, exactly as it would from an ordinary camera.
(() => {
  'use strict';
  const duration = 16;
  const rad = Math.PI / 180;
  const clamp = x => Math.max(0, Math.min(1, x));
  const ramp = (t, a, b) => clamp((t - a) / (b - a));
  function smooth(t, a, b) {
    const q = ramp(t, a, b);
    return q * q * (3 - 2 * q);
  }
  const mix = (a, b, u) => a.map((v, i) => v + u * (b[i] - v));
  const translate = (points, x, y) => points.map(([a, b]) => [a + x, b + y]);
  function gradient(c, x1, y1, x2, y2, ...colors) {
    const g = c.createLinearGradient(x1, y1, x2, y2);
    colors.forEach((col, i) => g.addColorStop(i / (colors.length - 1), col));
    return g;
  }
  function poly(c, points, fill) {
    c.fillStyle = fill;
    c.beginPath();
    for (const [x, y] of points) c.lineTo(x, y);
    c.closePath();
    c.fill();
  }
  function oval(c, x, y, rx, ry, fill) {
    c.fillStyle = fill;
    c.beginPath();
    c.ellipse(x, y, rx, ry, 0, 0, 2 * Math.PI);
    c.fill();
  }
  const shapes = new Map();
  function shape(c, d, fill) {
    if (!shapes.has(d)) shapes.set(d, new Path2D(d));
    c.fillStyle = fill;
    c.fill(shapes.get(d));
  }
  function pencil(c, x, y, angle, body, highlight, shade) {
    c.save();
    c.translate(x, y);
    c.rotate(angle * rad);
    c.fillStyle = body;
    c.fillRect(-330, -11, 292, 22);
    c.fillStyle = shade;
    c.fillRect(-330, 5, 292, 6);
    c.fillStyle = highlight;
    c.fillRect(-330, -11, 292, 6);
    shape(c, 'M-38 -11L1 0L-38 11Q-44 6 -38 4Q-44 0 -38 -4Q-44 -7 -38 -11', '#eec994');
    shape(c, 'M-38 4L1 0L-38 11Q-44 6 -38 4', '#d5a877');
    shape(c, 'M-12 -3L1 0L-12 3Z', body);
    c.restore();
  }
  let table;
  function background() {
    if (table) return table;
    table = typeof OffscreenCanvas === 'function' ? new OffscreenCanvas(1280, 720)
      : document.createElement('canvas');
    table.width = 1280;
    table.height = 720;
    const c = table.getContext('2d');
    c.fillStyle = gradient(c, 80, 0, 1230, 690, '#f8f3e8', '#ede9df', '#e4dfd2');
    c.fillRect(0, 0, 1280, 720);
    // Fine, low-contrast grain. A fixed seed makes each test repeatable.
    const pixels = c.getImageData(0, 0, 1280, 720);
    let seed = 17;
    for (let i = 0; i < pixels.data.length; i += 4) {
      seed = (1664525 * seed + 1013904223) >>> 0;
      const d = (seed >>> 29) - 4;
      for (let j = i; j < i + 3; ++j) pixels.data[j] += d;
    }
    c.putImageData(pixels, 0, 0);
    c.shadowColor = '#5a423936';
    c.shadowBlur = 9;
    c.shadowOffsetY = 6;
    poly(c, [[990, 760], [1218, 557], [1420, 691], [1420, 750]], '#f9ba51');
    poly(c, [[1118, 772], [1265, 518], [1402, 533], [1390, 781]], '#dc735a');
    poly(c, [[-10, 8], [285, -29], [66, 126]], '#b8afd4');
    c.shadowBlur = 3;
    c.shadowOffsetY = 3;
    pencil(c, 214, 194, 36, '#eb9f29', '#fec450', '#c47418');
    pencil(c, 239, 158, 31, '#e66956', '#f6856d', '#ba503d');
    return table;
  }
  // A square on a gently tilted plane. The mild perspective and illumination
  // changes are independent of the translation, masking and in-plane rotation.
  function pose(t, variant) {
    const p = Math.min(t, 14.8);
    let angle;
    if (variant === 'spin') angle = -10 + 360 * ((p / 14.8 + smooth(p, 0, 14.8)) / 2);
    else if (variant === 'loss') angle = -10 + 45 * smooth(p, 0, 6) +
      113 * smooth(p, 6.5, 7.95) + 44 * smooth(p, 9, 14.8);
    else angle = -10 + 33 * smooth(p, 0, 6.65) + 164 * smooth(p, 6.65, 14.8);
    const cx = 634 + 58 * Math.sin(p * .62) - 30 * Math.sin(p * 1.23);
    const cy = 357 + 17 * Math.sin(p * 1.19);
    const s = 437 + 13 * Math.sin(p * 1.53);
    const a = angle * rad, co = Math.cos(a), si = Math.sin(a);
    const tiltX = .049 * Math.sin(p * .84), tiltY = .042 * Math.sin(p * 1.4);
    const point = (u, v) => {
      const x = u - .5, y = v - .5;
      const k = s / (1 + x * tiltX + y * tiltY);
      return [cx + k * (co * x - si * y), cy + k * (si * x + co * y)];
    };
    return {
      cx, cy, corners: [point(0, 0), point(1, 0), point(1, 1), point(0, 1)],
      start: point(1, .38), end: point(.62, 0)
    };
  }
  // Intersect a ray from the centre with the moving edge to place a grip.
  function grip({cx, cy, corners}, t) {
    const slope = -.41 + .09 * Math.sin(t * 1.3);
    for (let i = 0; i < corners.length; ++i) {
      const [x, y] = corners[i], [X, Y] = corners[(i + 1) % corners.length];
      const u = (cy - y + slope * (x - cx)) / (Y - y - slope * (X - x));
      if (u >= 0 && u <= 1 && x + (X - x) * u < cx)
        return [x + (X - x) * u, y + (Y - y) * u];
    }
    return [cx - 220, cy];
  }
  function hold(c, pos, t, thumb) {
    c.save();
    c.translate(...pos);
    c.rotate(-.43 + .10 * Math.sin(t * 1.3));
    if (thumb) {
      const lift = 8 * Math.sin(2.5 * t);
      c.translate(lift, 0);
      shape(c, 'M-68 -46Q-37 -49 23 -25Q63 -13 54 13Q48 36 11 26L-67 8Z', '#62372332');
      shape(c, 'M-92 -56Q-48 -57 24 -31Q62 -22 54 6Q47 29 9 19L-57 5Q-93 -7 -92 -56',
        gradient(c, 0, -48, -16, 17, '#e9a27a', '#ffc599', '#efaa7a'));
      c.rotate(.25);
      shape(c, 'M15 -21Q13 -35 32 -33Q48 -32 50 -19Q48 -6 29 -6Q17 -6 15 -11Z', '#f8d2b8');
      shape(c, 'M30 -33Q48 -32 50 -19Q48 -13 46 -12Q45 -30 30 -33', '#ffebd9');
    } else {
      shape(c, 'M-465 -47L-178 -50Q-132 -80 -49 -85Q-22 -85 -1 -72L68 -32L37 57L-70 89Q-140 94 -182 59L-465 78Z',
        gradient(c, 0, -80, 0, 90, '#ffcca5', '#f2ac7d', '#dd8968'));
      shape(c, 'M-880 -92L-171 -65L-180 86L-880 120Z', gradient(c, -207, -67, -211, 90, '#ada6d0', '#a299c8', '#8f85b7'));
      shape(c, 'M-211 -73L-165 -69L-176 88L-221 84Z', '#c2b9dc');
      shape(c, 'M-199 -72L-191 -72L-201 85L-210 85Z', '#eee6ee');
    }
    c.restore();
  }
  function scissorHandle(c, color) {
    shape(c, 'M23 -15L66 -29L74 -8L25 3Z', '#c35139');
    c.beginPath();
    c.ellipse(93, -13, 43, 27, 0, 0, Math.PI * 2);
    c.lineWidth = 15;
    c.strokeStyle = color;
    c.stroke();
  }
  function blades(c, start, end, progress, t, back) {
    const dist = Math.hypot(start[0] - end[0], start[1] - end[1]);
    const angle = Math.atan2(start[1] - end[1], start[0] - end[0]);
    const approach = 124 * (1 - smooth(t, .1, 1.6)) + 690 * smooth(t, 6.45, 8.1);
    const open = .05 + .13 * (.5 + .5 * Math.cos(progress * 12 * Math.PI));
    c.save();
    c.translate(...start);
    c.rotate(angle);
    c.translate(73 - progress * dist + approach, 0);
    if (!back) {
      shape(c, 'M74 -48Q106 -99 150 -71L207 -32L599 -27V91L179 77Q96 100 63 23Z',
        gradient(c, 40, -62, 35, 100, '#ffcb9f', '#eea777', '#d8855d'));
      shape(c, 'M230 -47L850 -66L850 121L223 84Z', gradient(c, 240, -45, 247, 96, '#b8b0d5', '#a49dc8', '#978fbd'));
      shape(c, 'M211 -49L251 -48L245 92L203 88Z', '#c6bddf');
      c.save();
      c.scale(1, -1);
      c.rotate(-open);
      scissorHandle(c, '#ce5239');
      c.restore();
    }
    c.save();
    if (back) c.scale(1, -1);
    c.rotate(-open);
    shape(c, 'M-124 -7Q-133 -5 -128 3L-116 9L3 10L74 0L64 -15L8 -12Z',
      gradient(c, 0, -14, 0, 10, '#88919b', '#e6e9ee', '#a6b0bf'));
    shape(c, 'M-127 2L-114 8L-5 10L-57 5Z', '#f9fafb');
    if (!back) scissorHandle(c, '#ec7149');
    c.restore();
    if (!back) {
      oval(c, 0, 0, 11, 11, '#606776');
      oval(c, 0, -1, 8, 8, '#dde3e6');
      oval(c, 0, -1, 4, 4, '#88909c');
      shape(c, 'M82 -29Q95 -60 143 -51Q174 -49 191 -30L185 29L141 11Q89 7 82 -29',
        gradient(c, 111, -55, 105, 6, '#f6ab7c', '#ffcca1', '#e69a71'));
      oval(c, 107, -27, 17, 12, '#f9d5ba');
      shape(c, 'M105 19Q105 7 122 8L147 13Q160 16 158 35Q153 47 136 42L117 38Q103 34 105 19', '#ffc89c');
    }
    c.restore();
  }
  function draw(c, width, height, seconds, variant = 'main') {
    const t = Math.max(0, Math.min(duration, seconds));
    const now = Math.min(14.8, t);
    const frame = pose(now, variant);
    const {corners, start, end} = frame;
    const cutting = variant === 'main';
    const p = cutting ? ramp(t, 1.6, 6.45) : 0;
    const scissors = cutting && t < 8.1;
    const [tl, tr, br, bl] = corners;
    const tip = mix(start, end, p);
    const paper = p === 1 ? [tl, end, start, br, bl] : corners;
    const hand = grip({...frame, corners: paper}, now);
    c.save();
    c.scale(width / 1280, height / 720);
    c.beginPath();
    c.rect(0, 0, 1280, 720);
    c.clip();
    c.drawImage(background(), 0, 0);
    hold(c, hand, now, false);
    const shade = gradient(c, 352, 121 + 70 * Math.sin(now), 950, 630,
      '#49cabe', '#28b4ac', '#179c9a');
    poly(c, translate(paper, 7, 15), '#49352611');
    poly(c, translate(paper, 3, 7), '#49352619');
    if (scissors) blades(c, start, end, p, t, true);
    if (p === 1) {
      const atCut = pose(6.45, 'main');
      const drift = smooth(t, 6.45, 7.55);
      const [x, y] = atCut.corners[1];
      c.save();
      c.translate(x + (1100 - x) * drift, y + (129 - y) * drift);
      c.rotate(-.7 * drift);
      c.translate(-x, -y);
      const scrap = [atCut.end, atCut.corners[1], atCut.start];
      poly(c, translate(scrap, 2, 4), '#49352622');
      poly(c, scrap, shade);
      c.restore();
    }
    poly(c, translate(paper, 0, 2), '#197d7b');
    poly(c, paper, shade);
    if (p > 0 && p < 1) {
      // A small opening grows behind the blades, leaving the rest unmarked.
      const gap = 2 + 15 * p;
      const x = start[1] - end[1], y = end[0] - start[0];
      const d = Math.hypot(x, y);
      const split = [start[0] + gap * x / d, start[1] + gap * y / d];
      poly(c, [start, split, tip], '#947a65');
      poly(c, [start, mix(start, split, .70), tip], '#eae4da');
    }
    hold(c, hand, now, true);
    if (scissors) blades(c, start, end, p, t, false);
    let visible = true;
    if (variant === 'loss' && t >= 5.5 && t <= 9) {
      const top = -890 + 810 * smooth(t, 5.5, 6.45) + 810 * smooth(t, 8, 9);
      visible = !corners.every(([, y]) => y > top && y < top + 810);
      c.fillStyle = '#52382122';
      c.fillRect(127, top + 12, 1040, 810);
      c.fillStyle = gradient(c, 110, 20, 1050, 590, '#e5c19c', '#d7ab81');
      c.fillRect(120, top, 1040, 810);
    }
    c.restore();
    return {
      corners: corners.map(([x, y]) => [x * width / 1280, y * height / 720]),
      visible
    };
  }
  window.PaperDemo = {draw, duration};
})();
