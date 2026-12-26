// The public site and the portable copy are the same self-contained file.
const fs = require('node:fs'), path = require('node:path')
const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8')
const html = read('shell.html')
 .replace('/* styles */', () => read('style.css') + '\n' + read('forms.css'))
 .replace('/* scripts */', () => ['snapshots.js','forms.js','app.js']
   .map(file => read(file).replace(/<\/script/gi,'<\\/script')).join('\n;\n'))
if (/<script\s+src=|<link\b[^>]*stylesheet|C:\\\\Users|127\.0\.0\.1|https?:\/\/(?!www.w3.org)/i.test(html)) throw Error('Unexpected dependency or local reference')
const dist = path.join(__dirname,'dist')
fs.mkdirSync(dist, {recursive:true})
fs.writeFileSync(path.join(dist, 'index.html'), html)
console.log(Buffer.byteLength(html), 'bytes')

