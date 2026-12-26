'use strict';

// Generate the silhouette in sheet coordinates without using the product
// template. Only RGBA pixels and frame times are passed to FoldTracker.
const assert = require('node:assert/strict');
const {frame} = require('./stress.cjs');
const {FoldTracker} = require('../fold.js');
const W=480, H=270, short=128, long=192;
const smooth = t => t*t*(3-2*t);

function pixels(portrait,kind,scale,t,i) {
  const [w,h] = portrait ? [short,long] : [long,short];
  const z = 1+(scale-1)*smooth(Math.max(0,2*t-1));
  const angle = (portrait?-1:1)*(7*t+.55*Math.sin(i/7));
  const cx = 240+8*t+1.5*Math.sin(i/6);
  const color = portrait ? [242,232,201] : [238,145,181];
  const {rgba} = frame({width:w*z,height:h*z,x:cx,y:135,angle,color});
  if (!t) return rgba;
  const c = Math.cos(angle*Math.PI/180)/z, s = Math.sin(angle*Math.PI/180)/z;
  const leg = short*t*(kind==='small'?.7:1);
  for (let y=0; y<H; y++) for (let x=0; x<W; x++) {
    const j = 4*(y*W+x);
    if (rgba[j]<150) continue; // Already background.
    const dx = x+.5-cx, dy = y+.5-135;
    const u = w/2+c*dx+s*dy, v = h/2-s*dx+c*dy;
    const sum = kind==='wrong' ? (portrait?u+h-v:w-u+v) : u+v;
    const missing = kind==='no-strip' && Math.max(u,v)>long-(long-short)*t;
    // A tiny triangular loss at the opposite corner removes <1% of the sheet.
    const clipped = kind==='clip' && (w-u)+(h-v)<short*.14*t;
    if (sum<leg || missing || clipped) {
      if (kind==='hand') rgba.set([215,151,123,255],j);
      else rgba.set([58,61,64,255],j);
    }
  }
  return rgba;
}

function run(portrait,kind,scale) {
  const tr = new FoldTracker('diag');
  let i = 0;
  const step = t => {
    const data = pixels(portrait,kind,scale,t,i);
    if (!i) assert(tr.pick(data,W,H,240,135),'initial pick');
    return tr.update(data,W,H,i++*50);
  };
  assert.equal(step(0).state,'ready');
  const moving = Array.from({length:18},(_,j)=>step(smooth((j+1)/19)));
  const held = Array.from({length:32},()=>step(1));
  const opening = Array.from({length:18},(_,j)=>step(smooth((18-j)/19)));
  const opened = Array.from({length:6},()=>step(0));
  assert(opened.every(r=>r.state==='ready'),'did not reopen without a new pick');
  if (kind==='correct' || kind==='clip') {
    const last = held.at(-1);
    assert(held.slice(-4).every(r=>r.state==='matched'),'final: '+last.state+' '+last.reason);
    assert(Math.abs(last.fraction-(1-short/(2*long)))<.05,'incorrect retained area '+last.fraction);
  } else {
    assert(![...moving,...held,...opening].some(r=>r.state==='matched'),'false success');
    if (kind==='hand') assert(held.every(r=>r.state==='uncertain'),'graded the hand');
  }
  return i;
}

let passed=0, total=0;
for (const portrait of [false,true]) {
  for (const kind of ['correct','clip','wrong','small','hand','no-strip']) {
    for (const scale of (kind==='clip'?[.8,1,1.2]:[1])) {
      const name = [portrait?'portrait':'landscape',kind,scale+'x'].join(' / ');
      try {
        total+=run(portrait,kind,scale);
        passed++;
        console.log('PASS',name);
      } catch (err) { process.exitCode=1; console.error('FAIL',name,err.message); }
    }
  }
}
console.log('Diagonal pixel tests:',passed+'/16 | passing frames',total);
