// The fold overlay uses only the tracked silhouette and the selected task.
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const {template}=window.FoldVision;
  const {project}=window.PaperVision;
  const titles={lr:'左右对折',tb:'上下对折',diag:'短边斜折'};
  const labels={pick:'等待取色',invalid:'请重新取色',pending:'正在载入',delay:'画面停滞',
    ready:'已定位 · 可以折了',grip:'部分遮挡 · 估算折线',uncertain:'暂时看不清',folding:'折叠中',checking:'核对外形中',
    matched:'外形相符',mismatch:'再对一对'};
  let lastKey='',lastVoiceTime=-Infinity;
  let verdictTimer;
  function clearVerdict(){
    clearTimeout(verdictTimer);
    $('lastVerdict').hidden=true;
    $('lastVerdict').textContent='';
  }
  function recentVerdict(state,source){
    const previous=$('status').dataset.mode;
    if(source!=='camera'||!['checking','uncertain','folding'].includes(state)){
      clearVerdict();
    }else if(previous==='matched'||previous==='mismatch'){
      clearVerdict();
      $('lastVerdict').textContent='上次核对 · '+labels[previous];
      $('lastVerdict').hidden=false;
      verdictTimer=setTimeout(clearVerdict,3000);
    }
  }
  function speechOff(){
    if(window.speechSynthesis?.speaking)window.speechSynthesis.cancel();
  }
  function say(text){
    const synth=window.speechSynthesis;
    const local=synth?.getVoices().find(v=>v.localService&&/^zh[-_]/i.test(v.lang));
    if(!local)return false;
    speechOff();
    const phrase=new SpeechSynthesisUtterance(text);
    phrase.voice=local;phrase.lang=local.lang;phrase.rate=.91;
    synth.speak(phrase);lastVoiceTime=performance.now();
    return true;
  }
  $('speak').onchange=()=>{
    if(!$('speak').checked){speechOff();return;}
    if(!say('跟着箭头折一折。')){
      $('speak').checked=false;
      $('message').textContent='没有可用的本机中文语音。可以继续看图形和文字提示。';
      $('alert').hidden=false;
    }
  };
  const step=(kind,w,h)=>kind==='lr'?'把左边贴到右边。':kind==='tb'?'把上边贴到下边。':
      w>=h?'把左边贴到下边。':'把上边贴到右边。';
  function preview(kind,base,color){
    const w=base?.w||1.43,h=base?.h||1;
    const k=Math.min(110/w,76/h),x=(120-w*k)/2,y=(88-h*k)/2;
    const guide=template(kind,w,h);
    const pt=([u,v])=>[x+u*w*k,y+v*h*k].join(',');
    const rgb=color?'rgb('+color.join(',')+')':'#f1a7bf';
    $('preview').innerHTML='<rect x="'+x+'" y="'+y+'" width="'+w*k+'" height="'+h*k+'" stroke="#93a6a0" stroke-width="1.8" stroke-dasharray="4 4" fill="none"/>'+
      '<polygon points="'+guide.target.map(pt).join(' ')+'" fill="'+rgb+'" stroke="#536562" stroke-width="1.8"/>'+
      '<polyline points="'+guide.crease.map(pt).join(' ')+'" stroke="#135c55" stroke-width="3"/>';
    $('goal').textContent=kind==='diag'?'折后轮廓 · 留出纸边':'折后轮廓 · 原纸的一半';
    $('step').textContent=step(kind,w,h)+(kind==='diag'?'多出的一截留着。':'让两边的角碰一碰。');
  }
  function show(tr,result,mode,source){
    const state=result?.state&&result.state!=='search'?result.state:mode;
    const reason=result?.reason;
    const key=[state,reason,tr.kind,source,tr.base?.w>tr.base?.h].join(':');
    if(key===lastKey&&$('status').dataset.mode===state)return;
    lastKey=key;
    recentVerdict(state,source);
    const msg={
      pick:'展开整张纸，点击纸面取色。',pending:'正在等待画面…',
      invalid:'请展开整张纸，用深色背景，再点一下纸面。',delay:'请检查摄像头，画面恢复后再试。',
      ready:step(tr.kind,tr.base?.w,tr.base?.h)+' 从圆点折向星星，沿虚线压平。',
      grip:'手挡住了一部分纸边，浅色虚线是估计位置。等纸面清楚后再核对。',
      folding:'慢慢把纸折好，压平后移开小手。',checking:'让纸躺平，先别动，等我看一看。',
      uncertain:reason==='orientation'?'请展开纸，转回刚才的方向。必要时重新取色。':
        reason==='edges'?'把纸向中间移，让整张纸都入镜。':reason==='distance'?'把纸放回刚才的高度，再试一次。':'请移开手，把纸放平，让我看看。',
      matched:'外形对上了！展开这张纸，就能再试一次。',
      mismatch:reason==='axis'?'试试另一个方向，按箭头重新折。':reason==='third'?'两边好像还没碰到。试着把纸边对齐。':'和示范比一比，把纸边对齐再试一次。'
    }[state]||'点击展开的纸面，选取纸张颜色。';
    $('status').dataset.mode=state;
    $('status').className=['ready','matched'].includes(state)?'ok':'';
    $('status').textContent=labels[state]||'等待取色';
    $('prompt').hidden=['ready','grip','folding','checking'].includes(state);
    $('prompt').textContent=msg;
    $('tip').textContent=state==='pick'?'尽量正对纸面。粉红纸和米黄纸都建议用深色桌垫。':
      state==='matched'?'仅核对看得到的外形。是否压实、两层是否对齐，请再用手检查。':msg;
    $('overlay').style.cursor=['pick','invalid'].includes(state)?'crosshair':'default';
    if($('speak').checked&&['ready','matched','mismatch'].includes(state)&&performance.now()-lastVoiceTime>2200)say(msg);
  }
  function render(c,k,map,tr,r,outline,time){
    if(!r?.ok)return;
    c.save();
    if(r.state==='grip')c.globalAlpha=.58;
    const poly=pts=>{c.beginPath();pts.forEach((p,i)=>i?c.lineTo(...p):c.moveTo(...p));c.closePath();};
    function stroke(col,width,dash=[]){
      c.strokeStyle=col;c.lineWidth=width*k;c.setLineDash(dash.map(a=>a*k));c.stroke();
    }
    if(outline){
      poly((r.corners||r.outline).map(map));
      stroke('rgba(15,36,45,.28)',3);stroke(r.state==='matched'?'#93fadc':r.state==='mismatch'?'#ffb577':'white',1.7,[5,4]);
    }
    if(r.state!=='ready'&&r.state!=='grip'){c.restore();return;}
    const t=template(tr.kind,tr.base.w,tr.base.h);
    const at=uv=>map(project(r.corners,...uv));
    const [a,b]=t.crease.map(at);
    poly(t.target.map(at));c.fillStyle='rgba(255,255,255,.32)';c.fill();
    c.beginPath();c.moveTo(...a);c.lineTo(...b);stroke('#ffffffce',5);stroke('#2252ac',3,[8,6]);
    const p=at(t.start),q=at(t.end);
    const dx=q[0]-p[0],dy=q[1]-p[1],len=Math.hypot(dx,dy);
    const mid=[(p[0]+q[0])/2+.21*dy,(p[1]+q[1])/2-.21*dx];
    const bez=u=>[0,1].map(i=>(1-u)**2*p[i]+2*u*(1-u)*mid[i]+u*u*q[i]);
    const curve=u=>Math.atan2((1-u)*(mid[1]-p[1])+u*(q[1]-mid[1]),(1-u)*(mid[0]-p[0])+u*(q[0]-mid[0]));
    const end=Math.max(.62,1-16*k/len);
    const dark='#10443e',orange='#ff733c';
    c.beginPath();for(let i=0;i<=40;i++)c.lineTo(...bez(end*i/40));
    stroke('#ffffffdb',5);stroke(dark,2.6);
    function arrow(u){
      const [x,y]=bez(u),angle=curve(u);
      c.beginPath();
      for(const side of [-1,1]){
        c.moveTo(x,y);c.lineTo(x-10*k*Math.cos(angle+side*.56),y-10*k*Math.sin(angle+side*.56));
      }
      stroke(dark,3);
    }
    arrow(end);
    const u=.12+.56*((time%1.8)/1.8);
    c.beginPath();c.arc(...bez(u),3.7*k,0,Math.PI*2);c.fillStyle='white';c.fill();stroke(dark,1.8);
    c.beginPath();c.arc(...p,6.5*k,0,Math.PI*2);c.fillStyle=orange;c.fill();stroke('white',2.4);
    c.beginPath();
    for(let i=0;i<10;i++){
      const theta=i*Math.PI/5-Math.PI*.5,d=(i%2?5.7:12)*k;
      c.lineTo(q[0]+d*Math.cos(theta),q[1]+d*Math.sin(theta));
    }
    c.closePath();c.fillStyle=orange;c.fill();stroke('white',2.2);c.restore();
  }
  window.FoldUI={titles,preview,render,show,speechOff,clearVerdict};
})();
