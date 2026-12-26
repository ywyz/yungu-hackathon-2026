'use strict';

// Pixel-only acceptance tests. No DOM, camera, demo renderer or hidden pose data
// is available to FoldTracker. Run with node paper-trace/tests/fold.cjs.
const assert = require('node:assert/strict');
const WIDTH = 480, HEIGHT = 270, DT = 50;
const colors = { pink: [238,145,181], cream: [242,232,201] };
const desk = new Uint8ClampedArray(WIDTH * HEIGHT * 4);
for (let j=0; j<desk.length; j+=4) {
  desk[j]=41; desk[j+1]=57; desk[j+2]=70; desk[j+3]=255;
}

// Orthographic top view, with a small lighting gradient and a slow sideways
// translation during rotation. Folded silhouettes are clipped in paper space.
function image(spec, fraction, progress=0, covered=false) {
  const [w,h] = spec.portrait ? [128,186] : [186,128];
  const a = fraction * (spec.portrait ? -21 : 24) * Math.PI / 180;
  const cx = WIDTH/2 + 14*fraction, cy = HEIGHT/2 - 5*fraction;
  const point = ([x,y]) => [
    cx + (x-w/2)*Math.cos(a) - (y-h/2)*Math.sin(a),
    cy + (x-w/2)*Math.sin(a) + (y-h/2)*Math.cos(a)
  ];
  const shape = spec.actual || spec.kind;
  const x = shape==='lr' ? w*progress/2 : shape==='third' ? w*progress/3 : 0;
  const y = shape==='tb' ? h*progress/2 : 0;
  const s = Math.min(w,h)*progress;
  const polygon = shape==='diag' && s>0
    ? [[0,s],[s,0],[w,0],[w,h],[0,h]] : [[x,y],[w,y],[w,h],[x,h]];
  const points = polygon.filter(([u,v],i) => {
    const [nextU,nextV]=polygon[(i+1)%polygon.length];
    return u!==nextU || v!==nextV;
  }).map(point);
  const pixels=desk.slice();
  if (covered) return {pixels, points:[]};
  for (let row=0; row<HEIGHT; row++) {
    const scan = row+.5;
    let low=WIDTH, high=0;
    for (let i=0; i<points.length; i++) {
      const [ax,ay]=points[i], [bx,by]=points[(i+1)%points.length];
      if ((ay>scan)===(by>scan)) continue;
      const hit = ax+(bx-ax)*(scan-ay)/(by-ay);
      low=Math.min(low,hit); high=Math.max(high,hit);
    }
    if (low>=high) continue;
    assert(low>0 && high<WIDTH, 'fixture clipped horizontally');
    const gain=.89+.12*row/HEIGHT;
    const [r,g,b]=colors[spec.color].map(c=>Math.round(c*gain));
    for (let col=Math.ceil(low-.5); col<Math.ceil(high-.5); col++) {
      const off=(row*WIDTH+col)*4;
      pixels[off]=r; pixels[off+1]=g; pixels[off+2]=b;
    }
  }
  return {pixels,points};
}

const cases=[];
for (const color of Object.keys(colors)) {
  for (const kind of ['lr','tb','diag']) {
    cases.push({color,kind,portrait:color==='cream',expect:'matched'});
  }
}
cases.push(
  {color:'cream',kind:'lr',actual:'third',expect:'mismatch'},
  {color:'pink',kind:'lr',actual:'tb',expect:'mismatch'},
  {color:'pink',kind:'lr',actual:'half-cover',expect:'uncertain'},
  {color:'cream',kind:'lr',actual:'half-cover',expect:'uncertain'},
  {color:'cream',kind:'diag',actual:'cover',expect:'uncertain'}
);

function run(FoldTracker,spec) {
  const tracker = new FoldTracker(spec.kind);
  const flat = image(spec,0);
  let n=0;
  const update = frame => tracker.update(frame.pixels,WIDTH,HEIGHT,n++*DT);
  const repeat = (frame,count) => Array.from({length:count},()=>update(frame));
  assert(tracker.pick(flat.pixels,WIDTH,HEIGHT,WIDTH/2,HEIGHT/2),'initial color pick');
  const initial = repeat(flat,25);
  assert.equal(initial.at(-1).state,'ready','static rectangle not ready');
  if(spec.actual==='half-cover'){
    const partial=image(spec,0);
    for(let y=64;y<206;y++)for(let x=132;x<240;x++){
      partial.pixels.set([214,151,123,255],(y*WIDTH+x)*4);
    }
    const obstructed=repeat(partial,40);
    assert(obstructed.every(r=>r.state!=='matched'),'half-cover accepted as a fold');
    assert.equal(obstructed.at(-1).state,'uncertain','half-cover should not be graded');
    assert.equal(repeat(flat,20).at(-1).state,'ready');
    return {n,peak:0};
  }
  const rotating = [];
  let peak=0;
  for (let i=1; i<=18; i++) {
    const frame=image(spec,i/18);
    const r=update(frame);
    rotating.push(r);
    if (!r.corners || r.corners.length!==4) continue;
    for (const [x,y] of frame.points) {
      const nearest = Math.min(...r.corners.map(([u,v])=>Math.hypot(u-x,v-y)));
      peak=Math.max(peak,nearest);
    }
  }
  assert(rotating.filter(r=>r.corners?.length===4).length>=15,'too few tracked frames during rotation');
  assert(peak<=9,'corner error during rotation '+peak.toFixed(2)+'px');
  const held = repeat(image(spec,1),12);
  assert.equal(held.at(-1).state,'ready','unfolded rectangle should stay ready after rotation');
  assert(![...initial,...rotating,...held].some(r=>r.state==='matched'),'unfolded paper accepted');
  if (spec.actual==='cover') {
    const hidden=repeat(image(spec,1,0,true),36);
    assert(hidden.every(r=>['folding','uncertain'].includes(r.state)),'did not suspend judgement under full cover');
    assert(!repeat(image(spec,1),36).some(r=>r.state==='matched'),'paper reappeared unfolded but was accepted');
    return {n,peak};
  }

  const during=[];
  for (let i=1; i<14; i++) during.push(update(image(spec,1,i/14)));
  const after = repeat(image(spec,1,1),40);
  if (spec.expect==='mismatch') {
    assert(![...during,...after].some(r=>r.state==='matched'),'incorrect fold accepted');
  }
  assert.deepEqual(after.slice(-4).map(r=>r.state),Array(4).fill(spec.expect),'stable final silhouette');
  const opened = repeat(image(spec,1),40);
  assert.equal(opened.at(-1).state,'ready','unfolded paper did not return to ready');
  return {n,peak};
}

function patternedBackground(FoldTracker,color){
  const spec={color,kind:'lr'};
  function render(covered,folded){
    const pixels=image(spec,0,folded?1:0).pixels;
    for(let y=0;y<HEIGHT;y++)for(let x=0;x<WIDTH;x++){
      const i=4*(y*WIDTH+x);
      if(pixels[i]===41&&(((x>>4)^(y>>4))&1))pixels.set([137,141,149,255],i);
      if(covered&&x>=130&&x<240&&y>=63&&y<207)pixels.set([214,151,123,255],i);
    }
    return pixels;
  }
  const tr=new FoldTracker('lr'),flat=render(false,false);
  assert(tr.pick(flat,WIDTH,HEIGHT,240,135));
  let time=0;
  const hold=pixels=>Array.from({length:25},()=>tr.update(pixels,WIDTH,HEIGHT,time+=DT).state);
  assert.equal(hold(flat).at(-1),'ready');
  assert(hold(render(true,false)).every(s=>s==='uncertain'),'patterned background half-cover');
  assert.equal(hold(flat).at(-1),'ready');
  assert.equal(hold(render(false,true)).at(-1),'matched','fold on patterned background');
}

if (require.main===module) {
  const {FoldTracker}=require('../fold.js');
  let total=0,passed=0;
  for (const spec of cases) {
    const label=[spec.color,spec.portrait?'portrait':'landscape',spec.kind,spec.actual||'correct'].join(' / ');
    try {
      const {n,peak}=run(FoldTracker,spec);
      console.log('PASS',label,'| frames',n,'| max rotation error',peak.toFixed(2)+'px');
      total+=n; passed++;
    } catch (err) {
      console.error('FAIL',label,err.message);
      process.exitCode=1;
    }
  }
  console.log('Fold pixel tests:',passed+'/'+cases.length,'| passing frames',total);
  for(const color of Object.keys(colors)){
    patternedBackground(FoldTracker,color);
    console.log('PASS',color,'/ patterned background / half-cover, recovery and fold | frames 100');
  }
}
module.exports={image,cases,run};
