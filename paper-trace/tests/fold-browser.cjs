'use strict';

// node tests/fold-browser.cjs paper-trace.html
// CHANNEL=msedge selects Edge. Both tests use generated pixels only.
const assert=require('node:assert/strict');
const {mkdtempSync,readFileSync,rmSync}=require('node:fs');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {pathToFileURL}=require('node:url');
const {spawnSync}=require('node:child_process');
const {chromium}=require('playwright');
const {image}=require('./fold.cjs');
const target=pathToFileURL(resolve(__dirname,'..',process.argv[2]||'index.html')).href;
const dir=mkdtempSync(join(tmpdir(),'fold-camera-'));
const mp4=join(dir,'cream-fold.mp4'), y4m=join(dir,'pink-fold.y4m');
const fps=30, duration=9;
const clamp=value=>Math.max(0,Math.min(1,value));

function encode(spec,path,codec){
  // Initial acquisition, a gentle turn, a short hold, then a fold and 4.4s
  // of still paper. Never feed corner coordinates to the browser under test.
  const size=480*270*4, input=Buffer.allocUnsafe(size*fps*duration);
  for(let i=0;i<fps*duration;i++){
    const t=i/fps;
    const pose=clamp((t-2.5)/1.1);
    const progress=clamp((t-3.9)/.7);
    input.set(image(spec,pose,progress).pixels,i*size);
  }
  const ff=spawnSync('ffmpeg',['-v','error','-f','rawvideo','-s','480x270','-pix_fmt','rgba',
    '-r',String(fps),'-i','pipe:0','-vf','scale=1280:720,format=yuv420p','-threads','2',
    ...codec,path],{input});
  if(ff.error)throw ff.error;
  assert.equal(ff.status,0,ff.stderr.toString());
}

async function run(){
  encode({color:'cream',portrait:true,kind:'diag'},mp4,['-c:v','libx264','-preset','veryfast','-crf','24']);
  encode({color:'pink',kind:'lr'},y4m,['-f','yuv4mpegpipe']);
  const engine=process.env.CHANNEL||'chrome';
  const browser=await chromium.launch({channel:engine,headless:true,args:[
    '--disable-gpu','--disable-webgl','--disable-accelerated-2d-canvas','--disable-accelerated-video-decode',
    '--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream','--use-file-for-fake-video-capture='+y4m
  ]});
  try{
    const page=await browser.newPage({viewport:{width:1366,height:850}});
    page.setDefaultTimeout(8000);
    const errors=[],external=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('request',r=>{if(/^(https?|wss?):/.test(r.url()))external.push(r.url());});
    const mode=()=>page.locator('#status').getAttribute('data-mode');
    const until=(name,timeout=8000)=>page.waitForSelector('#status[data-mode="'+name+'"]',{timeout});
    async function pick(){
      await until('pick');
      const box=await page.locator('#overlay').boundingBox();
      await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
      await until('ready',3000);
    }
    async function exportJSON(button='#save'){
      const [download]=await Promise.all([page.waitForEvent('download'),page.click(button)]);
      const raw=readFileSync(await download.path(),'utf8');
      assert(!/cream-fold\.mp4|pink-fold\.y4m|data:(image|video)|"(deviceId|groupId|label|pixels|rgba|image|mask|preview)"\s*:/i.test(raw),
        'Reports must not contain media, file names or device identifiers');
      return JSON.parse(raw);
    }
    async function checkReport(kind,label){
      assert.equal(await mode(),'matched',label+' final state');
      const data=await exportJSON();
      assert.equal(data.fold.kind,kind);
      assert.equal(data.fold.outcome,'matched');
      assert.equal(data.fold.checkCount,data.fold.checks.length);
      assert.equal(data.fold.occlusionPercent,null,'Folding away paper is not hand occlusion');
      const matched=data.diagnostics.samples.filter(s=>s.state==='matched');
      assert(matched.length && matched.every(s=>s.occlusionPercent===null));
      console.log(label,JSON.stringify(data.fold),JSON.stringify(data.metrics));
      return data;
    }
    async function debugCoverage(){
      return page.locator('#debugInput,#debugMask').evaluateAll(canvases=>canvases.map(c=>{
        const rgba=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        let n=0;
        for(let i=3;i<rgba.length;i+=4)if(rgba[i])n++;
        return n/(c.width*c.height);
      }));
    }
    // Both generated clips end with the paper to the right of the image centre.
    // Read the actual pixels, independently of the mirror switch and tracker.
    async function paperX(id='#view'){
      return page.locator(id).evaluate(c=>{
        const rgba=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
        let n=0,x=0;
        for(let i=0;i<rgba.length;i+=4){
          if(rgba[i]>175){x+=(i/4)%c.width;n++;}
        }
        return x/n/c.width;
      });
    }

    await page.goto(target);
    console.log(engine,browser.version(),target);
    await until('ready');
    assert.equal(await page.locator('#foldDebug').evaluate(panel=>panel.open),false);
    for(const width of [320,390,768,1024,1366]){
      await page.setViewportSize({width,height:850});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'overflow at '+width);
    }
    await page.click('[data-color="cream"]');
    await until('ready');
    await page.click('[data-fold="tb"]');
    await until('ready');
    await page.selectOption('#scenario','third');
    await until('mismatch',14000);
    await page.waitForSelector('#play[aria-label="重播"]',{timeout:8500});
    assert.equal(await mode(),'mismatch');
    await page.selectOption('#scenario','correct');
    await page.click('[data-fold="diag"]');
    await page.setInputFiles('#file',mp4);
    await pick();
    await page.click('#play');
    await page.waitForSelector('#play[aria-label="重播"]',{timeout:16000});
    await checkReport('diag','Cream / portrait / diagonal / H.264 MP4');
    await page.dispatchEvent('#cameraSelect','change');
    assert(await page.isHidden('#mirrorRow') && await page.isChecked('#mirror'));
    assert(await paperX()>.54,'Imported diagonal video must not be mirrored');
    assert.equal(await mode(),'matched');

    // Reload the page so camera input starts with the default left-to-right fold.
    await page.reload();
    await until('ready');
    await page.click('#camera');
    await page.waitForSelector('#cameraInfo:not([hidden])');
    await pick();
    const info=await page.evaluate(()=>{
      const stream=document.getElementById('media').srcObject;
      const track=stream.getVideoTracks()[0];
      window._testFoldTrack=track;
      const {width,height,frameRate}=track.getSettings();
      return {width,height,frameRate,audio:stream.getAudioTracks().length};
    });
    console.log('Synthetic getUserMedia',info);
    assert.equal(info.audio,0);
    await until('matched',8500);
    await page.waitForTimeout(500);
    const live=await checkReport('lr','Pink / landscape / left-to-right / virtual camera');
    const {camera,events,framesByReason,samples}=live.diagnostics;
    assert(await page.isVisible('#mirror') && await page.isChecked('#mirror'));
    assert.equal(camera.mirrored,true);
    assert(samples.some(s=>s.state==='matched' && s.center[0]<.43*live.resolution[0]));
    assert.deepEqual([camera.width,camera.height,camera.frameRate],[info.width,info.height,info.frameRate]);
    assert(camera.frames>0 && camera.videoFps>0 && live.metrics.videoFps===camera.videoFps);
    assert(live.metrics.updatesPerSecond>0 && live.metrics.p95AlgorithmMs>0);
    assert(events.some(e=>e.state==='matched') && framesByReason.match>0);
    const flat=samples.find(s=>s.state==='ready');
    assert(flat.initialPx>0 && flat.visiblePx>0 && flat.aspect>1 && Number.isFinite(flat.angleDeg));
    assert(Math.abs(flat.projectedPx/(186*128)-1)<.05,'Projected area should match the unfolded fixture');
    assert(Number.isFinite(flat.occlusionPercent) && flat.occlusionPercent>=0 && flat.occlusionPercent<3);
    assert.deepEqual(live.diagnostics.autoPickByReason,{});
    assert.equal(flat.corners.length,4);
    assert.equal(flat.crease.length,2);
    for(const p of [...flat.corners,...flat.crease])assert(p.length===2 && p.every(Number.isFinite));

    // Keep debug rendering outside the measured run. This folded fixture covers ~9% of the frame.
    await page.click('#foldDebug summary');
    await page.waitForFunction(()=>document.getElementById('debugNumbers').textContent.includes('P95'));
    const [input,mask]=await debugCoverage();
    assert(input===1 && mask>.04 && mask<.25,'Full input and segmented paper expected');
    assert(await paperX()<.43 && await paperX('#debugInput')<.43,'Preview and analysis must both be mirrored');
    await page.click('#stop');
    assert.equal(await page.evaluate(()=>window._testFoldTrack.readyState),'ended');
    assert.deepEqual(await debugCoverage(),[0,0]);
    const stopped=await exportJSON();
    // On the second camera run the app must acquire the centred sheet without a click.
    await page.check('#autoPick');
    await page.click('#camera');
    await page.waitForSelector('#aim:not([hidden])');
    await until('ready',3000);
    assert(await page.isHidden('#aim'));
    await page.uncheck('#autoPick');
    const history=await exportJSON('#history');
    assert.equal(history.length,1);
    assert.deepEqual(history[0].diagnostics,stopped.diagnostics);
    assert.deepEqual(history[0].metrics,stopped.metrics);

    await until('matched',8500);
    const mirroredX=await paperX();
    await page.uncheck('#mirror');
    await until('pick');
    const originalX=await paperX();
    assert(originalX>.57 && Math.abs(originalX+mirroredX-1)<.01,'Mirror must reverse the horizontal pixel positions');
    const reset=await exportJSON();
    assert.equal(reset.diagnostics.camera.mirrored,false);
    assert.equal(reset.metrics.calibrations,0);
    assert.deepEqual(reset.diagnostics.samples,[]);
    const prior=(await exportJSON('#history'))[1];
    assert(prior.diagnostics.camera.mirrored && prior.metrics.processed>0);
    assert.equal(prior.metrics.calibrations,1);
    const probes=prior.diagnostics.autoPickByReason;
    assert(probes.steady>=4 && probes.picked===1,'Auto-pick must wait for a stable sheet');
    assert(prior.diagnostics.events.some(e=>e.state==='ready'));
    console.log('Automatic acquisition',probes);
    assert.equal(prior.fold.outcome,'matched');

    // Headless tabs remain visible. Simulate the hidden event, then verify the actual track.
    const trackState=await page.evaluate(()=>{
      const track=document.getElementById('media').srcObject.getVideoTracks()[0];
      Object.defineProperty(document,'hidden',{configurable:true,value:true});
      try{document.dispatchEvent(new Event('visibilitychange'));}
      finally{delete document.hidden;}
      return track.readyState;
    });
    assert.equal(trackState,'ended');
    await until('stopped');
    assert.deepEqual(await debugCoverage(),[0,0]);
    assert.equal((await exportJSON('#history')).length,3);

    // The previous verdict has its own label. It must never replace the
    // current uncertainty or carry over to another unfolded sheet.
    const showFold=state=>page.evaluate(s=>{
      window.FoldUI.show({kind:'lr',base:{w:164,h:112}},{state:s},s,'camera');
    },state);
    await showFold('matched');
    await showFold('uncertain');
    assert.equal(await mode(),'uncertain');
    assert.equal(await page.textContent('#lastVerdict'),'上次核对 · 外形相符');
    assert(await page.isVisible('#lastVerdict'));
    await page.waitForSelector('#lastVerdict',{state:'hidden',timeout:4500});
    await showFold('mismatch');
    await showFold('checking');
    assert(await page.isVisible('#lastVerdict'));
    await showFold('ready');
    assert(await page.isHidden('#lastVerdict'));

    // A checked folding preference must have no effect on the cutting camera.
    await page.reload();
    await page.click('#cutMode');
    await page.click('#camera');
    await until('pick');
    assert(await page.isHidden('#mirrorRow') && await page.isChecked('#mirror'));
    await page.waitForFunction(()=>document.getElementById('media').currentTime>5);
    assert(await paperX()>.57,'Cutting input must retain the original camera orientation');
    await page.click('#stop');
    assert.deepEqual(errors,[]);
    assert.deepEqual(external,[]);
    console.log('PASS: two folds, automatic acquisition, debug views, mirror isolation, numeric history, camera release, no external requests.');
  }finally{
    await browser.close();
  }
}

run().catch(err=>{console.error(err);process.exitCode=1;}).finally(()=>{
  if(resolve(dir).startsWith(resolve(tmpdir(),'fold-camera-')))rmSync(dir,{recursive:true,force:true});
});
