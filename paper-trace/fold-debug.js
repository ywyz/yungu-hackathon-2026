// Local diagnostic views. Only geometry, timings and state codes enter a report.
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const panel=$('foldDebug'), input=$('debugInput'), mask=$('debugMask');
  const names={pick:'等待取色',ready:'已定位',grip:'部分遮挡 · 估算折线',folding:'折叠中',checking:'正在核对',
    matched:'外形相符',mismatch:'需要调整',uncertain:'暂时无法判断',search:'寻找纸张',invalid:'取色失败'};
  const reasons={dark:'取色点过暗',pale:'颜色过浅或过曝',seed:'取色点与周围颜色不一致',
    background:'相近颜色覆盖大量画面边缘',center:'请将纸面对准白框',steady:'等待稳定纸面',patch:'取色区域过小或过大',missing:'未找到连续纸面',
    edges:'色块接触画面边缘',small:'纸张太小',flat:'未找到完整的展开矩形',rotation:'方向变化过快',
    distance:'尺寸或面积变化过大',orientation:'长短边方向待确认',sparse:'色块有缺口或分割不完整',complex:'轮廓折点过多',
    blocked:'轮廓不可靠',covered:'露出区域与背景不符，请移开手',axis:'折叠轴不符',
    third:'折后边长偏大',shape:'轮廓与目标有差异',match:'轮廓接近目标',lost:'定位已中断'};
  const round=v=>Math.round(v*100)/100;
  const point=p=>p.map(round);
  const label=({state,reason})=>[names[state]||state,reasons[reason]].filter(Boolean).join(' · ');
  let last=-Infinity;
  function clear(){
    for(const canvas of [input,mask])canvas.getContext('2d').clearRect(0,0,canvas.width,canvas.height);
    last=-Infinity;
    $('debugState').textContent='等待画面';
    $('debugNumbers').textContent=$('debugEvents').textContent='';
  }
  panel.addEventListener('toggle',()=>{if(!panel.open)clear();});
  function due(){
    const now=performance.now();
    if(!panel.open || now-last<190)return false;
    last=now;
    return true;
  }
  function geometry(tr,result){
    const {rect,region,base}=tr;
    const corners=result.corners?.map(point)??null;
    const crease=corners?FoldVision.template(tr.kind,base.w,base.h).crease
      .map(uv=>point(PaperVision.project(result.corners,...uv))):null;
    return {
      angleDeg:rect?round(rect.theta*180/Math.PI):null,
      aspect:rect?round(rect.w/rect.h):null,
      initialPx:base?Math.round(base.w*base.h):null,visiblePx:region?.area??0,
      reacquisitions:tr.reacquisitions,
      projectedPx:result.projectedPx??null,
      occlusionPercent:result.occlusionEstimate==null?null:round(100*result.occlusionEstimate),
      outline:region?.poly.map(point)??null,
      fill:rect?round(region.area/(rect.w*rect.h)):null,
      comparison:tr.comparison?Object.fromEntries(Object.entries(tr.comparison)
        .map(([key,value])=>[key,Math.round(value*1000)/1000])):null,
      center:rect?point(rect.center):null,corners,crease
    };
  }
  function render(src,tr,result,stats,measured){
    const {width:w,height:h}=src;
    for(const canvas of [input,mask]){
      if(canvas.width!==w || canvas.height!==h){canvas.width=w;canvas.height=h;}
    }
    input.getContext('2d').drawImage(src,0,0);
    const c=mask.getContext('2d');
    c.clearRect(0,0,w,h);
    const preview=tr.mask.preview;
    if(preview && result.state){
      const image=c.createImageData(w,h);
      for(let i=0;i<preview.length;i++)if(preview[i]){
        const j=i*4;
        image.data[j]=43;image.data[j+1]=156;image.data[j+2]=134;image.data[j+3]=255;
      }
      c.putImageData(image,0,0);
    }
    const g=geometry(tr,result);
    function path(pts,color,closed){
      if(!pts)return;
      c.beginPath();
      pts.forEach(([x,y],i)=>i?c.lineTo(x,y):c.moveTo(x,y));
      if(closed)c.closePath();
      c.strokeStyle=color;c.lineWidth=2;c.stroke();
    }
    path(tr.region?.poly,'#fff',true);
    path(g.crease,'#ffd663',false);
    c.font='bold 16px sans-serif';c.textAlign='center';c.textBaseline='middle';
    g.corners?.forEach(([x,y],i)=>{
      x=Math.min(w-11,Math.max(11,x));y=Math.min(h-11,Math.max(11,y));
      c.beginPath();c.arc(x,y,11,0,2*Math.PI);c.fillStyle='#fff';c.fill();
      c.fillStyle='#183d35';c.fillText(String(i+1),x,y);
    });
    $('debugState').textContent=label({state:result.state||result.reason,reason:result.detail||result.reason});
    $('debugNumbers').textContent=[
      '角度 '+(g.angleDeg??'—')+'° · 宽高比 '+(g.aspect??'—'),
      '初始矩形 '+(g.initialPx??'—')+' · 可见色块 '+g.visiblePx+' px²',
      '预计整纸 '+(g.projectedPx??'—')+' px² · 疑似遮挡 '+(g.occlusionPercent??'—')+'%',
      '视频 '+(measured.videoFps??'—')+' · 识别 '+(measured.updatesPerSecond??'—')+' 帧/秒',
      '本帧 '+(measured.lastMs??'—')+' · P95 '+(measured.p95AlgorithmMs??'—')+' ms · 定位中断 '+stats.breaks+' 次'
    ].join('\n');
    $('debugEvents').textContent=stats.events.slice(-4).map(e=>(e.ms/1000).toFixed(1)+' s  '+label(e)).join('\n');
  }
  window.FoldDebug={due,clear,geometry,render};
})();
