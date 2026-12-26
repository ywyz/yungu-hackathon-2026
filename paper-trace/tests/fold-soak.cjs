'use strict';

// Optional five-minute browser run. Only canvas pixels are passed to the app.
// node tests/fold-soak.cjs paper-trace.html
const {chromium}=require('playwright');
const {readFileSync}=require('node:fs');
const assert=require('node:assert/strict');
const os=require('node:os');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const cpu=()=>os.cpus().reduce(([idle,total],c)=>[
  idle+c.times.idle,total+Object.values(c.times).reduce((t,n)=>t+n,0)
],[0,0]);

async function run(){
  const browser=await chromium.launch({
    headless:true,channel:process.env.CHANNEL||'chrome',
    args:['--use-fake-device-for-media-stream','--disable-background-networking']
  });
  try{
    const page=await browser.newPage({viewport:{width:1272,height:700}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    const target=path.resolve(__dirname,'..',process.argv[2]||'paper-trace.html');
    await page.goto(pathToFileURL(target).href);
    const session=await page.context().newCDPSession(page);
    await session.send('Performance.enable');
    console.log(browser.version(),'synthetic canvas.captureStream(30)');
    await page.evaluate(()=>{
      const canvas=document.createElement('canvas');
      canvas.width=1280;canvas.height=720;
      const g=canvas.getContext('2d',{alpha:false});
      const t0=performance.now();
      function paint(){
        const t=Math.max(0,(performance.now()-t0)/1000-3);
        g.fillStyle='#273541';g.fillRect(0,0,1280,720);
        g.save();
        g.translate(640+100*Math.sin(t/4),360+36*Math.sin(t/3));
        g.rotate(t*.52);
        const q=Math.round(213+18*Math.sin(t));
        g.fillStyle='rgb('+q+','+(q+8)+','+Math.min(255,q+20)+')';
        g.fillRect(-232,-159,464,318);
        g.fillStyle='#ce9978';
        for(const i of [-1,1]){
          const x=i*232,y=Math.round(52*Math.sin(t*1.5));
          g.fillRect(x-37,y-50,74,100);
        }
        g.restore();
      }
      paint();
      window.soakTimer=setInterval(paint,1000/30);
      navigator.mediaDevices.getUserMedia=async()=>canvas.captureStream(30);
    });
    await page.check('#autoPick');
    await page.click('#camera');
    await page.waitForSelector('#status[data-mode="ready"]',{timeout:8000});
    let before=cpu();
    const start=Date.now();
    for(let step=0;step<=10;step++){
      if(step)await page.waitForTimeout(Math.max(0,start+30000*step-Date.now()));
      const after=cpu();
      const data=Object.fromEntries((await session.send('Performance.getMetrics')).metrics.map(m=>[m.name,m.value]));
      const stats=await page.evaluate(()=>({
        state:document.querySelector('#status').dataset.mode,
        fps:document.querySelector('#fps').textContent,
        time:document.querySelector('#speed').textContent,
        info:document.querySelector('#quality').textContent
      }));
      console.log(JSON.stringify({
        elapsed:(Date.now()-start)/1000,...stats,heapMiB:+(data.JSHeapUsedSize/1048576).toFixed(1),
        taskSec:+data.TaskDuration.toFixed(2),
        systemCPU:step?+(100*(1-(after[0]-before[0])/(after[1]-before[1]))).toFixed(1):null,
        freeGiB:+(os.freemem()/2**30).toFixed(2)
      }));
      before=after;
    }
    await page.click('#stop');
    await page.evaluate(()=>clearInterval(window.soakTimer));
    const [d]=await Promise.all([page.waitForEvent('download'),page.click('#save')]);
    const r=JSON.parse(readFileSync(await d.path(),'utf8'));
    console.log(JSON.stringify({metrics:r.metrics,cam:r.diagnostics.camera,states:r.fold.framesByState,
      events:r.diagnostics.eventCount,stored:r.diagnostics.samples.length}));
    assert.equal(r.fold.framesByState.matched||0,0,'Unfolded rotating paper was graded as folded');
    assert(r.diagnostics.samples.length<=1500);
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;});
