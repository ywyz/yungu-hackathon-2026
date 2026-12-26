'use strict';

// Synthetic only. Recreate a cool cast and channel clipping from three sample
// colors. No camera frames are stored or read.
const assert = require('node:assert/strict');
const {FoldTracker} = require('../fold.js');
const W = 480, H = 270;
const colors = [[208,217,228], [228,242,255], [247,255,255]];
const desk = new Uint8ClampedArray(W*H*4);
for (let j=0; j<desk.length; j+=4) desk.set([46,53,66,255],j);

function sheet(rgb,seed,half='') {
  const pixels = desk.slice();
  for (let y=71; y<199; y++) {
    const shade = (y-135)/12;
    for (let x=144; x<336; x++) {
      const j = (y*W+x)*4;
      if (x<240 && half) {
        if (half==='hand') pixels.set([215,151,123,255],j);
        continue;
      }
      for (let c=0; c<3; c++) {
        seed = (Math.imul(1664525,seed)+1013904223)>>>0;
        pixels[j+c] = rgb[c]+shade+((seed>>>16)%7-3);
      }
    }
  }
  return pixels;
}

function run(label,fn) {
  try { fn(); console.log('PASS',label); }
  catch (err) { process.exitCode=1; console.error('FAIL',label,err.message); }
}

for (const [start,rgb] of colors.entries()) {
  run('pale '+rgb+' / exposure sweep / hand / recovery / fold',()=>{
    const tr = new FoldTracker('lr');
    let n = 0;
    const update = (color,half) => tr.update(sheet(color,n,half),W,H,n++*50);
    const check = color => {
      const r = update(color);
      assert.equal(r.state,'ready','frame '+n+' '+color+' '+(r.reason||r.state));
      const expected = [[144,71],[336,71],[336,199],[144,199]];
      assert(expected.every(([x,y],i)=>Math.hypot(x-r.corners[i][0],y-r.corners[i][1])<5),
        'corner drift at frame '+n);
    };
    assert(tr.pick(sheet(rgb,0),W,H,240,135),'initial pick: '+tr.mask.failure);
    check(rgb);
    // Vary exposure through both extremes and back without re-sampling.
    let prev = rgb;
    const cycle = [0,1,2,1];
    for (let step=1; step<=4; step++) {
      const index = cycle[(start+step)%4];
      const next = colors[index];
      for (let t=1; t<=8; t++) check(prev.map((v,c)=>Math.round(v+(next[c]-v)*t/8)));
      prev = next;
    }
    // Same visible half rectangle for 1.2 s, with either skin or desk exposed.
    for (let i=0; i<24; i++) assert.equal(update(rgb,'hand').state,'uncertain','hand at frame '+n);
    check(rgb);
    let result;
    for (let i=0; i<24; i++) result = update(rgb,'fold');
    assert.equal(result.state,'matched','unobstructed half fold');
  });
}
run('uniform white rejected',()=>{
  const white = new Uint8ClampedArray(W*H*4).fill(255);
  assert.equal(new FoldTracker().pick(white,W,H,240,135),false);
});
run('warm half-cover vs neutral shadow on a grey background',()=>{
  const tr=new FoldTracker('lr'), mat=[106,107,112,255], paper=[178,180,182,255];
  const flat=new Uint8ClampedArray(W*H*4);
  for(let y=0;y<H;y++)for(let x=0;x<W;x++)
    flat.set(x>=144&&x<336&&y>=71&&y<199?paper:mat,(y*W+x)*4);
  assert(tr.pick(flat,W,H,240,135));
  let n=0;
  const step=pixels=>tr.update(pixels,W,H,n++*50).state;
  // The warm patch is only 44 RGB units from the mat. The shadow is
  // comparably distant, but darkens all three channels equally.
  const warm=[148,117,102,255], shadow=[81,82,87,255];
  for(const patch of [warm,shadow,mat]){
    assert.equal(step(flat),'ready');
    const half=flat.slice();
    for(let y=71;y<199;y++)for(let x=144;x<240;x++)half.set(patch,(y*W+x)*4);
    const states=Array.from({length:24},()=>step(half));
    assert.equal(tr.comparison.foreign,0);
    if(patch===warm){
      assert(states.every(s=>s==='uncertain'),'warm half-cover graded');
      assert.equal(tr.comparison.localContrast,1);
    }else{
      assert(states.slice(-4).every(s=>s==='matched'),'unobstructed fold rejected');
      assert.equal(tr.comparison.localContrast,0);
    }
  }
});
run('estimate two moving edge grips without grading them',()=>{
  const tr=new FoldTracker('lr'),rgb=colors[1];
  assert(tr.pick(sheet(rgb,0),W,H,240,135));
  let peak=0;
  for(let i=0;i<60;i++){
    const data=sheet(rgb,i);
    const depth=i===0?0:Math.round(20+16*Math.sin(i/8));
    const offset=Math.round(14*Math.cos(i/6));
    for(const side of [-1,1])for(let y=105;y<165;y++)for(let x=0;x<depth;x++){
      const col=side<0?144+x:335-x;
      data.set([215,151,123,255],((y+side*offset)*W+col)*4);
    }
    const r=tr.update(data,W,H,i*50);
    assert(['ready','grip'].includes(r.state),'guide missing at '+i+' '+r.reason);
    assert(r.projectedPx>23000&&r.projectedPx<26000);
    peak=Math.max(peak,Math.abs(r.occlusionEstimate-120*depth/(192*128)));
  }
  assert(peak<.04,'occlusion estimate error '+peak);
  console.log('Peak error', (peak*100).toFixed(2),'percentage points');
  const covered=tr.update(sheet(rgb,55,'hand'),W,H,3100);
  assert(!covered.corners&&covered.occlusionEstimate==null&&covered.state==='uncertain');
});
