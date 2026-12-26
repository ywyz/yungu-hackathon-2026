'use strict';

// node tests/fold-rotation.cjs — synthetic 480 × 270, one pick per sequence.
const assert = require('node:assert/strict');
const {frame} = require('./stress.cjs');
const {FoldTracker, template} = require('../fold.js');
const {project} = require('../tracker.js');

// Derive the expected guide from the known physical edges, independently of
// template() and project(). Keep endpoint order to catch a reversed arrow.
function expected(kind, [a,b,c,d], w, h) {
  const mid = (p,q) => p.map((v,i) => (v+q[i])/2);
  if (kind==='lr') return [mid(a,b),mid(d,c),mid(a,d),mid(b,c)];
  if (kind==='tb') return [mid(a,d),mid(b,c),mid(a,b),mid(d,c)];
  const side = Math.min(w,h);
  const top = a.map((v,i) => v+(b[i]-v)*side/w);
  const left = a.map((v,i) => v+(d[i]-v)*side/h);
  return [top,left,a,top.map((v,i) => v+left[i]-a[i])];
}

const steps = 120;
for (const [name,color,w,h] of [['pink',[238,145,181],164,112],['cream',[242,232,201],112,164]]) {
  for (const kind of ['lr','tb','diag']) {
    const tr = new FoldTracker(kind);
    let maxCorner = 0, maxCrease = 0, maxArrow = 0;
    for (let i=0; i<=2*steps; i++) {
      const phase = i*2*Math.PI/steps;
      const zoom = 1+.16*Math.sin(phase);
      const angle = 360*(1-Math.abs(i-steps)/steps);
      const pose = {x:240+60*Math.sin(phase), y:135+12*Math.sin(2*phase),
        width:w*zoom, height:h*zoom, angle, color, grip:i%steps>20 && i%steps<100};
      const {rgba,corners} = frame(pose);
      const label = name+' '+kind+' frame '+i+' ('+angle.toFixed(0)+'°)';
      if (!i) assert(tr.pick(rgba,480,270,pose.x,pose.y),label+' pick');
      const r = tr.update(rgba,480,270,i*50);
      assert.equal(r.state,'ready',label+' '+(r.reason||r.state));
      const guide = template(kind,tr.base.w,tr.base.h);
      const actual = [...guide.crease,guide.start,guide.end].map(uv => project(r.corners,...uv));
      const truth = expected(kind,corners,w,h);
      const error = ([x,y],[u,v]) => Math.hypot(x-u,y-v)/(Math.min(w,h)*zoom);
      const corner = Math.max(...corners.map((p,j) => error(p,r.corners[j])));
      const crease = Math.max(error(truth[0],actual[0]),error(truth[1],actual[1]));
      const arrow = Math.max(error(truth[2],actual[2]),error(truth[3],actual[3]));
      // The artwork offsets the arrow slightly from center (.52 or .49).
      assert(corner<.05 && crease<.05 && arrow<.06,label+' '+JSON.stringify({corner,crease,arrow}));
      maxCorner = Math.max(maxCorner,corner);
      maxCrease = Math.max(maxCrease,crease);
      maxArrow = Math.max(maxArrow,arrow);
    }
    const peaks = [maxCorner,maxCrease,maxArrow].map(x => (100*x).toFixed(2)+'%');
    console.log('PASS',name,kind,2*steps+1,'frames | short-edge max error (corner, crease, arrow)',peaks.join(', '));
  }
}

// A thumb covers about 13% of a pale sheet while it turns another 150°.
// Visible edges can support an estimated guide, never a fold verdict.
const pale = new FoldTracker('lr');
for (let angle=0; angle<=360; angle+=3) {
  const {rgba,corners} = frame({x:240,y:135,width:164,height:112,angle,color:[228,242,255]});
  const covered = angle>=45 && angle<195;
  if (covered) {
    const a = angle*Math.PI/180, radius = 30;
    const cx = Math.round(240-63*Math.cos(a)), cy = Math.round(135-63*Math.sin(a));
    for (let y=-radius; y<=radius; y++) for (let x=-radius; x<=radius; x++) {
      if (x*x+y*y<=radius*radius) rgba.set([215,151,123,255],((cy+y)*480+cx+x)*4);
    }
  }
  if (!angle) assert(pale.pick(rgba,480,270,240,135),'pale pick');
  const r = pale.update(rgba,480,270,angle/3*50);
  assert.equal(r.state,covered?'grip':'ready','pale '+angle+'° '+(r.reason||r.state));
  assert(corners.every(([x,y],j)=>Math.hypot(x-r.corners[j][0],y-r.corners[j][1])<112*(covered?.115:.05)),
    'pale corner identity lost at '+angle+'°');
}
console.log('PASS pale / 360° / 121 frames | estimated for 50, recovered with ordered corners');

// A short loss can hide more than 45 degrees of a continuing turn. One
// quarter-turn away the same rectangle looks like a half-width fold.
for (const sign of [1,-1]) {
  const tr=new FoldTracker('lr');
  for(let i=0;i<=72;i++){
    const hidden=i>6&&i<19;
    const {rgba,corners}=frame({x:240,y:135,width:164,height:112,angle:sign*5*i,
      color:[168,172,170],hidden});
    if(!i)assert(tr.pick(rgba,480,270,240,135));
    const result=tr.update(rgba,480,270,50*i);
    if(hidden){
      assert.equal(result.state,'uncertain');
      assert.equal(result.corners,null);
    }else{
      assert.equal(result.state,'ready','continuing turn at frame '+i);
      assert(corners.every(([x,y],j)=>Math.hypot(x-result.corners[j][0],y-result.corners[j][1])<6),
        'corner order after gap at '+i);
    }
  }
  console.log('PASS',sign*360,'degrees / 73 frames / 600 ms interruption');
}

// If the turn was completely hidden, its direction is unknowable. A full
// sheet seen rotated, then moved away, must not become a "half" by scaling.
for(const kind of ['lr','tb']){
  const tr=new FoldTracker(kind);
  let count=0;
  function hold(angle,scale,n,hidden=false){
    const [w,h]=kind==='lr'?[170,124]:[124,170];
    const {rgba}=frame({x:240,y:135,width:w*scale,height:h*scale,
      angle,hidden,color:[172,176,174]});
    if(!count)assert(tr.pick(rgba,480,270,240,135));
    return Array.from({length:n},()=>tr.update(rgba,480,270,count++*50));
  }
  assert.equal(hold(0,1,10).at(-1).state,'ready');
  hold(0,1,24,true);
  const rotated=[...hold(90,1.12,18),...hold(90,.8,40)];
  assert(!rotated.some(r=>r.state==='matched'),kind+' rotated full sheet mistaken for fold');
  assert.equal(hold(0,1,5).at(-1).state,'ready');
  console.log('PASS',kind,'/ hidden turn and zoom /',count,'frames');
}
