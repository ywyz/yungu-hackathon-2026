'use strict';

// Synthetic pixels only. Simulated 30 FPS time, independent of wall-clock speed.
const assert = require('node:assert/strict');
const {frame} = require('./stress.cjs');
const {FoldTracker} = require('../fold.js');
const pink = [238,145,181], cream = [242,232,201];
const dt = 1000/30;

function session(kind,color) {
  const tr = new FoldTracker(kind);
  let n = 0;
  // The right or bottom edge stays put as the visible sheet contracts.
  function step(visible=1,i=0,hidden=false,scale=1) {
    const z = scale*(1+.015*Math.sin(i/7));
    const width = 192*(kind==='lr'?visible:1), height = 128*(kind==='tb'?visible:1);
    const {rgba} = frame({
      x:240+scale*(192-width)/2+.44*i, y:135+scale*(128-height)/2+2*Math.sin(i/9),
      width:width*z, height:height*z, angle:2*Math.sin(i/8), color, hidden
    });
    if(!n)assert(tr.pick(rgba,480,270,240,135),'pick');
    return tr.update(rgba,480,270,n++*dt);
  }
  for(let i=0;i<12;i++)assert.equal(step().state,'ready','full sheet');
  return step;
}

function handheld(kind,color,glitch) {
  const step=session(kind,color);
  for(let i=1;i<12;i++)assert.notEqual(step(1-i/24).state,'matched','premature verdict');
  // Drift 9.24 px in 700 ms. On one trial the segmented edge overshoots
  // for two frames, crossing the upper half-fold tolerance.
  const after=Array.from({length:55},(_,i)=>{
    const edgeError=glitch&&(i===9||i===10);
    const result=step(edgeError ? .57 : .5,i);
    if(edgeError)assert.notEqual(result.state,'matched','57% edge accepted');
    return result;
  });
  const first=after.findIndex(r=>r.state==='matched');
  assert(!after.some(r=>r.state==='mismatch'),'incorrect rejection');
  assert(first>=0&&first*dt<=1500,'no match within 1.5 s');
  assert(after.slice(-5).every(r=>r.state==='matched'),'unstable feedback');
  for(let i=0;i<8;i++)assert.equal(step(1,55+i).state,'ready','unfold without picking again');
  return 'first match '+Math.round(first*dt)+' ms';
}

function third() {
  const step=session('lr',pink);
  const after=Array.from({length:45},()=>step(2/3));
  assert(!after.some(r=>r.state==='matched'),'one-third fold accepted');
  assert.equal(after.at(-1).state,'mismatch');
}

function changedDistance(kind,color,scale) {
  // Calibrate at 1x, then change distance during the fold. Both axes scale
  // equally. Only the visible portion of the folded axis changes separately.
  const half=session(kind,color);
  const hold=(step,visible,count=30)=>Array.from({length:count},
    ()=>step(visible,0,false,scale).state);
  assert(hold(half,.5).slice(-5).every(s=>s==='matched'),'half not recognized');
  // Even after a positive verdict a bad current edge cannot inherit success.
  assert(!hold(half,.57,2).includes('matched'),'57% edge accepted after match');
  assert.equal(hold(half,.5).at(-1),'matched','half not recovered');
  const wrong=hold(session(kind,color),2/3);
  assert(!wrong.includes('matched'),'scaled one-third accepted');
  assert.equal(wrong.at(-1),'mismatch','one-third not identified');
}

function clippedCorner() {
  // Upright sheet, foreshortening plus a small corner in shadow. Neither
  // an oversized fold nor a hand occupying the other half is acceptable.
  for (const [height,hand,expected] of [[92,false,'matched'],[116,false,'mismatch'],[92,true,'uncertain']]) {
    const tr=new FoldTracker('tb');
    const sheet=(height,hand)=>{
      const data=new Uint8ClampedArray(480*270*4);
      for(let y=0;y<270;y++)for(let x=0;x<480;x++){
        const on=x>=168&&x<312&&y>=35&&y<235;
        const v=y-235+height;
        const cut=height<200&&v>=0&&2*(x-168)+v<52;
        const color=on&&v>=0&&!cut?[170,174,172]:on&&hand?[214,151,123]:[41,57,70];
        data.set([...color,255],(y*480+x)*4);
      }
      return data;
    };
    const flat=sheet(200,false),folded=sheet(height,hand);
    assert(tr.pick(flat,480,270,240,135));
    assert.equal(tr.update(flat,480,270,0).state,'ready');
    const states=Array.from({length:32},(_,i)=>tr.update(folded,480,270,(i+1)*dt).state);
    assert.equal(states.at(-1),expected,JSON.stringify(tr.comparison));
    if(expected!=='matched')assert(!states.includes('matched'));
  }
}

function roundedCorners() {
  const sheet=width=>frame({x:336-width/2,y:135,width,height:128,angle:0,color:pink}).rgba;
  const flat=sheet(192);
  for(const width of [96,128]){
    const tr=new FoldTracker('lr'), folded=sheet(width);
    // Four shallow bevels leave eight vertices. Each corner has a visible
    // endpoint 19/127 of the way along its vertical edge.
    for(let y=0;y<128;y++)for(let x=0;x<width;x++){
      const u=Math.min(x,width-1-x), v=Math.min(y,127-y);
      if(3*u/width+v/19<1)folded.set([58,61,64,255],4*((71+y)*480+336-width+x));
    }
    assert(tr.pick(flat,480,270,240,135));
    assert.equal(tr.update(flat,480,270,0).state,'ready');
    const states=Array.from({length:32},(_,i)=>tr.update(folded,480,270,(i+1)*dt).state);
    assert.equal(tr.region.poly.length,8,'expected an eight-vertex silhouette');
    if(width===128)assert(!states.includes('matched'),'rounded one-third accepted');
    assert(states.slice(-4).every(s=>s===(width===96?'matched':'mismatch')),
      'rounded width '+width+' ended in '+states.at(-1));
  }
}

function interrupted() {
  const step=session('tb',cream);
  // Each half-height silhouette lasts only 300 ms. Separate bursts must
  // not accumulate into the evidence required for one continuous fold.
  for(let k=0;k<6;k++){
    for(let i=0;i<9;i++)assert.notEqual(step(.5).state,'matched','brief half accepted');
    for(let i=0;i<9;i++){
      const hidden=k%2===0;
      assert.equal(step(1,0,hidden).state,hidden?'uncertain':'ready','reset after burst');
    }
  }
}

const cases=[
  ['pink / left to right / drift',()=>handheld('lr',pink,false)],
  ['cream / top to bottom / drift + edge error',()=>handheld('tb',cream,true)],
  ['pink / stable one-third',third],
  ['cream / interrupted evidence',interrupted],
  ['pink / rounded corners / half and one-third',roundedCorners],
  ['upright neutral sheet / corner shadow, wrong size and hand',clippedCorner]
];
for(const scale of [.8,1.12,1.24]){
  for(const [kind,color] of [['lr',pink],['tb',cream]]){
    cases.push([kind+' / '+scale+'x / half, edge error, one-third',
      ()=>changedDistance(kind,color,scale)]);
  }
}
for(const [name,run] of cases){
  try{const detail=run();console.log('PASS',name,detail||'');}
  catch(e){console.error('FAIL',name,e.message);process.exitCode=1;}
}
