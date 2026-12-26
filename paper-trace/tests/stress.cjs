'use strict';

// Run with node paper-trace/tests/stress.cjs. Independent of the UI and its demo.
// This checks geometry, not camera latency, actual lighting or GPU performance.
const W = 480, H = 270, DT = 50;
const tau = 2 * Math.PI;
const sin = Math.sin, cos = Math.cos;
const square = [[0,0],[1,0],[1,1],[0,1]];
const blue = [47,136,210];
const specs = [
  {
    name: 'Blue square, 360° + translation', n: 145,
    pose: t => ({ angle: -9 + 360*t, x: 240 + 55*sin(tau*t), y: 135 + 10*cos(tau*t),
      width: 159, height: 159, color: blue })
  },
  {
    name: 'Magenta rectangle, size + clutter', n: 97,
    pose: t => ({ angle: 12 - 215*t, x: 235 + 39*sin(tau*t), y: 135 + 10*sin(2*tau*t),
      width: 125 + 10*cos(tau*t), height: 169 + 14*cos(tau*t),
      color: [192,59,137], clutter: true })
  },
  {
    name: 'Green sheet, moving tilt', n: 97,
    pose: t => ({ angle: -6 + 170*t, x: 240 - 45*sin(tau*t), y: 135 + 6*cos(tau*t),
      width: 163, height: 161, color: [38,163,110],
      tiltX: 0.060*sin(tau*t), tiltY: 0.043*cos(tau*t) })
  },
  {
    name: 'Red sheet, grip + cropped corner', n: 121, min: 0.9,
    pose: t => ({ angle: 7 - 228*t, x: 238 + 48*cos(tau*t), y: 136 + 7*sin(tau*t),
      width: 158, height: 158, color: [211,54,71], clutter: true,
      grip: t > 0.08 && t < 0.92, cut: t >= 0.48 })
  },
  {
    // A square rotated 180° behind a full occlusion is indistinguishable.
    // Seven ambiguous frames remain hidden; at frame 41 the operator re-picks.
    name: 'Full loss + manual re-pick', n: 67,
    pose: (t, i) => ({ angle: i < 24 ? -4 + i : i < 41 ? 199 : 199 + i - 41,
      x: 242, y: 135, width: 161, height: 161, color: blue,
      hidden: i >= 24 && i < 34, ambiguous: i >= 34 && i < 41, pick: i === 41 })
  }
];

// Rasterize without Canvas or native modules. Coordinates refer to pixel edges.
function fill(dst, polygon, rgb) {
  const ys = polygon.map(p => p[1]);
  const from = Math.max(0, Math.floor(Math.min(...ys)));
  const to = Math.min(H, Math.ceil(Math.max(...ys)));
  for (let y = from; y < to; y++) {
    const scan = y + 0.5;
    let lo = W, hi = 0;
    for (let i=0, j=polygon.length-1; i<polygon.length; j=i++) {
      const a=polygon[j], b=polygon[i];
      if ((a[1]>scan) === (b[1]>scan)) continue;
      const x = a[0] + (scan-a[1]) * (b[0]-a[0]) / (b[1]-a[1]);
      lo = Math.min(lo, x);
      hi = Math.max(hi, x);
    }
    const stop = Math.min(W, Math.ceil(hi-0.5));
    const light = 0.86 + 0.20*y/H;
    const [r,g,b] = rgb.map(c => Math.round(c*light));
    for (let x=Math.max(0,Math.ceil(lo-0.5)); x<stop; x++) {
      const k = (y*W+x)*4;
      dst[k]=r; dst[k+1]=g; dst[k+2]=b; dst[k+3]=255;
    }
  }
}

const desk = new Uint8ClampedArray(W*H*4);
fill(desk, [[0,0],[W,0],[W,H],[0,H]], [58,61,64]);
function frame(p) {
  const rgba = desk.slice();
  const a = p.angle*tau/360;
  function project([u,v]) {
    const dx=u-0.5, dy=v-0.5;
    const d=1+(p.tiltX||0)*dx*2+(p.tiltY||0)*dy*2;
    const x=dx*p.width/d, y=dy*p.height/d;
    return [p.x + x*cos(a)-y*sin(a), p.y + x*sin(a)+y*cos(a)];
  }
  if (p.clutter) {
    // A similarly colored scrap off to the side and an unrelated yellow card.
    fill(rgba, [[8,84],[62,102],[53,157],[6,144]], p.color);
    fill(rgba, [[418,26],[464,34],[456,77],[419,71]], [222,192,58]);
  }
  if (!p.hidden) {
    const polygon = p.cut ? [[0,0],[0.62,0],[1,0.38],[1,1],[0,1]] : square;
    fill(rgba, polygon.map(project), p.color);
    if (p.grip) {
      fill(rgba, [[-0.22,0.43],[0.12,0.47],[0.19,0.55],[0.13,0.65],[-0.22,0.7]]
        .map(project), [213,159,117]);
    }
  }
  return { rgba, corners: square.map(project) };
}

function run(PaperTracker, spec) {
  const tr = new PaperTracker();
  const errors = [];
  let usable=0, hidden=0, unsafe=0, jumps=0, failedAt=null, rotatedPick=false;
  for (let i=0; i<spec.n; i++) {
    const p=spec.pose(i/(spec.n-1),i);
    const {rgba,corners}=frame(p);
    if (!i || p.pick) {
      tr.pick(rgba,W,H,Math.round(p.x),Math.round(p.y));
      rotatedPick=Boolean(p.pick);
    }
    // A new pick labels the visible top-left corner as corner 0 again.
    if (rotatedPick) corners.push(...corners.splice(0,2));
    const res=tr.update(rgba,W,H,i*DT);
    if (p.hidden || p.ambiguous) {
      hidden++;
      if (res.ok) { unsafe++; failedAt ??= i; }
      continue;
    }
    usable++;
    if (!res.ok) continue;
    if (!Array.isArray(res.corners) || res.corners.length!==4) {
      throw new Error(spec.name+' frame '+i+': missing four corners on ok');
    }
    const worst=Math.max(...corners.map(([x,y],j) =>
      Math.hypot(x-res.corners[j][0],y-res.corners[j][1])));
    if (!Number.isFinite(worst)) throw new Error(spec.name+' frame '+i+': invalid coordinates');
    errors.push(worst);
    if (worst > 0.20*Math.min(p.width,p.height)) { jumps++; failedAt ??= i; }
  }
  errors.sort((a,b)=>a-b);
  const p95=errors[Math.ceil(0.95*errors.length)-1] ?? Infinity;
  const coverage=errors.length/usable;
  const pass=coverage >= (spec.min||0.95) && p95 <= 9 && !jumps && !unsafe;
  const detail=failedAt===null?'':' | first unsafe/jump frame '+failedAt;
  console.log([
    pass?'PASS':'FAIL', spec.name, 'visible '+errors.length+'/'+usable+' ('+(coverage*100).toFixed(1)+'%)',
    'worst-corner P95 '+p95.toFixed(2)+'px', 'jumps '+jumps,
    'unsafe '+unsafe+'/'+hidden
  ].join(' | ')+detail);
  return pass;
}

// Separate regression: a 16px obstruction crosses the entire sheet. The larger
// fragment alone resembles a narrower sheet and used to move the guide by 40px.
function checkSplit(PaperTracker) {
  const tr=new PaperTracker();
  const {rgba,corners}=frame({x:240,y:135,width:160,height:160,angle:0,color:blue});
  const accurate=r=>r.ok && corners.every(([x,y],j) =>
    Math.hypot(x-r.corners[j][0],y-r.corners[j][1])<=9);
  tr.pick(rgba,W,H,240,135);
  const calibrated=accurate(tr.update(rgba,W,H,0));
  fill(rgba,[[280,30],[296,30],[296,240],[280,240]],[210,162,131]);
  let unsafe=0;
  for (let i=1;i<=20;i++) {
    const r=tr.update(rgba,W,H,i*DT);
    if (r.ok && !accurate(r)) unsafe++;
  }
  const pass=calibrated && !unsafe;
  console.log((pass?'PASS':'FAIL')+' | Separate split-sheet regression | calibrated '+calibrated+
    ' | unsafe '+unsafe+'/20 (hidden or all corners within 9px)');
  return pass;
}

// A moving hand covers an additional 4px of the right edge every 50ms.
// Small per-frame changes can accumulate, so compare against the initial shape.
function checkGradualCover(PaperTracker) {
  const tr=new PaperTracker();
  const {rgba}=frame({x:240,y:135,width:160,height:160,angle:0,color:blue});
  tr.pick(rgba,W,H,240,135);
  const base=tr.update(rgba,W,H,0);
  if (!base.ok) {
    console.log('FAIL | Gradual cover | no initial lock');
    return false;
  }
  let firstHidden=0, maxDrift=0, unsafe=0, overLimit=0;
  for (let i=1;i<=16;i++) {
    const edge=320-4*i;
    fill(rgba,[[edge,41],[345,41],[345,234],[edge,234]],[210,162,131]);
    const r=tr.update(rgba,W,H,i*DT);
    if (!r.ok && !firstHidden) firstHidden=i;
    if (Math.abs(Math.log((160-4*i)/160))>0.06) {
      overLimit++;
      if (r.ok) unsafe++;
    }
    if (r.ok && !firstHidden) {
      for (const j of [1,2]) {
        maxDrift=Math.max(maxDrift,Math.abs(r.corners[j][0]-base.corners[j][0]));
      }
    }
  }
  const pass=Boolean(firstHidden) && !unsafe && maxDrift<=9;
  console.log((pass?'PASS':'FAIL')+' | Separate gradual-cover regression | first hidden frame '+
    (firstHidden||'never')+' | peak right-edge drift before hiding '+maxDrift.toFixed(2)+
    'px from calibration | over-limit overlays '+unsafe+'/'+overLimit);
  return pass;
}

if (require.main===module) {
  const {PaperTracker}=require('../tracker.js');
  console.log('Synthetic 480x270 @ 50ms steps. Display >=95% (cut >=90%), worst-corner P95 <=9px,');
  console.log('zero jumps (>20% of short edge), zero overlays during loss or ambiguous return.');
  const results=specs.map(spec=>run(PaperTracker,spec));
  results.push(checkSplit(PaperTracker));
  results.push(checkGradualCover(PaperTracker));
  if (results.some(ok=>!ok)) process.exitCode=1;
}
module.exports={specs,frame,run};
