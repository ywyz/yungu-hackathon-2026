'use strict';

// Independent, synthetic silhouettes. x runs along the intended fold motion.
// Transpose the paper coordinates to test the same errors on upright sheets.
const assert = require('node:assert/strict');
const {FoldTracker} = require('../fold.js');
const W=480, H=270, L=192, S=128;
const inside = (x,y) => x>=0 && x<L && y>=0 && y<S;

function visible(x,y,shape) {
  if (shape==='gone') return false;
  if (shape==='skew') {
    // Reflect the moving half across a 15° off-axis crease. The outline
    // includes any corners that protrude beyond the stationary half.
    const slope = Math.tan(Math.PI/12);
    const d = x-L/2-slope*(y-S/2);
    const step = 2*d/(1+slope*slope);
    return d>=0 && (inside(x,y) || inside(x-step,y+slope*step));
  }
  if (!inside(x,y)) return false;
  if (shape==='flat') return true;
  if (shape==='wrong-axis') return y>=S/2;
  if (shape==='quarter') return x>=L/4; // edge stopped one quarter of the way across
  if (shape==='misaligned') return x>=3*L/8; // both moving corners fall 48 px short
  if (shape==='correct') return x>=L/2;
  throw new Error('Unknown shape '+shape);
}

function image(kind,shape) {
  const pixels = new Uint8ClampedArray(W*H*4);
  const color = kind==='lr' ? [238,145,181,255] : [242,232,201,255];
  const desk = [41,57,70,255];
  for (let row=0; row<H; row++) for (let col=0; col<W; col++) {
    const u=col+.5-W/2, v=row+.5-H/2;
    const x=(kind==='lr'?u:v)+L/2, y=(kind==='lr'?v:u)+S/2;
    pixels.set(visible(x,y,shape)?color:desk,(row*W+col)*4);
  }
  return pixels;
}

function run(kind,error) {
  const tr = new FoldTracker(kind);
  const flat = image(kind,'flat');
  let n = 0;
  const hold = (pixels,count) => Array.from({length:count},()=>tr.update(pixels,W,H,n++*50));
  assert(tr.pick(flat,W,H,W/2,H/2),'initial pick');
  assert(hold(flat,3).every(r=>r.state==='ready'),'initial lock');
  const bad = hold(image(kind,error),25);
  const hits = bad.filter(r=>r.state==='matched').length;
  assert.equal(hits,0,hits+'/25 false-positive frames');
  if (error==='gone') assert(bad.every(r=>r.state==='uncertain'&&!r.corners),'guide during loss');
  if (['quarter','misaligned','wrong-axis'].includes(error)) assert.equal(bad.at(-1).state,'mismatch');
  if (error==='wrong-axis') assert.equal(bad.at(-1).reason,'axis','wrong-axis feedback');
  assert(hold(flat,5).every(r=>r.state==='ready'),'return without re-picking');
  const good = hold(image(kind,'correct'),24);
  assert(good.slice(-4).every(r=>r.state==='matched'),'correct fold after return');
  console.log('PASS',kind,error,'|',bad.at(-1).state,bad.at(-1).reason,'→ ready → matched');
  return n;
}

let passed=0, frames=0;
for (const kind of ['lr','tb']) for (const error of ['skew','quarter','misaligned','wrong-axis','gone']) {
  try { frames+=run(kind,error); passed++; }
  catch (err) { console.error('FAIL',kind,error,err.message); process.exitCode=1; }
}
console.log('Fold error tests:',passed+'/10 | passing frames',frames);
