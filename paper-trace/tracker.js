// 只接收原始像素，不依赖相机、渲染器、样片或外部模型。
(function (root) {
  'use strict';
  const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  const cross = (a, b, c) => (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0]);
  const wrap = (a) => Math.atan2(Math.sin(a), Math.cos(a));
  const between = (x, a, b) => Math.max(a, Math.min(x, b));
  const turn = (a, b) => Math.atan2(b[1]-a[1], b[0]-a[0]);
  const move = (arr, k) => arr.slice(k).concat(arr.slice(0,k));

  // 单应矩阵，用于把归一化纸面上的点映射到图像。反函数供拖动剪线使用。
  function project(c, u, v, inverse = false) {
    const [a,b,d,e] = c;
    const dx = a[0]-b[0]+d[0]-e[0], dy = a[1]-b[1]+d[1]-e[1];
    const det = cross(d,b,e);
    const g = (dx*(e[1]-d[1])-dy*(e[0]-d[0])) / det;
    const h = (dy*(b[0]-d[0])-dx*(b[1]-d[1])) / det;
    const A=(1+g)*b[0]-a[0], B=(1+h)*e[0]-a[0];
    const D=(1+g)*b[1]-a[1], E=(1+h)*e[1]-a[1];
    if (inverse) {
      const k = (A-u*g)*(E-v*h)-(B-u*h)*(D-v*g);
      return [((u-a[0])*(E-v*h)-(v-a[1])*(B-u*h))/k,
              ((v-a[1])*(A-u*g)-(u-a[0])*(D-v*g))/k];
    }
    const f = 1+g*u+h*v;
    return [(A*u+B*v+a[0])/f, (D*u+E*v+a[1])/f];
  }

  function addToChain(list,p) {
    while(list.length>=2 && cross(list[list.length-2],list[list.length-1],p)<=0) list.pop();
    list.push(p);
  }
  // 逐行取极值生成凸包。凹进来的手指遮挡不会直接当成纸边。
  function outline(xs, ys, first, last, tol) {
    const left=[],right=[];
    for(let y=first;y<=last;y++) {
      addToChain(right,[ys[y]+.5,y+.5]);
      addToChain(left,[xs[last+first-y]+.5,last+first-y+.5]);
    }
    const hull=right.concat(left);
    // 去掉像素阶梯，保留剪刀切出来的斜边作为额外候选边。
    while(hull.length>4){
      let k=0,best=Infinity;
      const n=hull.length;
      for(let i=0;i<n;i++){
        const a=hull[(i+n-1)%n], b=hull[i], c=hull[(i+1)%n];
        const cost=Math.abs(cross(a,b,c))/(dist(a,c)||1);
        if(cost<best){best=cost;k=i;}
      }
      if(best>tol && n<=14) break;
      hull.splice(k,1);
    }
    return hull;
  }

  function intersect(l,r) {
    const den=l.dx*r.dy-l.dy*r.dx;
    if(den<.58)return null;
    const t=((r.p[0]-l.p[0])*r.dy-(r.p[1]-l.p[1])*r.dx)/den;
    return [l.p[0]+l.dx*t,l.p[1]+l.dy*t];
  }
  function fitQuad(hull, count, prev, w, h){
    // 从多条可见边中选出四条支撑直线，延长相交即可估计被剪去的角。
    const edges=[];
    for(let i=0;i<hull.length;i++){
      const p=hull[i],q=hull[(i+1)%hull.length],len=dist(p,q);
      if(len<Math.max(5,Math.sqrt(count)*.12))continue;
      edges.push({p,dx:(q[0]-p[0])/len,dy:(q[1]-p[1])/len,len});
    }
    let best=null;
    const n=edges.length;
    for(let a=0;a<n-3;a++)for(let b=a+1;b<n-2;b++)
    for(let d=b+1;d<n-1;d++)for(let e=d+1;e<n;e++){
      const lines=[edges[a],edges[b],edges[d],edges[e]];
      const pts=[];
      let orth=0;
      for(let j=0;j<4;j++){
        const l=lines[(j+3)%4],r=lines[j],p=intersect(l,r);
        if(!p || p[0]<-3 || p[0]>w+3 || p[1]<-3 || p[1]>h+3)break;
        pts.push(p);
        orth+=(l.dx*r.dx+l.dy*r.dy)**2;
      }
      if(pts.length!==4 || orth>1.2)continue;
      const area=(cross(pts[0],pts[1],pts[2])+cross(pts[0],pts[2],pts[3]))*.5;
      const fill=count/area;
      if(fill<.53 || fill>1.12)continue;
      const sizes=pts.map((p,i)=>dist(p,pts[(i+1)%4]));
      const support=sizes.map((s,i)=>lines[i].len/s);
      if(Math.min(...support)<.2 || Math.max(...support)>1.1)continue;
      if(Math.min(...sizes)<h*.105 || Math.max(...sizes)>3.4*Math.min(...sizes))continue;
      const taper=Math.abs(Math.log(sizes[0]/sizes[2]))+Math.abs(Math.log(sizes[1]/sizes[3]));
      if(taper>1.05)continue;
      const center=project(pts,.5,.5);
      let cost=orth+.5*taper+.35*(4-support.reduce((m,v)=>m+v,0))+.35*(1-fill);
      // 保留跟踪时的角点身份，不能每帧都把屏幕左上角认作同一个纸角。
      let offset=0, min=Infinity, runnerUp=Infinity;
      for(let i=0;i<4;i++) {
        let delta=0;
        for(let j=0;j<4;j++){
          const index=(i+j)%4;
          const head=turn(pts[index],pts[(index+1)%4]);
          delta+=Math.abs(wrap(head-(prev?prev.angles[j]:j*Math.PI/2)));
        }
        if(delta<min){runnerUp=min;min=delta;offset=i;}
        else if(delta<runnerUp)runnerUp=delta;
      }
      if(prev) {
        const step=dist(center,prev.center)/Math.sqrt(prev.area);
        const growth=Math.abs(Math.log(area/prev.area));
        if(min/4>.59 || runnerUp-min<.65 || step>.46 || growth>.58)continue;
        const change=sizes.reduce((sum,v,i)=>sum+Math.abs(Math.log(v/prev.sizes[(i+4-offset)%4])),0);
        const shape = s => (s[0]+s[2])/(s[1]+s[3]);
        // 手或刀刃将色块分开时，较大的半张也可能是漂亮的四边形。
        // 不接受前后帧明显的单轴收缩，否则剪线会突然跳到遮挡物边缘。
        const aspectChange = Math.abs(Math.log(shape(move(sizes,offset))/shape(prev.sizes)));
        // 累计变化也要检查。逐步遮住整条边时，每一小步都可能足够像纸张运动。
        if(change>1.32 || aspectChange>.09 || Math.abs(Math.log(shape(move(sizes,offset))/prev.aspect))>.06)continue;
        cost+=min*.28+step+growth+change*.65;
      }
      if(!best || cost<best.cost){
        const corners=move(pts,offset);
        const ordered=move(sizes,offset);
        best={corners,area,center,sizes:ordered,cost,fill,
              aspect:prev?prev.aspect:(ordered[0]+ordered[2])/(ordered[1]+ordered[3]),
              angles:corners.map((p,i)=>turn(p,corners[(i+1)%4]))};
      }
    }
    return best;
  }

  class PaperTracker {
    constructor(){ this.reset(); }
    reset(){
      this.color=null;this.prev=null;this.locked=false;this.lastTime=null;this.failures=0;
    }
    pick(rgba,w,h,x,y){
      this.reset();
      this.seed=[between(Math.floor(x),0,w-1),between(Math.floor(y),0,h-1)];
      const channels=[[],[],[]];
      for(let j=Math.max(this.seed[1]-3,0);j<=Math.min(h-1,this.seed[1]+3);j++){
        for(let i=Math.max(this.seed[0]-3,0);i<=Math.min(w-1,this.seed[0]+3);i++){
          const pos=(j*w+i)*4;
          for(let k=0;k<3;k++)channels[k].push(rgba[pos+k]);
        }
      }
      const color=channels.map(c=>c.sort((a,b)=>a-b)[c.length>>1]);
      const mx=Math.max(...color), chroma=mx-Math.min(...color);
      if(chroma<24 || chroma<mx*.16)return false;
      this.color=color;
      this.w=w;this.h=h;
      if(!this.mask || this.mask.length!==w*h){
        this.mask=new Uint8Array(w*h);
        this.queue=new Int32Array(w*h);
      }
      this.left=new Int32Array(h);this.right=new Int32Array(h);
      return true;
    }
    update(rgba,w,h,tMs){
      const fail=(reason)=>({ok:false,reason,corners:null});
      if(!this.color)return fail('pick');
      if(this.locked)return fail('lost');
      if(w!==this.w || h!==this.h || rgba.length!==w*h*4) {
        this.locked=true;return fail('lost');
      }
      if(this.prev && (tMs-this.lastTime>360 || tMs<this.lastTime)){
        this.locked=true;return fail('lost');
      }
      const {mask,queue,left,right,prev}=this;
      const [R,G,B]=this.color;
      const xx=R-(G+B)*.5, yy=(G-B)*.8660254, norm=Math.hypot(xx,yy);
      const U=xx/norm,V=yy/norm,cutoff=between(norm*.24,16,42);
      const sat=between(norm/Math.max(R,G,B)*.43,.125,.28);
      // 色度平面上的夹角比 RGB 距离更能容忍光照造成的明暗变化。
      for(let i=0,j=0;i<mask.length;i++,j+=4){
        const r=rgba[j],g=rgba[j+1],b=rgba[j+2];
        const x=r-(g+b)*.5,y=(g-b)*.8660254,d=x*U+y*V;
        mask[i]=d>cutoff && d>sat*Math.max(r,g,b) && Math.abs(x*V-y*U)<.31*d ? 1 : 0;
      }
      const focus=prev?prev.center:this.seed;
      const minCount=prev?prev.area*.31:w*h*.014;
      let best=null,near=0;
      for(let start=0;start<mask.length;start++){
        if(!mask[start])continue;
        mask[start]=0;
        queue[0]=start;
        let count=1,x0=w,x1=0,y0=h,y1=0,hit=false;
        for(let j=0;j<count;j++){
          const p=queue[j], y=(p/w)|0,x=p-y*w;
          x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y);
          if(!prev && Math.abs(x-focus[0])<=2 && Math.abs(y-focus[1])<=2)hit=true;
          if(x && mask[p-1]){mask[p-1]=0;queue[count++]=p-1;}
          if(x<w-1 && mask[p+1]){mask[p+1]=0;queue[count++]=p+1;}
          if(y && mask[p-w]){mask[p-w]=0;queue[count++]=p-w;}
          if(y<h-1 && mask[p+w]){mask[p+w]=0;queue[count++]=p+w;}
        }
        if(!prev && !hit)continue;
        if(prev && (focus[0]<x0 || focus[0]>x1 || focus[1]<y0 || focus[1]>y1))continue;
        near=Math.max(near,count);
        if(count<minCount || x0<1 || y0<1 || x1>=w-1 || y1>=h-1)continue;
        left.fill(w,y0,y1+1);right.fill(-1,y0,y1+1);
        for(let i=0;i<count;i++){
          const p=queue[i],y=(p/w)|0,x=p-y*w;
          if(x<left[y])left[y]=x;
          if(x>right[y])right[y]=x;
        }
        const hull=outline(left,right,y0,y1,Math.max(1.7,Math.sqrt(count)*.018));
        const candidate=fitQuad(hull,count,prev,w,h);
        if(candidate && (!best || candidate.cost<best.cost))best=candidate;
      }
      if(!best){
        if(!prev)return fail('invalid');
        if(++this.failures>=3 || near<prev.area*.29 || tMs-this.lastTime>160)this.locked=true;
        return fail(this.locked?'lost':'uncertain');
      }
      this.prev=best;this.lastTime=tMs;this.failures=0;
      return {ok:true,corners:best.corners,fill:best.fill};
    }
  }
  const api={PaperTracker,project};
  if(typeof module!=='undefined' && module.exports)module.exports=api;
  else root.PaperVision=api;
})(typeof window!=='undefined'?window:globalThis);
