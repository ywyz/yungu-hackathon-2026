(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const {PaperTracker,project}=window.PaperVision;
  const icons={
    fold:'M3 3h18v18H3ZM3 21 14 3M3 3l5.5 9L14 3',
    shield:'M12 2 3.8 5v6c0 5.5 4.3 9 8.2 11 4-2 8.2-5.5 8.2-11V5ZM8 12l3 3 5-6',
    help:'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M9 9a3 3 0 1 1 5 2.3c-1.4 1.1-2 1.5-2 2.7M12 17v.1',
    upload:'M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4M12 16V3M6.5 8.5 12 3l5.5 5.5',
    download:'M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4M12 3v12m-5-5 5 5 5-5',
    camera:'M4 6h3l2-3h6l2 3h3q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V8q0-2 2-2M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
    cut:'M9 6a3.4 3.4 0 1 1-6.8 0A3.4 3.4 0 1 1 9 6M9 18a3.4 3.4 0 1 1-6.8 0A3.4 3.4 0 1 1 9 18M8 8l13 12M8 16 21 4',
    rotate:'M21 5v6h-6M20 10A8.5 8.5 0 1 0 19 17',
    hand:'M8 13V5a1.6 1.6 0 0 1 3.2 0v6-8a1.6 1.6 0 0 1 3.2 0v8-6a1.6 1.6 0 0 1 3.2 0v7-4a1.6 1.6 0 0 1 3.2 0v6a7.7 7.7 0 0 1-14 5L2 12q0-3 2.5-2.2Z',
    full:'M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6',
    play:'M6 4v16l14-8Z',pause:'M6 4h4v16H6ZM14 4h4v16h-4Z',stop:'M5 5h14v14H5Z',
    undo:'M3 4v6h6M3.5 10a9 9 0 1 1 1 7',
    tip:'M9 18h6m-5 3h4M9 15c0-2-4-3-4-7a7 7 0 1 1 14 0c0 4-4 5-4 7Z',
    pick:'M3 21l1-5L16.5 3.5a2.8 2.8 0 1 1 4 4L8 20ZM12 5l7 7',
    x:'M5 5l14 14M5 19 19 5',
    corner:'M12 3l9 9',across:'M3 12h18',diagonal:'M3 21 21 3'
  };
  function icon(id){
    const line=['corner','diagonal','across'].includes(id);
    const fill=['play','pause','stop'].includes(id);
    return '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-width="'+(line?1.5:1.8)+'" fill="'+(fill?'currentColor':'none')+'" stroke-linecap="round" stroke-linejoin="round">'+(line?'<rect x="3" y="3" width="18" height="18" rx="2"/>':'')+'<path '+(line?'stroke-dasharray="2 2.5" stroke="#e86a30" stroke-width="2"':'')+' d="'+icons[id]+'"/></svg>';
  }
  document.querySelectorAll('i[data-icon]').forEach(el=>el.outerHTML=icon(el.dataset.icon));
  const view=$('view'),over=$('overlay'),video=$('media');
  const ctx=view.getContext('2d',{alpha:false,willReadFrequently:true});
  const draw=over.getContext('2d');
  const small=document.createElement('canvas'),scan=small.getContext('2d',{willReadFrequently:true});
  const W=1280,H=720;
  const foldUI=window.FoldUI;
  const debug=window.FoldDebug,history=[];
  let selectionError=null;
  let lastProbe=-Infinity,probe=null,streak=0;
  let folding=true,method='lr',paper='pink',scenario='correct';
  let tr=new FoldVision.FoldTracker(method);
  const templates={corner:[[1,.38],[.62,0]],across:[[1,.5],[0,.5]],diagonal:[[1,1],[0,0]]};
  const scenarios={main:'边转边剪',spin:'转一圈',loss:'遮挡测试'};
  const clamp=(x,min,max)=>Math.min(max,Math.max(min,x));
  let source='demo',scene='main',stream=null,url=null,epoch=0;
  let time=0,total=PaperDemo.duration,playing=false,clock=0,lastFrame=-1,available=false;
  let box,rgba,result,truth,line=templates.corner.map(a=>a.slice()),drag=null,choosing=true,retryPick=false;
  let stats,needsSeek=false,videoCount=-1,waited=0,started=false,statsAt=0;
  function notice(text=''){$('message').textContent=text;$('alert').hidden=!text;}
  $('dismiss').onclick=()=>notice();
  $('help').onclick=()=>$('instructions').showModal();
  $('close').onclick=()=>$('instructions').close();
  function setSize(w,h){
    const k=Math.min(W/w,H/h),rw=Math.round(w*k),rh=Math.round(h*k);
    box={x:Math.floor((W-rw)/2),y:Math.floor((H-rh)/2),w:rw,h:rh};
    small.height=270;small.width=Math.round(270*rw/rh);
    $('res').textContent=small.width+' × '+small.height;
    $('dimensions').textContent=w+' × '+h+' · 本机处理';
    ctx.fillStyle='#1b2423';ctx.fillRect(0,0,W,H);
  }
  const mapPoint=p=>[box.x+box.w*p[0]/small.width,box.y+box.h*p[1]/small.height];
  function resetStats(){
    foldUI.clearVerdict();
    stats={frames:0,shown:0,breaks:0,attempts:0,elapsed:0,intervals:0,previous:null,priorOK:false,
      timings:new Map(),timedFrames:0,totalMs:0,lastMs:null,errors:[],jump:0};
    stats.events=[];stats.samples=[];stats.reasons={};stats.eventCount=0;
    stats.probes={};
    stats.startTime=null;stats.lastSample=-Infinity;stats.camera=null;stats.folding=folding;
    stats.fold={kind:method,outcome:'search',framesByState:{},checks:[],checkCount:0,fraction:null,unknowns:0};
    started=false;refreshStats();
  }
  function percentile(list,p){
    if(!list.length)return null;
    const data=list.slice().sort((a,b)=>a-b);
    return +data[Math.ceil(data.length*p)-1].toFixed(2);
  }
  // Report P95 over the whole session without retaining and resorting one
  // duration per video frame. Bucket at the same precision as the export.
  function timingP95(s){
    let remaining=Math.ceil(s.timedFrames*.95);
    for(const ms of [...s.timings.keys()].sort((a,b)=>a-b)){
      remaining-=s.timings.get(ms);
      if(remaining<=0)return ms;
    }
    return null;
  }
  function metrics(){
    const s=stats;
    return {
      videoFps:s.camera?.videoFps??null,lastMs:s.lastMs,
      processed:s.frames,drawn:s.shown,visiblePercent:s.frames?+(100*s.shown/s.frames).toFixed(1):null,
      updatesPerSecond:s.elapsed>0?+(s.intervals/s.elapsed).toFixed(1):null,
      meanAlgorithmMs:s.timedFrames?+(s.totalMs/s.timedFrames).toFixed(2):null,
      p95AlgorithmMs:timingP95(s),breaks:s.breaks,calibrations:s.attempts,
      demoCornerP95px:percentile(s.errors,.95),demoComparedFrames:s.errors.length,
      demoLargeErrorFrames:s.errors.length?s.jump:null
    };
  }
  function refreshStats(){
    const m=metrics(), measured=!!m.processed;
    $('fps').textContent=m.updatesPerSecond??'—';
    $('speed').textContent=m.meanAlgorithmMs??'—';
    $('rate').textContent=m.visiblePercent??'—';
    $('losses').textContent=measured?m.breaks:'—';
    $('save').disabled=!measured&&!(folding&&sawInput());
    $('quality').textContent=!measured?(source==='demo'?'播放样片，查看逐帧识别结果。':'点选纸面后开始统计。'):
      (source==='demo'&&m.demoComparedFrames?'样片纸角误差 P95 为 '+m.demoCornerP95px+' px · 已测 '+m.processed+' 帧':'已测 '+m.processed+' 帧 · 显示占比不代表跟随准确率');
    if(folding){
      const f=stats.fold;
      $('rate').textContent=f.fraction==null?'—':Math.round(f.fraction*100);
      $('losses').textContent=measured?f.unknowns:'—';
      if(measured)$('quality').textContent='已测 '+m.processed+' 帧 · '+(f.checks.length?'最近一次核对'+(f.checks.at(-1).state==='matched'?'外形相符':'需要调整'):'等待纸张放平后核对');
      if(f.occlusionPercent!=null)$('quality').textContent='已测 '+m.processed+' 帧 · 预计整纸 '+f.projectedPx+' px² · 疑似遮挡约 '+Math.round(f.occlusionPercent)+'%';
    }
    statsAt=performance.now();
  }
  function sawInput(){return stats.camera?.frames>0||stats.events.some(e=>e.state==='invalid')||stats.frames>0;}
  function reportData(){
    const report={test:'纸上奇遇 · 剪线跟随',input:source==='demo'?'合成片段 · '+scenarios[scene]:source==='file'?'本地视频':'摄像头',
      date:new Date().toISOString(),resolution:[small.width,small.height],line,metrics:metrics(),
      notes:'识别耗时仅计算像素分割与四边形追踪。显示占比不等于跟随准确率。仅样片首次标定后连续追踪的帧对照四角真值，按每帧最大纸角距离统计分析像素误差，超过短边 20% 计为大误差。实拍须人工核对跳角。'};
    if(folding){
      report.test='纸上奇遇 · 折纸外形验证';
      if(source==='demo')report.input='合成片段 · '+(paper==='pink'?'粉红纸':'米黄纸')+' · '+$('scenario').selectedOptions[0].text;
      report.fold=stats.fold;
      delete report.line;
      for(const k of ['demoCornerP95px','demoComparedFrames','demoLargeErrorFrames','visiblePercent','drawn'])delete report.metrics[k];
      report.diagnostics={camera:stats.camera,events:stats.events,eventCount:stats.eventCount,
        framesByReason:stats.reasons,autoPickByReason:stats.probes,samples:stats.samples};
      report.notes='fraction 是可见纸面相对估计整纸的面积比例。仅在可估算展开纸面时给出 occlusionPercent，阴影与分割误差也会使其增大。checks 是稳定状态变化，不代表试验次数或准确率。unknowns 为无法判断事件数。识别耗时不含相机与绘制。';
    }
    return report;
  }
  function archive(){
    if(source!=='camera'||!stats.folding||!sawInput()||stats.archived)return;
    stats.archived=true;
    history.push(reportData());
    if(history.length>20)history.shift();
    $('history').hidden=false;
    $('history').textContent='导出最近 '+history.length+' 轮已结束的相机测试（仅数值）';
  }
  function download(report){
    const href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}));
    const a=document.createElement('a');a.href=href;a.download='paper-trace-'+source+'-'+Date.now()+'.json';a.click();
    setTimeout(()=>URL.revokeObjectURL(href),2000);
  };
  $('save').onclick=()=>download(reportData());
  $('history').onclick=()=>download(history);
  function trace(state,reason){
    const s=stats;
    s.startTime??=time;
    const ms=Math.round((time-s.startTime)*1000);
    const prev=s.events.at(-1);
    if(prev?.state!==state||prev?.reason!==reason){
      s.eventCount++;
      s.events.push({ms,frame:s.frames,state,reason});
      if(s.events.length>500)s.events.shift();
    }
    if(result?.state && ms-s.lastSample>=200){
      s.samples.push({ms,frame:s.frames,state,reason,...debug.geometry(tr,result)});
      if(s.samples.length>1500)s.samples.shift();
      s.lastSample=ms;
    }
  }
  function record(cost){
    const s=stats;
    if(!started)return;
    s.frames++;
    if(folding){
      const f=s.fold,state=result.state||'search';
      f.framesByState[state]=(f.framesByState[state]||0)+1;
      if(result.reason)s.reasons[result.reason]=(s.reasons[result.reason]||0)+1;
      trace(state,result.reason);
      if(state!==f.outcome){
        if(state==='uncertain')f.unknowns++;
        if(state==='matched'||state==='mismatch'){
          f.checkCount++;
          f.checks.push({state,reason:result.reason,frame:s.frames});
          if(f.checks.length>500)f.checks.shift();
        }
      }
      f.outcome=state;f.fraction=result.fraction==null?null:+result.fraction.toFixed(3);
      f.occlusionPercent=result.occlusionEstimate==null?null:+(100*result.occlusionEstimate).toFixed(1);
      f.projectedPx=result.projectedPx??null;
    }
    if(s.previous!==null&&time>s.previous){s.elapsed+=time-s.previous;s.intervals++;}
    s.previous=time;
    if(cost!==null){
      s.timedFrames++;s.totalMs+=cost;s.lastMs=+cost.toFixed(2);
      s.timings.set(s.lastMs,(s.timings.get(s.lastMs)||0)+1);
    }
    if(!result.ok && s.priorOK)s.breaks++;
    s.priorOK=result.ok;
    if(result.ok){
      s.shown++;
      if(truth && truth.visible && s.attempts===1 && source==='demo' && s.fromStart){
        // 合成真值在算法返回之后才参与评分，绝不用于绘制剪线或纠正方向。
        const expected=truth.corners.map(p=>p.map(n=>n*small.width/W));
        const max=Math.max(...expected.map(([x,y],i)=>Math.hypot(x-result.corners[i][0],y-result.corners[i][1])));
        s.errors.push(max);
        const short=Math.min(...expected.map(([x,y],i)=>Math.hypot(x-expected[(i+1)%4][0],y-expected[(i+1)%4][1])));
        if(max>short*.2)s.jump++;
      }
    }
    if(performance.now()-statsAt>350)refreshStats();
  }
  const hints={
    main:'橙点是起点，白点是终点。拖动端点可调节剪线，播放后观察它是否跟住纸角。',
    spin:'观察纸张转过半圈、再转回起点后，剪线有没有跳到另一个纸角。',
    loss:'纸张被完全遮住时应隐藏剪线。重新出现后，需要点选纸面并确认方向。'
  };
  function feedback(reason){
    if(folding){foldUI.show(tr,result,reason,source);return;}
    const ok=!!result?.ok;
    if($('status').dataset.mode===(ok?'ok':reason))return;
    $('status').dataset.mode=ok?'ok':reason;
    $('status').className=ok?'ok':'';
    const labels={pick:'等待取色',invalid:'未识别纸张',lost:'定位中断',uncertain:'暂时遮挡',pending:'正在载入',delay:'等待画面'};
    $('status').textContent=ok?'纸张已定位':labels[reason]||'等待取色';
    const prompts={pick:'请正放彩纸，点击纸面中间取色',invalid:'请选对比鲜明的纯色纸，整张入镜后再点一次',
      lost:'剪线已隐藏 · 正放彩纸，点击纸面重新确认方向',uncertain:'暂时看不清纸边',pending:'正在等待画面…',delay:'画面已停滞，剪线暂时隐藏'};
    $('prompt').hidden=ok;
    $('prompt').textContent=ok?'':prompts[reason]||'';
    $('tip').textContent=source==='demo'?hints[scene]:'橙点是起点，白点是终点。拖动端点可微调，若跟错角请停下并重新取色。';
    over.style.cursor=ok?'default':'crosshair';
  }
  function swatch(){
    const hex=tr.color?'#'+tr.color.map(x=>x.toString(16).padStart(2,'0')).join('').toUpperCase():'';
    $('swatch').style.background=hex||'';
    $('color').textContent=hex||'未取色';
  }
  function pen(a,b,color,width,dash=[]){
    draw.beginPath();draw.moveTo(...a);draw.lineTo(...b);
    draw.lineWidth=width;draw.strokeStyle=color;draw.setLineDash(dash);draw.stroke();
  }
  function circle([x,y],r,fill,border,k){
    draw.beginPath();draw.arc(x,y,r,0,2*Math.PI);draw.fillStyle=fill;draw.fill();
    draw.setLineDash([]);draw.lineWidth=2*k;draw.strokeStyle=border;draw.stroke();
  }
  const endpoints=()=>line.map(p=>mapPoint(project(result.corners,...p)));
  function overlay(){
    draw.clearRect(0,0,W,H);
    if(!result?.ok)return;
    const k=clamp(W/(over.clientWidth||800),.9,2.75);
    draw.lineCap='round';draw.lineJoin='round';
    if(folding){foldUI.render(draw,k,mapPoint,tr,result,$('outline').checked,time);return;}
    if($('outline').checked){
      const pts=result.corners.map(mapPoint);
      for(let i=0;i<4;i++){
        const a=pts[i],b=pts[(i+1)%4];
        pen(a,b,'rgba(16,54,50,.40)',2*k);
        pen(a,b,'rgba(255,255,255,.9)',1.35*k,[3*k,5*k]);
        for(const c of [a,b]){
          const other=c===a?b:a;
          const f=Math.min(.13,14*k/Math.hypot(a[0]-b[0],a[1]-b[1]));
          pen(c,[c[0]+(other[0]-c[0])*f,c[1]+(other[1]-c[1])*f],'#fff',2.5*k);
        }
      }
    }
    const [a,b]=endpoints();
    draw.shadowColor='rgba(62,34,11,.25)';draw.shadowBlur=3*k;
    pen(a,b,'#fff',5.5*k);draw.shadowBlur=0;
    pen(a,b,'#ff632c',3.6*k,[8*k,7*k]);
    circle(a,6*k,'#ff6228','#fff',k);circle(b,6*k,'#fff','#f5682c',k);
  }
  function analyze(isFrame){
    let cost=null;
    if(isFrame&&choosing&&autoEnabled()&&autoPick())return;
    const inspect=folding&&debug.due();
    if(choosing)result={ok:false,reason:retryPick?'invalid':'pick',detail:selectionError};
    else if(tr.locked)result={ok:false,reason:'lost'};
    else{
      const start=performance.now();
      result=tr.update(rgba,small.width,small.height,time*1000,inspect);
      cost=performance.now()-start;
      if(!result.ok&&!(folding?tr.base:tr.prev)){
        choosing=true;retryPick=true;result.detail=selectionError=result.reason;result.reason='invalid';
      }
    }
    if(!result.ok)drag=null;
    if(isFrame)record(cost);
    feedback(result.reason);overlay();
    if(choosing&&autoEnabled()){
      const help={edges:'四角都要入镜',small:'纸面稍靠近镜头',center:'对准白框',dark:'移到亮一些的地方',
        pale:'纸面太暗或颜色太浅',sparse:'露出更多纸面',flat:'展开纸张，朝向镜头',steady:'稳住一秒'};
      $('prompt').textContent=(help[selectionError]||'展开纸张，对准白框停一秒')+' · 也可以点击纸面取色';
    }
    if(inspect)debug.render(small,tr,result,stats,metrics());
  }
  function autoEnabled(){
    return folding&&source==='camera'&&$('autoPick').checked;
  }
  function resetProbe(){
    lastProbe=-Infinity;probe=null;streak=0;
    $('aim').hidden=!(autoEnabled()&&choosing&&available);
  }
  $('autoPick').onchange=()=>{
    resetProbe();
    if(!autoEnabled()&&choosing&&source==='camera')$('prompt').textContent='展开整张纸，点击纸面取色。';
  };
  function autoPick(){
    if(time-lastProbe<.18)return false;
    lastProbe=time;
    const next=new FoldVision.FoldTracker(method),w=small.width,h=small.height;
    const ok=next.pick(rgba,w,h,w/2,h/2);
    const r=ok?next.update(rgba,w,h,time*1000):null;
    const m=next.region;
    function probeReason(key){
      selectionError=key;
      stats.probes[key]=(stats.probes[key]||0)+1;
    }
    if(!r?.ok||m.area<w*h*.055||Math.max(...next.color)<125||
        Math.abs(m.center[0]-w/2)>w*.16||Math.abs(m.center[1]-h/2)>h*.17){
      streak=0;probe=null;
      probeReason(next.mask.failure||r?.reason||(m&&m.area<w*h*.055?'small':'center'));
      return false;
    }
    const stable=probe&&Math.abs(m.area/probe.region.area-1)<.12&&
      Math.hypot(m.center[0]-probe.region.center[0],m.center[1]-probe.region.center[1])<h*.06&&
      Math.abs(next.color[1]-probe.color[1])<18;
    streak=stable?streak+1:1;
    probe=next;
    if(streak<5){probeReason('steady');return false;}
    probeReason('picked');
    pick(W/2,H/2);
    return !choosing;
  }
  function pick(x,y,initial=false){
    if(!available||!rgba)return;
    const px=(x-box.x)/box.w,py=(y-box.y)/box.h;
    if(px<0||px>1||py<0||py>1)return;
    selectionError=null;
    choosing=!tr.pick(rgba,small.width,small.height,px*small.width,py*small.height);
    retryPick=choosing;
    swatch();
    if(choosing){
      if(folding){selectionError=tr.mask.failure;trace('invalid',selectionError);}
      result={ok:false,reason:'invalid',detail:selectionError};feedback('invalid');overlay();refreshStats();return;
    }
    analyze(false);
    if(result.ok){
      resetProbe();
      if(folding){foldUI.preview(method,tr.base,tr.color);trace(result.state,result.reason);}
      stats.attempts++;stats.previous=null;started=true;
      if(initial)stats.fromStart=true;
    }else if(folding)trace('invalid',selectionError);
    refreshStats();
  }
  function clearSelection(){
    debug.clear();selectionError=null;
    choosing=true;retryPick=false;drag=null;tr.reset();swatch();result=null;overlay();feedback('pick');
    resetProbe();
    if(folding){started=false;if(stats)stats.priorOK=false;foldUI.preview(method,null,null);}
  }
  $('select').onclick=clearSelection;
  function paint(initial=false,count=true){
    if(source==='demo'&&folding){truth=null;FoldDemo.draw(ctx,W,H,time,method,paper,scenario);}
    else if(source==='demo')truth=PaperDemo.draw(ctx,W,H,time,scene);
    else{
      if(video.readyState<2||!video.videoWidth)return;
      truth=null;
      // Mirror the input before analysis. Pointer, crease and arrow all remain
      // in display coordinates, including asymmetric diagonal folds.
      if(folding&&source==='camera'&&$('mirror').checked){
        ctx.save();ctx.translate(2*box.x+box.w,0);ctx.scale(-1,1);
        ctx.drawImage(video,box.x,box.y,box.w,box.h);
        ctx.restore();
      }else ctx.drawImage(video,box.x,box.y,box.w,box.h);
    }
    if(!available){available=true;resetProbe();}
    $('select').disabled=false;
    scan.drawImage(view,box.x,box.y,box.w,box.h,0,0,small.width,small.height);
    rgba=scan.getImageData(0,0,small.width,small.height).data;
    if(initial)pick(W/2,H/2,true);
    else analyze(count);
    syncTime();
  }
  function point(ev){
    const rect=over.getBoundingClientRect();
    return [(ev.clientX-rect.x)*W/rect.width,(ev.clientY-rect.y)*H/rect.height];
  }
  function nearEnd(p){
    if(!result?.ok)return -1;
    const d=endpoints().map(([x,y])=>Math.hypot(p[0]-x,p[1]-y)*over.clientWidth/W);
    return Math.min(...d)<24?Number(d[1]<d[0]):-1;
  }
  over.onpointerdown=e=>{
    if(e.button!==0||!available||drag||needsSeek)return;
    const p=point(e);
    if(choosing||tr.locked){pick(...p);return;}
    if(folding)return;
    const i=nearEnd(p);
    if(i<0)return;
    drag={i,id:e.pointerId};over.setPointerCapture(e.pointerId);
  };
  over.onpointermove=e=>{
    if(folding||!result?.ok)return;
    const p=point(e);
    if(!drag){over.style.cursor=nearEnd(p)>=0?'grab':'default';return;}
    if(e.pointerId!==drag.id)return;
    const uv=project(result.corners,(p[0]-box.x)*small.width/box.w,(p[1]-box.y)*small.height/box.h,true)
      .map(x=>clamp(x,0,1));
    const other=line[1-drag.i];
    if(Math.hypot(uv[0]-other[0],uv[1]-other[1])<.1)return;
    line[drag.i]=uv;markPattern('');overlay();
  };
  over.onlostpointercapture=()=>{drag=null;};
  function markPattern(key){
    document.querySelectorAll('[data-path]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.path===key)));
  }
  function choosePattern(key){
    line=templates[key].map(p=>p.slice());markPattern(key);overlay();
  }
  document.querySelectorAll('[data-path]').forEach(b=>b.onclick=()=>choosePattern(b.dataset.path));
  $('turn').onclick=()=>{line=line.map(([u,v])=>[1-v,u]);overlay();};
  $('outline').onchange=overlay;
  new ResizeObserver(overlay).observe(over);

  // Source changes invalidate pending camera permissions and callbacks.
  function endInput(){
    archive();
    epoch++;playing=false;available=false;rgba=null;needsSeek=false;lastFrame=-1;videoCount=-1;
    $('select').disabled=true;
    video.onloadeddata=video.onended=video.onerror=video.onseeked=video.onresize=null;
    if(stream)for(const track of stream.getTracks()){track.onended=null;track.stop();}
    stream=null;
    video.pause();video.srcObject=null;video.removeAttribute('src');video.load();
    if(url)URL.revokeObjectURL(url);
    url=null;
    clearSelection();resetStats();notice();
    $('camera').disabled=false;
  }
  const fmt=t=>Math.floor(t/60).toString().padStart(2,'0')+':'+Math.floor(t%60).toString().padStart(2,'0');
  function syncTime(){
    $('time').textContent=fmt(time);
    $('duration').textContent=fmt(total);
    $('seek').max=total||1;$('seek').value=time;
    $('seek').style.setProperty('--progress',(total?100*time/total:0)+'%');
  }
  function buttons(){
    const cam=source==='camera'||source==='stopped';
    $('camera').innerHTML=source==='camera'?icon('stop')+'关闭摄像头':icon('camera')+'开启摄像头';
    $('sources').hidden=source!=='demo'||folding;$('liveSource').hidden=source==='demo';
    $('foldSources').hidden=source!=='demo'||!folding;
    $('sourceLabel').textContent=source==='demo'?'合成样片':cam?'实时画面':'本地视频';
    $('inputName').textContent=cam?'摄像头输入':'本地视频';
    $('stop').hidden=source==='stopped';
    if(source==='stopped'){
      $('inputName').textContent='摄像头已关闭';
      $('sourceLabel').textContent='本次实测结束';
      $('dimensions').textContent='摄像头已释放 · 可导出本次数据';
    }
    $('cameraInfo').hidden=!cam;
    $('mirrorRow').hidden=!folding||source!=='camera';
    for(const id of ['play','again','time','duration','seek'])$(id).hidden=cam;
    $('play').innerHTML=icon(playing?'pause':'play');
    $('play').setAttribute('aria-label',playing?'暂停':time>=total?'重播':'播放');
    $('play').title=$('play').getAttribute('aria-label');
    $('seek').disabled=source==='file'&&!Number.isFinite(video.duration);
    document.querySelectorAll('[data-scene]').forEach(el=>el.setAttribute('aria-pressed',String(el.dataset.scene===scene)));
    syncTime();
  }
  function pause(){
    playing=false;
    if(source==='file')video.pause();
    stats.previous=null;buttons();refreshStats();
  }
  function resume(){
    if(source==='camera'||!available)return;
    if(time>=total-.01){restart(true);return;}
    if(source==='file')video.play().catch(()=>{if(source==='file'){pause();notice('无法播放此视频，请换用浏览器支持的格式。');}});
    playing=true;clock=performance.now()-time*1000;lastFrame=-1;buttons();
  }
  function demo(key,run=false){
    endInput();source='demo';scene=key;total=folding?FoldDemo.duration:PaperDemo.duration;time=0;setSize(W,H);
    choosePattern('corner');paint(true,false);buttons();
    if(run)resume();
  }
  function restart(run){
    if(source==='demo'){
      pause();resetStats();time=0;paint(true,false);buttons();if(run)resume();
    }else if(source==='file'){seekTo(0);}
  }
  function seekTo(t){
    pause();time=t;resetStats();clearSelection();
    if(source==='file'){needsSeek=true;video.currentTime=t;feedback('pending');}
    else if(folding){
      time=0;paint(true,false);time=t;paint(false,false);
    }
    else{
      // 合成片段允许跳转，但只按当前帧取色，不利用轨迹真值恢复方位。
      paint(t===0,false);
    }
    syncTime();
  }
  $('seek').oninput=e=>seekTo(+e.target.value);
  $('play').onclick=()=>playing?pause():resume();
  $('again').onclick=()=>restart(false);
  function stopCamera(){
    if(source!=='camera')return;
    foldUI.clearVerdict();
    if(!available){demo('main');return;}
    archive();debug.clear();
    epoch++;playing=false;available=false;rgba=null;drag=null;result=null;
    video.onresize=null;
    for(const track of stream.getTracks()){track.onended=null;track.stop();}
    stream=null;video.pause();video.srcObject=null;
    source='stopped';tr.reset();resetProbe();scan.clearRect(0,0,small.width,small.height);
    ctx.fillStyle='#213b37';ctx.fillRect(0,0,W,H);overlay();
    $('select').disabled=true;$('status').className='';$('status').dataset.mode='stopped';
    $('status').textContent='已关闭';$('prompt').hidden=false;
    $('prompt').textContent=stats.archived?'画面已清除，数值记录保留在本页的折纸调试中':stats.frames?'已清除画面，检测数据保留至下一次测试':'已清除画面';
    $('tip').textContent='可以导出本次检测数据，或重新开启摄像头开始下一次验证。';
    buttons();refreshStats();
  }
  $('back').onclick=()=>demo('main');
  $('stop').onclick=stopCamera;
  document.querySelectorAll('[data-scene]').forEach(b=>b.onclick=()=>demo(b.dataset.scene,true));
  function pending(kind){
    endInput();source=kind;time=0;total=0;
    ctx.fillStyle='#243a36';ctx.fillRect(0,0,W,H);feedback('pending');buttons();
  }
  function fail(text){demo('main');notice(text);}
  function loaded(){
    if(!video.videoWidth||!video.videoHeight)return;
    if(source==='camera'&&stream){
      const {width,height,frameRate}=stream.getVideoTracks()[0].getSettings();
      stats.camera={width,height,frameRate,mirrored:folding&&$('mirror').checked,frames:0,seconds:0,videoFps:null};
      stats.firstVideo=null;
    }
    setSize(video.videoWidth,video.videoHeight);clearSelection();
    if(source==='file')total=Number.isFinite(video.duration)?video.duration:Math.max(time,1);
    paint(false,false);buttons();
  }
  // Browser-scoped identifiers stay in memory and are never part of a report.
  const cameraSelect=$('cameraSelect');
  $('mirror').onchange=()=>{
    if(source!=='camera'||!folding||!available)return;
    archive();resetStats();loaded();
  };
  let cameras=[];
  async function listCameras(){
    if(!navigator.mediaDevices?.enumerateDevices)return;
    try{
      const devices=await navigator.mediaDevices.enumerateDevices();
      const selected=stream?.getVideoTracks()[0]?.getSettings().deviceId||cameras[cameraSelect.selectedIndex]?.deviceId;
      cameras=devices.filter(d=>d.kind==='videoinput'&&d.label&&d.deviceId);
      cameraSelect.replaceChildren(...cameras.map((d,i)=>new Option(d.label,String(i))));
      const previous=cameras.findIndex(d=>d.deviceId===selected);
      if(previous>=0)cameraSelect.selectedIndex=previous;
      cameraSelect.hidden=cameras.length<2;
    }catch{cameraSelect.hidden=true;cameras=[];}
  }
  listCameras();
  navigator.mediaDevices?.addEventListener?.('devicechange',listCameras);
  cameraSelect.onchange=()=>{
    if(source==='camera'){stopCamera();$('camera').click();}
  };
  $('camera').onclick=async()=>{
    if(source==='camera'){stopCamera();return;}
    if(!navigator.mediaDevices?.getUserMedia){
      notice('当前页面无法使用摄像头。请用 Chrome 或 Edge 直接打开本地文件，或通过 HTTPS / localhost 访问。');return;
    }
    pending('camera');const current=epoch;
    try{
      const device=cameras[cameraSelect.selectedIndex];
      const constraints={width:{ideal:1280},height:{ideal:720},frameRate:{ideal:30,max:30}};
      if(device&&!cameraSelect.hidden)constraints.deviceId={exact:device.deviceId};
      const feed=await navigator.mediaDevices.getUserMedia({video:constraints,audio:false});
      if(current!==epoch){feed.getTracks().forEach(t=>t.stop());return;}
      stream=feed;video.srcObject=feed;listCameras();
      feed.getVideoTracks()[0].onended=()=>{if(current===epoch){stopCamera();notice('摄像头已断开，请检查连接后重试。');}};
      await video.play();
      if(current!==epoch)return;
      loaded();playing=true;waited=performance.now();
      video.onresize=()=>{if(video.videoWidth&&current===epoch)loaded();};
    }catch(err){
      if(current!==epoch)return;
      const errors={NotAllowedError:'未获得摄像头权限，请在浏览器中允许访问后重试。',NotFoundError:'没有找到摄像头。接好摄像头后重试，或导入本地视频。',NotReadableError:'摄像头可能正被其他应用占用，请先释放设备后重试。'};
      listCameras();
      fail(errors[err.name]||'无法开启摄像头，请检查设备或改用本地视频。');
    }
  };
  $('import').onclick=()=>$('file').click();
  $('file').onchange=()=>{
    const f=$('file').files[0];$('file').value='';if(!f)return;
    pending('file');const current=epoch;
    video.onerror=()=>{if(epoch===current)fail('无法读取视频。请尝试 H.264 编码的 MP4 或 WebM 文件。');};
    video.onloadeddata=()=>{if(epoch===current)loaded();};
    video.onseeked=()=>{if(epoch===current){needsSeek=false;time=video.currentTime;paint(false,false);}};
    video.onended=()=>{if(epoch===current){time=video.currentTime;total=time;pause();}};
    url=URL.createObjectURL(f);video.src=url;
  };
  function tick(now){
    requestAnimationFrame(tick);
    if(!playing||needsSeek||document.hidden||!available)return;
    if(lastFrame!==-1 && now-lastFrame<31)return;
    if(source==='demo'){
      time=Math.min(total,(now-clock)/1000);time=Math.max(0,time);
    }else{
      const count=video.getVideoPlaybackQuality?.().totalVideoFrames;
      if(video.readyState<2 || (count?count===videoCount:video.currentTime===time)){
        if(source==='camera'&&now-waited>400&&result?.ok){
          tr.locked=true;result=null;feedback('delay');overlay();
        }
        return;
      }
      videoCount=count;waited=now;
      if(source==='camera'&&stats.camera&&count){
        const c=stats.camera;
        const first=stats.firstVideo??={count,now};
        c.frames=count-first.count+1;
        c.seconds=+((now-first.now)/1000).toFixed(3);
        if(c.seconds>=1)c.videoFps=+((c.frames-1)/c.seconds).toFixed(1);
        if(!started&&now-statsAt>350)refreshStats();
      }
      time=source==='camera'?now/1000:video.currentTime;
      if(source==='file'&&!Number.isFinite(video.duration))total=time+1;
    }
    lastFrame=now;paint();
    if(source==='demo'&&time>=total)pause();
  }
  document.addEventListener('visibilitychange',()=>{
    if(document.hidden && source==='camera'){stopCamera();notice('切换到后台后已关闭摄像头。');}
    else if(document.hidden&&playing)pause();
  });
  window.addEventListener('pagehide',()=>{if(source==='camera')stopCamera();});
  $('full').onclick=async()=>{try{await $('stage').requestFullscreen();}catch{notice('当前浏览器不支持全屏。');}};
  $('exit').onclick=()=>document.exitFullscreen();
  document.onfullscreenchange=()=>{$('exit').hidden=!document.fullscreenElement;};
  function switchMode(useFold){
    archive();
    foldUI.speechOff();
    folding=useFold;
    tr=folding?new FoldVision.FoldTracker(method):new PaperTracker();
    $('foldMode').setAttribute('aria-pressed',String(folding));
    $('cutMode').setAttribute('aria-pressed',String(!folding));
    for(const id of ['foldOptions','foldGuide','speakRow','autoRow','foldHelp','foldDebug'])$(id).hidden=!folding;
    for(const id of ['cutOptions','cutGuide','cutHelp'])$(id).hidden=folding;
    $('title').textContent=folding?'长方形折纸实验':'剪线跟随实验';
    $('subtitle').textContent=folding?'选一种折法，跟着箭头折，再把纸放平看看结果。':'转动一张普通彩纸，看看剪线能否跟住同一个角。';
    $('settingsTitle').textContent=folding?'选择折法':'追踪设置';
    $('guideTitle').textContent=folding?'怎样验证折纸':'怎样验证剪线跟随';
    $('rateTitle').textContent=folding?'可见面积约占原纸':'显示剪线占比';
    $('lossTitle').textContent=folding?'无法判断':'定位中断';
    over.setAttribute('aria-label',folding?'折线、方向与纸面轮廓。点击展开的彩纸取色。':'剪线与纸张定位，取色时点击彩纸，定位后可拖动端点');
    demo('main');
  }
  $('foldMode').onclick=()=>{if(!folding)switchMode(true);};
  $('cutMode').onclick=()=>{if(folding)switchMode(false);};
  document.querySelectorAll('[data-fold]').forEach(btn=>btn.onclick=()=>{
    if(method===btn.dataset.fold)return;
    archive();
    method=btn.dataset.fold;
    tr=new FoldVision.FoldTracker(method);
    document.querySelectorAll('[data-fold]').forEach(el=>el.setAttribute('aria-pressed',String(el===btn)));
    $('scenario').querySelector('[value=third]').disabled=method==='diag';
    if(method==='diag'&&scenario==='third')scenario=$('scenario').value='correct';
    if(source==='demo')demo('main',playing);
    else if(source!=='stopped'){
      if(source==='file')pause();
      clearSelection();resetStats();
      if(source==='camera'&&available)loaded();
    }
  });
  document.querySelectorAll('[data-color]').forEach(btn=>btn.onclick=()=>{
    paper=btn.dataset.color;
    document.querySelectorAll('[data-color]').forEach(el=>el.setAttribute('aria-pressed',String(el===btn)));
    demo('main',playing);
  });
  $('scenario').onchange=()=>{scenario=$('scenario').value;demo('main',true);};
  switchMode(true);requestAnimationFrame(tick);
})();
