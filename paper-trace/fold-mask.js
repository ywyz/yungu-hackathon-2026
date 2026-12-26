// Pixel-only paper segmentation. Geometry and fold decisions live in the caller.
(function (root) {
  'use strict';

  // Each horizontal run contributes at most two possible convex hull vertices.
  function chain(points, x, y) {
    const p = [x + 0.5, y + 0.5];
    while (points.length >= 2) {
      const a = points[points.length - 2], b = points[points.length - 1];
      if ((b[0]-a[0])*(p[1]-a[1]) > (b[1]-a[1])*(p[0]-a[0])) break;
      points.pop();
    }
    points.push(p);
  }

  function outline(left, right, top, bottom, area) {
    const a = [], b = [];
    // Sorted by row then column. Reverse order on the return path.
    for (let y=top; y<=bottom; y++) {
      if (right[y]<left[y]) continue;
      chain(a, left[y], y);
      if (right[y]!==left[y]) chain(a, right[y], y);
    }
    for (let y=bottom; y>=top; y--) {
      if (right[y]<left[y]) continue;
      chain(b, right[y], y);
      if (right[y]!==left[y]) chain(b, left[y], y);
    }
    a.pop();
    b.pop();
    const hull=a.concat(b);
    // Drop small deviations from a straight edge; never force four corners.
    const tolerance=Math.max(1.8, Math.sqrt(area)*0.022);
    while (hull.length>3) {
      let k=0, min=Infinity;
      const n=hull.length;
      for (let i=0;i<n;i++) {
        const p=hull[(i+n-1)%n], q=hull[i], r=hull[(i+1)%n];
        const dx=r[0]-p[0], dy=r[1]-p[1];
        const d=Math.abs(dx*(q[1]-p[1])-dy*(q[0]-p[0]))/(Math.hypot(dx,dy)||1);
        if (d<min) { min=d; k=i; }
      }
      if (min>tolerance) break;
      hull.splice(k,1);
    }
    return hull;
  }

  class FoldMask {
    constructor() {
      this.reset();
    }
    reset() {
      this.color=null;
      this.last=null;
      this.initialArea=0;
      this.failure=null;
      this.preview=null;
      this.support=null;
      this.pale=false;
      this.light=null;
    }
    pick(rgba,w,h,x,y) {
      this.reset();
      x=Math.floor(x);
      y=Math.floor(y);
      if (!(x>=0 && x<w && y>=0 && y<h) || rgba.length!==w*h*4) return false;
      const channels=[[],[],[]];
      for(let j=Math.max(0,y-3); j<=Math.min(h-1,y+3); j++) {
        for(let i=Math.max(0,x-3); i<=Math.min(w-1,x+3); i++) {
          const k=(j*w+i)*4;
          for(let c=0;c<3;c++) channels[c].push(rgba[k+c]);
        }
      }
      const color=channels.map(a=>a.sort((a,b)=>a-b)[a.length>>1]);
      const high=Math.max(...color), chroma=high-Math.min(...color);
      // White balance can turn a light sheet nearly neutral, with one or two
      // clipped channels. Hue is unreliable there, even between adjacent frames.
      this.pale=high>=145 && chroma<high*.15;
      if (high<35 || !this.pale && chroma<Math.max(14,high*0.075)) {
        this.failure=high<35?'dark':'pale';
        return false;
      }
      if (this.w!==w || this.h!==h) {
        this.w=w; this.h=h;
        this.mask=new Uint8Array(w*h);
        this.queue=new Int32Array(w*h);
        this.left=new Int32Array(h);
        this.right=new Int32Array(h);
        this.scratch=null;
      }
      this.color=color;
      this.light=(color[0]+2*color[1]+color[2])/4;
      this.segment(rgba);
      // If the sampled colour also covers most of the border, the background
      // and the paper cannot be reliably separated using that sample.
      let border=0;
      for(let i=0;i<w;i++) border+=this.mask[i]+this.mask[(h-1)*w+i];
      for(let j=1;j<h-1;j++) border+=this.mask[j*w]+this.mask[(j+1)*w-1];
      const seed=y*w+x;
      const reject=!this.mask[seed]?'seed':border>(2*w+2*h-4)*0.48?'background':
        !this.component(seed)?'patch':null;
      if (reject) {
        this.reset();
        this.failure=reject;
        return false;
      }
      this.initialArea=this.last.area;
      return true;
    }

    segment(rgba) {
      const [R,G,B]=this.color, peak=Math.max(R,G,B);
      if(this.pale){
        // The background may also be nearly grey. Follow exposure at the
        // last paper centre and retain a lower bound tied to calibration.
        const initial=(R+2*G+B)/4;
        if(this.last){
          const x=Math.floor(this.last.center[0]),y=Math.floor(this.last.center[1]);
          const values=[];
          for(let j=y-6;j<=y+6;j+=3)for(let i=x-6;i<=x+6;i+=3){
            if(i<0||j<0||i>=this.w||j>=this.h)continue;
            const k=4*(j*this.w+i);
            const r=rgba[k],g=rgba[k+1],b=rgba[k+2];
            if(Math.max(r,g,b)-Math.min(r,g,b)<45 && (R>B+6 || r-b<=12))
              values.push((r+2*g+b)/4);
          }
          const mid=values.sort((a,b)=>a-b)[values.length>>1];
          if(values.length>=13&&mid>=Math.max(110,initial*.50))this.light+=.7*(mid-this.light);
        }
        const low=Math.max(95,initial*.43,this.light-35),high=this.light+35;
        const rg=(R-G)/peak,gb=(G-B)/peak;
        // A nearly neutral, non-clipped sample carries little hue information.
        // Bound the channel differences directly so a similarly bright but
        // slightly tinted background cannot bridge the edge of the sheet.
        const neutral=peak<250 && peak-Math.min(R,G,B)<peak*.06;
        const {mask}=this;
        for(let p=0,j=0;p<mask.length;p++,j+=4){
          const r=rgba[j],g=rgba[j+1],b=rgba[j+2],m=Math.max(r,g,b);
          const light=r+2*g+b;
          if(light<4*low||light>4*high){mask[p]=0;continue;}
          if(neutral){
            const dr=r-R,dg=g-G,db=b-B;
            mask[p]=Math.max(dr,dg,db)-Math.min(dr,dg,db)<13?1:0;
            continue;
          }
          // Allow a neutral highlight. Limit the combined deviation so that
          // warm fingers and most shaded backgrounds stay outside the mask.
          const x=r-g-rg*m,y=g-b-gb*m;
          mask[p]=Math.min(r,g,b)>.80*m &&
            (R>B+6 || r-b<=12) &&
            Math.abs(x)<.09*m+4 && Math.abs(y)<.096*m+4 &&
            Math.abs(x+y)<.142*m+4 ? 1 : 0;
        }
        this.openMask();
        return;
      }
      const X=R-0.5*(G+B), Y=(G-B)*0.8660254;
      const length=Math.hypot(X,Y), u=X/length, v=Y/length;
      const saturation=length/peak;
      const minLight=Math.max(23,peak*0.38);
      const low=saturation*0.45, high=saturation*1.38+0.035;
      const mask=this.mask, width=this.w;
      // Project chroma onto the sampled hue. The relative chroma interval
      // tolerates shading but keeps saturated skin out of pale yellow paper.
      for (let p=0,j=0;p<mask.length;p++,j+=4) {
        let r=rgba[j], g=rgba[j+1], b=rgba[j+2], m=Math.max(r,g,b);
        if (m<minLight) { mask[p]=0; continue; }
        // Pale paper has little hue signal. Average nearby sensor noise only
        // inside similar-colour runs, without spreading the mask over an edge.
        if (saturation<0.5 && p%width!==0 && p%width!==width-1 &&
            Math.abs(r-rgba[j-4])+Math.abs(g-rgba[j-3])+Math.abs(b-rgba[j-2])<58 &&
            Math.abs(r-rgba[j+4])+Math.abs(g-rgba[j+5])+Math.abs(b-rgba[j+6])<58) {
          r=(r+rgba[j-4]+rgba[j+4])/3;
          g=(g+rgba[j-3]+rgba[j+5])/3;
          b=(b+rgba[j-2]+rgba[j+6])/3;
          m=Math.max(r,g,b);
        }
        const x=r-0.5*(g+b), y=(g-b)*0.8660254;
        const d=x*u+y*v;
        mask[p]=d>7 && d>low*m && d<high*m+2 &&
          Math.abs(x*v-y*u)<0.245*d+3 ? 1 : 0;
      }
    }

    // Break narrow bridges to sleeves or background. Truncate the window at
    // image boundaries so a genuinely cropped sheet still touches the frame.
    openMask(){
      const {w,h,mask}=this;
      const step=w+1,r=5;
      const sums=this.scratch??=new Int32Array(step*(h+1));
      for(const erode of [true,false]){
        for(let y=0;y<h;y++){
          let row=0;
          for(let x=0,k=(y+1)*step+1;x<w;x++,k++){
            row+=mask[y*w+x];sums[k]=sums[k-step]+row;
          }
        }
        for(let y=0;y<h;y++){
          const top=Math.max(0,y-r),bottom=Math.min(h,y+r+1),a=top*step,b=bottom*step;
          for(let x=0;x<w;x++){
            const l=Math.max(0,x-r),u=Math.min(w,x+r+1);
            const count=sums[b+u]-sums[a+u]-sums[b+l]+sums[a+l];
            mask[y*w+x]=erode?Number(count===(bottom-top)*(u-l)):Number(count>0);
          }
        }
      }
    }

    component(seed=-1) {
      const {w,h,mask,queue,last,left,right}=this;
      const minimum=seed>=0 ? w*h*0.012 : Math.max(w*h*0.003,this.initialArea*0.07);
      let best=null, bestCost=Infinity;
      for (let start=seed>=0?seed:0;start<mask.length;start++) {
        if (!mask[start]) continue;
        let area=1, sumX=0, sumY=0, x0=w, x1=0, y0=h, y1=0;
        mask[start]=0;
        queue[0]=start;
        for (let j=0;j<area;j++) {
          const p=queue[j], y=(p/w)|0, x=p-y*w;
          sumX+=x; sumY+=y;
          x0=Math.min(x,x0); x1=Math.max(x,x1);
          y0=Math.min(y,y0); y1=Math.max(y,y1);
          if (x && mask[p-1]) { mask[p-1]=0; queue[area++]=p-1; }
          if (x+1<w && mask[p+1]) { mask[p+1]=0; queue[area++]=p+1; }
          if (y && mask[p-w]) { mask[p-w]=0; queue[area++]=p-w; }
          if (y+1<h && mask[p+w]) { mask[p+w]=0; queue[area++]=p+w; }
        }
        if (area<minimum || area>w*h*0.85) {
          if (seed>=0) return null;
          continue;
        }
        const center=[sumX/area+0.5,sumY/area+0.5];
        const clipped=x0===0 || y0===0 || x1===w-1 || y1===h-1;
        // A fold can halve the area and move the centroid in a single step.
        // Rank by proximity rather than requiring the old centre to be inside.
        const cost=last ? Math.hypot(center[0]-last.center[0],center[1]-last.center[1])/
          Math.sqrt(last.area)+0.55*Math.abs(Math.log(area/last.area)) : 0;
        if (cost<bestCost) {
          left.fill(w,y0,y1+1);
          right.fill(-1,y0,y1+1);
          for (let j=0;j<area;j++) {
            const p=queue[j], y=(p/w)|0, x=p-y*w;
            if (x<left[y]) left[y]=x;
            if (x>right[y]) right[y]=x;
          }
          const poly=outline(left,right,y0,y1,area);
          if (poly.length>=3) {
            best={poly,area,center,clipped};
            bestCost=cost;
          }
        }
        if (seed>=0) break;
      }
      if (best) this.last=best;
      return best;
    }

    find(rgba,w,h,preview=false) {
      if (!this.color || w!==this.w || h!==this.h || rgba.length!==w*h*4) return null;
      this.segment(rgba);
      // Flood fill consumes the mask. Retain one working copy for testing
      // whether the middle is clear, shared with the optional debug view.
      this.support??=new Uint8Array(this.mask.length);
      this.support.set(this.mask);
      this.preview=preview?this.support:null;
      return this.component();
    }
    clearMiddle(corners){
      const [a,b,,d]=corners;
      let missing=0;
      for(let i=4;i<=12;i++)for(let j=4;j<=12;j++){
        const x=Math.floor(a[0]+((b[0]-a[0])*i+(d[0]-a[0])*j)/16);
        const y=Math.floor(a[1]+((b[1]-a[1])*i+(d[1]-a[1])*j)/16);
        if(!this.support[y*this.w+x]&&++missing>3)return false;
      }
      return true;
    }
  }
  if (typeof module!=='undefined' && module.exports) module.exports={FoldMask};
  else root.FoldMask=FoldMask;
})(typeof window!=='undefined'?window:globalThis);
