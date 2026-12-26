// node make-portable.cjs — inline the four local assets for offline use on another computer.
const fs=require('node:fs');
const path=require('node:path');
const read=name=>fs.readFileSync(path.join(__dirname,name),'utf8');
const html=read('index.html')
  .replace('<link rel="stylesheet" href="style.css">',()=>'<style>\n'+read('style.css')+'\n</style>')
  .replace(/<script src="([\w-]+\.js)"><\/script>/g,(_,name)=>'<script>\n'+read(name).replace(/<\/script/gi,'<\\/script')+'\n</script>');
if (/<script src=|<link rel="stylesheet"/.test(html))throw Error('Some assets are not inlined');
fs.writeFileSync(path.join(__dirname,'paper-trace.html'),html,'utf8');
console.log('paper-trace.html',Buffer.byteLength(html),'bytes');
