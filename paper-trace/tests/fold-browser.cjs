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
    async function checkReport(kind,label){
      assert.equal(await mode(),'matched',label+' final state');
      const [download]=await Promise.all([page.waitForEvent('download'),page.click('#save')]);
      const data=JSON.parse(readFileSync(await download.path(),'utf8'));
      assert.equal(data.fold.kind,kind);
      assert.equal(data.fold.outcome,'matched');
      assert(!JSON.stringify(data).includes('cream-fold.mp4'));
      console.log(label,JSON.stringify(data.fold),JSON.stringify(data.metrics));
    }

    await page.goto(target);
    console.log(engine,browser.version(),target);
    await until('ready');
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
    await checkReport('lr','Pink / landscape / left-to-right / virtual camera');
    await page.click('#stop');
    assert.equal(await page.evaluate(()=>window._testFoldTrack.readyState),'ended');
    assert.deepEqual(errors,[]);
    assert.deepEqual(external,[]);
    console.log('PASS: two folds, report export, camera release, no external requests.');
  }finally{
    await browser.close();
  }
}

run().catch(err=>{console.error(err);process.exitCode=1;}).finally(()=>{
  if(resolve(dir).startsWith(resolve(tmpdir(),'fold-camera-')))rmSync(dir,{recursive:true,force:true});
});
