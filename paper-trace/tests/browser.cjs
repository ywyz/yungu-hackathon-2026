// Browser integration with synthetic input only. No physical camera is touched.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {mkdtempSync,readFileSync,writeFileSync,rmSync}=require('node:fs');
const {spawnSync}=require('node:child_process');
const {join,resolve}=require('node:path');
const {tmpdir}=require('node:os');
const {pathToFileURL}=require('node:url');
const {frame}=require('./stress.cjs');
const target=pathToFileURL(resolve(__dirname,'..',process.argv[2]||'index.html')).href;
const dir=mkdtempSync(join(tmpdir(),'paper-camera-'));
const clip=join(dir,'sample.mp4'), cam=join(dir,'camera.y4m');
function encode(){
  const frames=[];
  for(let i=0;i<180;i++){
    const t=Math.max(0,Math.min(1,(i-20)/140));
    const p={x:240+18*Math.sin(t*6),y:135,width:158,height:158,angle:180*t,
      color:[42,136,208],grip:true,cut:t>.5,clutter:true};
    frames.push(Buffer.from(frame(p).rgba.buffer));
  }
  const ff=spawnSync('ffmpeg',['-v','error','-f','rawvideo','-s','480x270','-pix_fmt','rgba','-r','30','-i','pipe:0',
    '-vf','scale=1280:720,format=yuv420p','-threads','2','-c:v','libx264','-preset','veryfast','-crf','24',clip,
    '-vf','scale=1280:720','-pix_fmt','yuv420p','-f','yuv4mpegpipe',cam],{input:Buffer.concat(frames)});
  if(ff.error)throw ff.error;
  assert.equal(ff.status,0,ff.stderr.toString());
}
async function run(){
  encode();
  const engine=process.env.CHANNEL||'chrome';
  const b=await chromium.launch({channel:engine,headless:true,args:[
    '--disable-gpu','--disable-webgl','--disable-accelerated-2d-canvas','--disable-accelerated-video-decode',
    '--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream','--use-file-for-fake-video-capture='+cam
  ]});
  try{
    const p=await b.newPage({viewport:{width:1366,height:850}});
    p.setDefaultTimeout(7000);
    const errors=[],external=[];
    p.on('pageerror',e=>errors.push(e.message));
    p.on('request',r=>{if(/^https?:/.test(r.url()))external.push(r.url());});
    p.on('console',m=>{if(m.type()==='error')console.log(m.text());});
    await p.goto(target);
    await p.click('#cutMode');
    console.log(engine,b.version(),target);
    const status=()=>p.locator('#status').getAttribute('data-mode');
    // Inspect the rendered orange guide, independently of the tracker's state.
    const checkGuide=async(right)=>{
      const mark=await p.evaluate(()=>{
        const canvas=document.querySelector('#overlay');
        const {width:w,height:h}=canvas;
        const pixels=canvas.getContext('2d').getImageData(0,0,w,h).data;
        let x=0,y=0,n=0;
        for(let i=0;i<pixels.length;i+=4){
          if(pixels[i]>220 && pixels[i+1]<155 && pixels[i+2]<95 && pixels[i+3]>192){
            x+=(i/4)%w;y+=Math.floor(i/4/w);n++;
          }
        }
        return {x:x/(n*w),y:y/(n*h),n};
      });
      console.log('Orange guide',mark);
      assert(mark.n>100 && (right ? mark.x>.55&&mark.y<.42 : mark.x<.46&&mark.y>.56),
        'Guide must move to the opposite corner after the half-turn');
    };
    async function save(title){
      const event=p.waitForEvent('download');await p.click('#save');
      const data=JSON.parse(readFileSync(await (await event).path(),'utf8'));
      console.log(title,JSON.stringify(data.metrics));
      assert(!JSON.stringify(data).includes('sample.mp4'));
      return data.metrics;
    }
    const pick=async()=>{
      const box=await p.locator('#overlay').boundingBox();
      await p.mouse.click(box.x+box.width*.5,box.y+box.height*.5);
      assert.equal(await status(),'ok');
    };
    assert.equal(await status(),'ok');
    await p.click('#help');await p.click('#close');
    await p.click('[data-path=across]');await p.click('#turn');
    await p.click('[data-path=corner]');await p.click('#outline');
    await p.click('#select');assert.equal(await status(),'pick');await pick();
    await p.click('#again');
    const screen=await p.locator('#overlay').boundingBox();
    const sx=screen.x+screen.width*.656,sy=screen.y+screen.height*.37;
    await p.mouse.move(sx,sy);await p.mouse.down();await p.mouse.move(sx-50,sy+22,{steps:3});await p.mouse.up();
    assert.equal(await p.locator('[data-path][aria-pressed=true]').count(),0,'endpoint drag');
    await p.click('[data-path=corner]');await p.click('#play');
    await p.waitForSelector('#play[aria-label="重播"]',{timeout:25000});
    const main=await save('Demo 16s');
    assert(main.demoCornerP95px<6&&main.demoLargeErrorFrames===0&&main.visiblePercent>95);
    await p.click('[data-scene=loss]');
    await p.waitForSelector('#status[data-mode=lost]',{timeout:12000});
    await p.waitForTimeout(3700);
    assert.equal(await status(),'lost');
    await p.click('#play');await pick();
    await p.setInputFiles('#file',clip);
    await p.waitForSelector('#status[data-mode=pick]');await pick();await checkGuide(true);await p.click('#play');
    await p.waitForSelector('#play[aria-label="重播"]',{timeout:12000});
    const mp4=await save('MP4 720p30');
    await checkGuide(false);
    assert(mp4.visiblePercent>95&&mp4.processed>35&&mp4.demoCornerP95px===null);
    await p.click('#again');await p.waitForSelector('#status[data-mode=pick]');await pick();
    await p.click('#camera');
    await p.waitForSelector('#cameraInfo:not([hidden])');
    await p.waitForSelector('#status[data-mode=pick]');await pick();
    await checkGuide(true);
    await p.waitForTimeout(5100);
    await checkGuide(false);
    const live=await save('Synthetic getUserMedia');
    assert(live.visiblePercent>95 && live.processed>35 && live.demoComparedFrames===0);
    const info=await p.evaluate(()=>{
      const t=document.getElementById('media').srcObject.getVideoTracks()[0];
      window._testTrack=t;
      const {width,height,frameRate}=t.getSettings();
      return {width,height,frameRate};
    });
    console.log('Test stream',info);
    await p.click('#stop');
    assert.equal(await p.evaluate(()=>window._testTrack.readyState),'ended');
    assert.equal(await status(),'stopped');
    assert(await p.locator('#save').isEnabled());
    await p.setInputFiles('#file',{name:'broken.mp4',mimeType:'video/mp4',buffer:Buffer.from('bad')});
    await p.waitForSelector('#alert:not([hidden])');
    await p.click('#dismiss');
    for(const width of [320,390,768,1024,1440]){
      await p.setViewportSize({width,height:800});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'overflow '+width);
    }
    assert.deepEqual(errors,[]);assert.deepEqual(external,[]);
    console.log('PASS: controls, overlay, occlusion, playback, virtual video capture, track cleanup, errors, widths, no external requests.');
  }finally{await b.close();}
}
run().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>{
  if(resolve(dir).startsWith(resolve(tmpdir(),'paper-camera-')))rmSync(dir,{recursive:true,force:true});
});
