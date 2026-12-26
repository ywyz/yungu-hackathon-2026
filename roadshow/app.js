(() => {
'use strict'
const $=selector=>document.querySelector(selector)
const pages={home:'班务首页',refund:'退费核对',sick:'病缺追踪',forms:'表格中心'}
const forms={'06':'保教费退费','07':'月度请假统计','08':'伙食费退费','09':'晚托退费','10':'单次请假条','11':'病缺追踪登记'}
const blank=()=>({step:0,calls:[[],[]],form:'10'})
let model=blank(),page='home'
const store='yjm-stage-202609-v1'
try{
 const saved=JSON.parse(sessionStorage.getItem(store))
 if(saved && [0,1,2,3].includes(saved.step) && Object.hasOwn(forms,saved.form)
    && Array.isArray(saved.calls) && saved.calls.length===2
    && saved.calls.every(a=>Array.isArray(a)&&a.every(x=>['yes','no'].includes(x))))model=saved
}catch{}
const keys=['000','100','110','111']
const snap=()=>window.SNAPSHOTS[keys[model.step]]
const yuan=n=>(n/100).toFixed(2)
const num=n=>'<b class="money"><small>¥</small>'+yuan(n)+'</b>'
const arrow='<svg class="arrow" viewBox="0 0 24 24"><path d="M4 12h16m-6-6 6 6-6 6"/></svg>'
const icon=key=>'<svg class="icon" viewBox="0 0 24 24"><path d="'+({
 attendance:'M5 5h14v16H5zM9 3h6v4H9zM9 13l2 2 4-5',
 meal:'M3 12h18a9 9 0 0 1-18 0ZM9 22h6M8 9q-3-2 0-5m5 5q-3-2 0-6m5 6q-3-2 0-5',
 care:'M3 5q6-2 9 2 3-4 9-2v14q-5-2-9 2-4-4-9-2ZM12 7v14',
 afterschool:'M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11ZM17 3v6m-3-3h6',
 sick:'M12 21C-7 9 6-2 12 7c6-9 19 2 0 14ZM3 13h6l2-3 2 6 2-3h5',
 forms:'M6 3h9l4 4v14H6zM15 3v5h4M9 12h7m-7 4h5',
 refund:'M3 6h18v14H3zM3 6l14-3v3m4 5h-6v4h6'
})[key]+'"/></svg>'
const changes=()=>{
 const d=snap().refund
 return [
 ['meal','伙食费',d.meal.total_days+' 人次 × '+d.config.meal_rate_cents/100+' 元'],
 ['care','保教费','幼儿丁缺勤 '+d.care.rows.find(r=>r.child_code==='K04').days+' 天 · '+(model.step>=2?'80%':'50%')+' 档'],
 ['afterschool','晚托费','单独核定 · 19 个工作日']
 ].map(([key,label,reason])=>({key,label,reason,value:d[key].total_cents,diff:d[key].total_cents-window.SNAPSHOTS['000'].refund[key].total_cents}))
}
const calls=()=>snap().sickRows.map((r,i)=>{
 const log=model.calls[i],done=log.includes('yes')
 return {...r,contact_count:log.length,connected:done,caller_teacher:log.length?'林老师':'',
  parent_name:done?'家长'+r.child_name.slice(-1):'',current_condition:done?'居家休息':'',remark:done?'已联系，明日跟进':log.length?'未接通，稍后重拨':''}
})
function hero(){
 const step=model.step
 const action=[
 ['确认其余 2 人出勤','乙下午病假、丙全天病假已登记。确认甲和丁今天到园。','确认出勤'],
 ['丁今天要再请一天假','把丁的事假续到 9 月 25 日，看看哪些费用会跟着调整。','丁白天续假一天'],
 ['白天续假，晚托费不变','伙食费增加 10 元，保教费升至 80% 档。老师另行核定晚托。','丁晚托改为 15 次'],
 ['三项退费已分别更新','晚托费增加 5.27 元，白天的两项退费保持不变。','查看退费明细']
 ][step]
 return `<section class="hero"><div class="hero-body"><div class="steps">${['确认考勤','白天续假','核定晚托'].map((s,i)=>`<span class="${step===i?'active':step>i?'done':''}"><i>${step>i?'✓':i+1}</i>${s}</span>`).join('<u></u>')}</div>
 <h1>${action[0]}</h1><p>${action[1]}</p><div class="line">
 <button class="primary" data-action="next">${action[2]} ${arrow}</button>
 ${step?'<button class="back" data-action="back">上一步</button>':''}</div></div>${$('#landscape').innerHTML}</section>`
}
function roster(){
 const d=snap().day
 const tag=x=>{
  const key=x||(d.confirmed?'present':'pending')
  return `<span class="att ${key}">${({personal:'事假',sick:'病假',pending:'待确认',present:'出勤'})[key]||'出勤'}</span>`
 }
 return `<section class="panel"><div class="bar"><h2>${icon('attendance')}今日考勤</h2><span class="pill ${d.confirmed?'ok':''}">${d.confirmed?'已确认':'待确认 '+d.counts.pending+' 人'}</span></div>
 <div class="stats">${[['全天到','full_present'],['部分到','partial'],['全天缺','full_absent'],['应到','expected']].map(([t,k])=>`<div><b>${d.counts[k]}</b> ${t}</div>`).join('')}</div>
 <table class="list"><thead><tr><th>幼儿</th><th>上午</th><th>下午</th><th>全天情况</th></tr></thead>
 <tbody>${d.rows.map((r,i)=>`<tr><td><i class="avatar a${i}">${r.child_name.slice(-1)}</i>${r.child_name}</td><td>${tag(r.am)}</td><td>${tag(r.pm)}</td><td>${({pending:'待确认',partial:'部分出勤',full_present:'全天出勤',full_absent:'全天缺勤'})[r.category]}</td></tr>`).join('')}</tbody></table></section>`
}
function fees(detail=false){
 return `<section class="panel fees"><div class="bar"><h2>${icon('refund')}9 月退费试算</h2>${detail?'<span class="pill">丙的收款资料待核</span>':'<button class="link" data-go="refund">核对明细 '+arrow+'</button>'}</div>
 <div class="fees-list">${changes().map(r=>`<div class="fee"><i class="tile ${r.key}">${icon(r.key)}</i><div><strong>${r.label}</strong><small>${r.reason}</small></div>
 <div class="amount">${num(r.value)}<small class="${r.diff?'delta':''}">${r.diff?'＋'+yuan(r.diff)+' 元':model.step>1?'金额不变':'本月试算'}</small></div></div>`).join('')}</div>
 <p class="hint">${['考勤尚未确认，当前金额仅供试算。','考勤已确认。丁目前请假 14 天，晚托已核定 14 次。','白天续假只影响伙食费和保教费。','与初始试算相比，三项合计增加 186.87 元。'][model.step]}</p></section>`
}
function quick(){
 const n=calls().filter(r=>!r.connected).length
 return `<div class="quick">
 <button data-go="sick">${icon('sick')}病缺追踪 <em>${n?'待联系 '+n+' 人':'已全部联系'}</em>${arrow}</button>
 <button data-form="10">${icon('forms')}请假条 <em>5 张 · 2 页</em>${arrow}</button>
 <button data-form="07">${icon('forms')}月度请假统计 <em>3 段 · ${snap().refund.meal.total_days} 人次</em>${arrow}</button></div>`
}
function refund(){
 const d=snap().refund
 return `<div class="split"><section class="panel"><div class="bar"><h2>按幼儿核对</h2><button class="link" data-form="08">查看报表 ${arrow}</button></div>
 <p class="sub">按段扣首日，保教费按整天缺勤分档，晚托按核定次数退费。</p>
 <table class="list"><thead><tr><th>幼儿</th><th>伙食费</th><th>保教费</th><th>晚托费</th></tr></thead>
 <tbody>${d.care.rows.map(r=>{
 const find=k=>d[k].rows.find(x=>x.child_code===r.child_code)
 const m=find('meal'),a=find('afterschool')
 return `<tr><td>${r.child_name}</td><td>${yuan(m?.amount_cents||0)}<small>${m?.days||0} 天</small></td><td>${yuan(r.amount_cents)}<small>缺 ${r.days} 天</small></td><td>${a?yuan(a.amount_cents)+'<small>'+a.count+' 次</small>':'未参加'}</td></tr>`
 }).join('')}</tbody></table><p class="hint">单位为元 · 晚托每人每月 100 元，按 19 个工作日计算。</p></section>
 ${fees(true)}</div>
 <section class="panel ledger"><h2>本次更正记录</h2>${d.adjustments.length?d.adjustments.map(x=>`<div class="entry"><strong>${x.child_name} · ${changes().find(r=>r.key===x.category).label}</strong><span>${yuan(x.before_cents)} → ${yuan(x.after_cents)} 元</span><b>＋${yuan(x.diff_cents)}</b></div>`).join(''):'<p class="sub">回到班务首页，为丁续假或核定晚托次数，查看调整前后的差额。</p>'}</section>`
}
function sick(){
 const rows=calls()
 return `<section class="panel"><div class="bar"><h2>${icon('sick')}病缺追踪</h2><button class="link" data-form="11">预览 11 号表 ${arrow}</button></div>
 <p class="sub">2 人病缺，合计 3 个半天时段。待联系 ${rows.filter(r=>!r.connected).length} 人。</p>
 <div class="patients">${rows.map((r,i)=>`<article><div class="bar"><h2><i class="avatar a${i+1}">${r.child_name.slice(-1)}</i>${r.child_name}</h2><span class="pill ${r.connected?'ok':''}">${r.connected?'已接通':'待联系'}</span></div>
 <p>${r.reason} · ${r.am_sick?'全天':'下午'}病假</p>
 <div class="line"><button class="primary" data-call="${i}:yes">模拟接通</button><button class="border" data-call="${i}:no">模拟未接通</button></div>
 <ol>${model.calls[i].map(x=>`<li>林老师 · ${x==='yes'?r.parent_name+'接听，居家休息':'未接通，稍后重拨'}</li>`).join('')}</ol></article>`).join('')}</div>
 <p class="hint">仅模拟登记，不会拨打电话。联系结果会同步到 11 号表，不会改变退费金额。</p></section>`
}
function reports(){
 return `<section class="panel selector"><div class="bar"><h2>${icon('forms')}表格中心</h2><button class="primary" data-action="print">打印 / 另存 PDF</button></div><div class="line choices">${Object.keys(forms).sort().map(k=>`<button class="${model.form===k?'chosen':''}" data-form="${k}">${k} ${forms[k]}</button>`).join('')}</div></section>`
}
function render(){
 const s=snap()
 $('#nav').innerHTML=Object.entries(pages).map(([k,label])=>`<button data-go="${k}" ${page===k?'aria-current="page"':''}>${label}</button>`).join('')
 $('#app').innerHTML=`<div class="bar context"><div><strong>${s.day.class_name}</strong> <span>林老师</span></div><span>2026 年 9 月 25 日　周五</span><em>虚构演示</em></div>`+
 (page==='home'?hero()+'<div class="split">'+roster()+fees()+'</div>'+quick():page==='refund'?refund():page==='sick'?sick():reports())
 $('#sheet').innerHTML=page==='forms'?window.renderForm(model.form,s,calls()):''
 document.body.classList.toggle('report',page==='forms')
 document.title='幼见明天 · '+(page==='forms'?forms[model.form]:pages[page])
 try{sessionStorage.setItem(store,JSON.stringify(model))}catch{}
}
function go(k){
 if(location.hash!=='#'+k)location.hash=k
 else route()
}
function route(){
 const hash=location.hash.slice(1)
 page=Object.hasOwn(pages,hash)?hash:'home'
 render()
 window.scrollTo(0,0)
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button')
 if(!b)return
 const {go:tab,action,call,form}=b.dataset
 if(tab)return go(tab)
 if(form){model.form=form;return go('forms')}
 if(action==='reset')return $('#resetDialog').showModal()
 if(action==='cancel')return $('#resetDialog').close()
 if(action==='restart'){$('#resetDialog').close();model=blank();return go('home')}
 if(action==='next'){if(model.step===3)return go('refund');model.step++}
 if(action==='back')model.step=Math.max(0,model.step-1)
 if(action==='print')return window.print()
 if(call){const [i,v]=call.split(':');model.calls[i].push(v)}
 render()
})
window.addEventListener('hashchange',route)
route()
})()
