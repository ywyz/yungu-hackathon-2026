// A fold changes the outline. Estimate the original pose while the sheet is flat,
// suspend the guide during motion, and compare only a stable, visible silhouette.
(function(root){
  'use strict';
  const node=typeof module!=='undefined' && module.exports;
  const Mask=node?require('./fold-mask.js').FoldMask:root.FoldMask;
  const sq=x=>x*x;
  const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
  const turn=a=>Math.atan2(Math.sin(a),Math.cos(a));
  const area=pts=>Math.abs(pts.reduce((s,[x,y],i)=>{
    const b=pts[(i+1)%pts.length];return s+x*b[1]-y*b[0];
  },0))*.5;
  const within=(value,target,ratio)=>Math.abs(value-target)<=target*ratio;
  function template(kind,w,h){
    if(kind==='lr')return {crease:[[.5,0],[.5,1]],target:[[.5,0],[1,0],[1,1],[.5,1]],
      start:[0,.52],end:[1,.52],fraction:.5};
    if(kind==='tb')return {crease:[[0,.5],[1,.5]],target:[[0,.5],[1,.5],[1,1],[0,1]],
      start:[.49,0],end:[.49,1],fraction:.5};
    // A 45-degree corner fold on a non-square sheet leaves a trapezoid.
    const side=Math.min(w,h),u=side/w,v=side/h;
    return {crease:[[u,0],[0,v]],target:[[u,0],[1,0],[1,1],[0,1],[0,v]],
      start:[0,0],end:[u,v],fraction:1-u*v/2};
  }
  function bounds(poly,prior){
    // Test bases parallel to every hull edge. Retain corner identity through rotation.
    let best=null;
    for(let i=0;i<poly.length;i++){
      const a=poly[i],b=poly[(i+1)%poly.length];
      if(distance(a,b)<4)continue;
      const angle=Math.atan2(b[1]-a[1],b[0]-a[0]);
      const delta=angle-prior;
      const theta=angle-Math.round(delta/(Math.PI/2))*(Math.PI/2);
      const c=Math.cos(theta),s=Math.sin(theta);
      let l=Infinity,r=-Infinity,t=Infinity,d=-Infinity;
      for(const [x,y] of poly){
        const u=c*x+s*y,v=c*y-s*x;
        l=Math.min(l,u);r=Math.max(r,u);t=Math.min(t,v);d=Math.max(d,v);
      }
      const w=r-l,h=d-t;
      const cost=w*h*(1+.055*Math.abs(theta-prior));
      if(best&&cost>=best.cost)continue;
      const point=(u,v)=>[c*u-s*v,s*u+c*v];
      best={w,h,theta,cost,center:point((l+r)/2,(t+d)/2),
        corners:[point(l,t),point(r,t),point(r,d),point(l,d)],
        units:poly.map(([x,y])=>[(c*x+s*y-l)/w,(c*y-s*x-t)/h])};
    }
    return best;
  }
  function cornerFit(a,b){
    const nearest=(p,points)=>Math.min(...points.map(q=>distance(p,q)));
    return Math.max(...a.map(p=>nearest(p,b)),...b.map(p=>nearest(p,a)));
  }
  function oriented(poly,rect){
    // For gently tilted flat sheets render the measured four corners, not the enclosing box.
    if(poly.length!==4)return rect.corners;
    const ordered=rect.corners.map(p=>poly.reduce((m,q)=>distance(p,q)<distance(p,m)?q:m));
    return new Set(ordered).size===4?ordered:rect.corners;
  }
  // A straight occluder can leave a perfect half rectangle. On a plain mat,
  // check that the area the fold would uncover actually looks like the mat.
  const rgbAt=(data,w,h,x,y)=>{
    if(x<0||x>=w||y<0||y>=h)return null;
    const k=(Math.floor(y)*w+Math.floor(x))*4;
    return [data[k],data[k+1],data[k+2]];
  };
  const deltaRGB=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1],a[2]-b[2]);
  function sampleMat(data,w,h,rect){
    const [a,b,,d]=rect.corners,samples=[];
    const at=(u,v)=>rgbAt(data,w,h,a[0]+u*(b[0]-a[0])+v*(d[0]-a[0]),a[1]+u*(b[1]-a[1])+v*(d[1]-a[1]));
    for(let i=1;i<16;i++){
      for(const t of [-.1,1.1]){
        samples.push(at(i/16,t),at(t,i/16));
      }
    }
    const valid=samples.filter(Boolean);
    if(valid.length<18)return null;
    const mid=[0,1,2].map(k=>valid.map(p=>p[k]).sort((a,b)=>a-b)[valid.length>>1]);
    return valid.filter(p=>deltaRGB(p,mid)<55).length>valid.length*.7?mid:null;
  }
  function foreignObject(data,w,h,rect,base,kind) {
    if(!base.mat)return false;
    const [a,b,,d]=rect.corners;
    let total=0,foreign=0;
    function test(u,v){
      const rgb=rgbAt(data,w,h,a[0]+u*(b[0]-a[0])+v*(d[0]-a[0]),a[1]+u*(b[1]-a[1])+v*(d[1]-a[1]));
      if(rgb){total++;if(deltaRGB(base.mat,rgb)>105)foreign++;}
    }
    const dx=rect.center[0]-base.center[0],dy=rect.center[1]-base.center[1];
    const sign=e=>dx*(e[0]-a[0])+dy*(e[1]-a[1])>0;
    for(let i=1;i<10;i++)for(let j=1;j<6;j++){
      if(kind==='diag'){
        const s=Math.min(rect.w,rect.h);
        test(s*(i/12)/rect.w,s*(1-i/12)*j/7/rect.h);
      }else if(kind==='lr')test(sign(b)?-j/8:1+j/8,i/10);
      else test(i/10,sign(d)?-j/8:1+j/8);
    }
    return total>10&&foreign/total>.38;
  }
  class FoldTracker {
    constructor(kind='lr'){this.kind=kind;this.reset();}
    reset(){
      this.mask=new Mask();this.color=null;this.base=null;this.theta=0;
      this.stable=null;this.lastTime=null;
    }
    pick(data,w,h,x,y){
      this.reset();
      if(!this.mask.pick(data,w,h,x,y))return false;
      this.color=this.mask.color;
      return true;
    }
    update(data,w,h,now){
      const prior=this.base;
      const hide=(reason='blocked')=>{
        this.stable=null;
        return {state:prior?'uncertain':'search',ok:false,reason,corners:null};
      };
      if(!this.color)return hide('pick');
      if(this.lastTime!==null && (now-this.lastTime>450||now<this.lastTime))this.stable=null;
      this.lastTime=now;
      const m=this.mask.find(data,w,h);
      if(!m||m.poly.length<3||m.clipped)return hide(m?.clipped?'edges':'blocked');
      const rect=bounds(m.poly,this.theta);
      if(!rect || Math.min(rect.w,rect.h)<h*.072)return hide('small');
      const filled=area(m.poly),compact=filled/(rect.w*rect.h);
      const solid=m.area/filled;
      if(!Number.isFinite(solid)||solid<.92||solid>1.12)return hide('blocked');
      const [rw,rh]=[rect.w,rect.h];
      const ratio=rw/rh;
      if(!prior){
        if(compact<.903||solid<.954||m.poly.length>7||Math.min(rw,rh)<h*.19||ratio<.32||ratio>3.12)
          return hide('flat');
        this.base={w:rw,h:rh,ratio,scale:1,center:rect.center,mat:sampleMat(data,w,h,rect)};
        this.theta=rect.theta;
        return {state:'ready',ok:true,corners:oriented(m.poly,rect),fraction:1};
      }
      const swing=Math.abs(turn(rect.theta-this.theta));
      if(swing>.68)return hide('rotation');
      const relativeWidth=rw/prior.w,relativeHeight=rh/prior.h;
      const zoom=Math.sqrt(relativeWidth*relativeHeight);
      const whole=compact>.918 && Math.abs(Math.log(ratio/prior.ratio))<.078 &&
        within(zoom,prior.scale,.165) && zoom>.6 && zoom<1.65;
      if(whole){
        this.theta=rect.theta;this.stable=null;
        prior.scale=prior.scale*.72+zoom*.28;prior.center=rect.center;
        return {state:'ready',ok:true,corners:oriented(m.poly,rect),fraction:1};
      }
      const width=relativeWidth/prior.scale,height=relativeHeight/prior.scale;
      const fraction=filled/(prior.w*prior.h*sq(prior.scale));
      if(width>1.18||height>1.18||fraction<.29||fraction>1.08)return hide('distance');
      if(solid<.957||m.poly.length>7)return hide();
      if(swing<.32)this.theta=rect.theta;
      const target=template(this.kind,prior.w,prior.h);
      const isBox=compact>.936;
      const lr=isBox&&within(width,.5,.11)&&within(height,1,.095);
      const tb=isBox&&within(width,1,.095)&&within(height,.5,.11);
      const diag=within(width,1,.1)&&within(height,1,.1)&&cornerFit(rect.units,target.target)<.12;
      const match=(this.kind==='lr'?lr:this.kind==='tb'?tb:diag)&&within(fraction,target.fraction,.13);
      if(match && foreignObject(data,w,h,rect,prior,this.kind))return hide('covered');
      let reason='shape';
      if(lr&&this.kind!=='lr'||tb&&this.kind!=='tb')reason='axis';
      else if(isBox&&this.kind!=='diag'&&(this.kind==='lr'?width:height)>.56)reason='third';
      if(match)reason='match';
      const status={ok:true,corners:null,outline:m.poly,fraction,reason};
      const s=this.stable;
      // Movement must settle relative to the beginning of this window, not just the previous frame.
      const moved=!s||s.match!==match||distance(rect.center,s.center)>Math.max(3,h*.018)||
        Math.abs(turn(rect.theta-s.theta))>.045 || Math.abs(fraction-s.fraction)>.023 ||
        Math.abs(width-s.width)>.03||Math.abs(height-s.height)>.03;
      if(moved){
        this.stable={since:now,center:rect.center,theta:rect.theta,width,height,match,fraction,n:1};
        return {...status,state:'folding'};
      }
      s.n++;
      if(now-s.since<670||s.n<7)return {...status,state:now-s.since<200?'folding':'checking'};
      if(match)return {...status,state:'matched'};
      // A stationary, plausible fold is comparable. Do not grade arbitrary hands or scraps.
      if((isBox && (within(width,1,.13)||within(height,1,.13))) ||
         (m.poly.length<=5&&compact>.48&&fraction>.4&&fraction<.9&&width>.75&&height>.75))
        return {...status,state:'mismatch'};
      return hide();
    }
  }
  if(node)module.exports={FoldTracker,template};
  else root.FoldVision={FoldTracker,template};
})(typeof window!=='undefined'?window:globalThis);
