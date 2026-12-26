'use strict';

// Synthetic 480 × 270. Each sequence has one pick and 50 ms between frames.
const assert = require('node:assert/strict');
const {FoldTracker} = require('../fold.js');
const W = 480, H = 270, desk = [46,53,66], hand = [215,151,123];
const full = [144,71,192,128];
function paint(pixels,[left,top,w,h],rgb) {
  const row = new Uint8ClampedArray(w*4);
  for (let x=0; x<w; x++) row.set([...rgb,255],x*4);
  for (let y=top; y<top+h; y++) pixels.set(row,(y*W+left)*4);
  return pixels;
}
const blank = (rgb=desk) => paint(new Uint8ClampedArray(W*H*4),[0,0,W,H],rgb);

// Same brightness, different tint. Relative to the neutral sample, the
// channel offsets span 12 levels at the edge and 13 on the background.
function neutral() {
  const tr = new FoldTracker();
  const pixels = blank([135,143,152]);
  paint(pixels,full,[141,143,145]);
  paint(pixels,[312,71,24,128],[135,143,151]);
  assert(tr.pick(pixels,W,H,240,135),'background merged with paper');
  const result = tr.update(pixels,W,H,0);
  assert.equal(result.state,'ready');
  assert.equal(tr.region.area,192*128,'lost the slightly tinted right edge');
  assert.equal(tr.update(blank([135,143,152]),W,H,50).state,'uncertain');
  console.log('PASS neutral sheet / similar background / edge retained');
}

// Place the shape so only the folded-side probe lands on the visible paper.
// For the diagonal the centre lies in the missing upper-left triangle.
function silhouette(kind,rgb,covered) {
  const pixels = blank();
  if (kind==='diag') {
    if (covered) paint(pixels,[176,87,192,128],hand);
    for (let y=0; y<128; y++) paint(pixels,[176+128-y,87+y,64+y,1],rgb);
    return pixels;
  }
  if (covered) paint(pixels,full,hand);
  const half = kind==='lr' ? [250,71,96,128] : [144,145,192,64];
  return paint(pixels,half,rgb);
}

function recovery(kind,returnWhole) {
  const tr = new FoldTracker(kind);
  const first = paint(blank(),full,[178,180,182]);
  const shifted = [212,225,236]; // exposure and white balance changed behind the hand
  const open = paint(blank(),full,shifted);
  const folded = silhouette(kind,shifted,false);
  const covered = silhouette(kind,shifted,true);
  let n = 0;
  const hold = (pixels,count) => Array.from({length:count},
    ()=>tr.update(pixels,W,H,n++*50).state);
  const reference = () => [tr.base.w,tr.base.h,tr.base.ratio,tr.mask.initialArea];
  assert(tr.pick(first,W,H,240,135));
  assert.equal(hold(first,1)[0],'ready');
  const original = reference();
  const interruptions = [blank(),paint(blank(),full,hand)];
  if (kind!=='diag') interruptions.push(paint(blank(),[212,115,56,40],shifted));
  for (const pixels of interruptions) {
    assert(hold(pixels,20).every(s=>s==='uncertain'),'accepted background, hand, or small patch');
    assert.equal(tr.reacquisitions,0,'adopted a false reference');
  }
  if (returnWhole) {
    const states = hold(open,10);
    assert(!states.includes('matched') && states.at(-1)==='ready','full sheet not recovered');
  }
  const states = hold(folded,26);
  assert.equal(tr.reacquisitions,1,'expected a single automatic recovery');
  assert(states.includes('checking'),'skipped stable shape check');
  assert(!states.slice(0,14).includes('matched'),'premature match');
  assert(states.slice(-4).every(s=>s==='matched'),'stable fold not recognized');
  const expected = kind==='diag' ? 2/3 : .5;
  assert(Math.abs(tr.region.area/original[3]-expected)<.03,'incorrect retained area');
  assert.deepEqual(reference(),original,'recovery replaced unfolded dimensions');
  assert.equal(hold(open,1)[0],'ready','did not unfold');
  const before = tr.reacquisitions;
  assert(hold(covered,20).every(s=>s==='uncertain'),'hand mistaken for a fold');
  assert.equal(tr.reacquisitions,before,'counted a recovery while still covered');
  assert.equal(hold(open,1)[0],'ready','did not recover after hand removal');
  assert.deepEqual(reference(),original,'occlusion changed unfolded dimensions');
  console.log('PASS',kind,returnWhole?'whole first':'fold first',n,'frames | original reference retained');
}

neutral();
function bentEdges(){
  const tr=new FoldTracker('lr');
  const rgb=[238,145,181],flat=paint(blank(),full,rgb);
  const bent=paint(blank(),[164,84,152,102],rgb);
  // Simulate a dark, narrow valley on the sheet and a short segmentation loss.
  paint(bent,[226,89,22,92],desk);
  assert(tr.pick(flat,W,H,240,135));
  assert.equal(tr.update(flat,W,H,0).state,'ready');
  const reference=tr.base.scale;
  for(let i=1;i<=12;i++)assert.equal(tr.update(blank(),W,H,i*50).state,'uncertain');
  for(let i=1;i<=24;i++){
    const r=tr.update(bent,W,H,600+i*50);
    assert.equal(r.state,i<3?'uncertain':'grip','edge recovery '+i);
    if(i>=3)assert(r.corners&&r.occlusionEstimate>.1);
  }
  assert.equal(tr.base.scale,reference);
  assert.equal(tr.update(flat,W,H,1900).state,'ready');
  console.log('PASS bent edges / 38 frames / no grade, original scale retained');
}
bentEdges();
recovery('lr',true);
recovery('lr',false);
recovery('tb',false);
recovery('diag',false);
