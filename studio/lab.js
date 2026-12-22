// Studio pages share the existing local API and GPU queue.
const labTabs=['Reports','Dataset audit','Adapters','Queue','Hardware','Storage','Updates']
let labTab='Reports',catalog={}
const labBtn=(id,label)=>`<button type="button" class="compact" id="${id}">${label}</button>`
const labChoices=(items,value)=>items.map(([id,text])=>`<option value="${esc(id)}" ${id===value?'selected':''}>${esc(text)}</option>`).join('')
const labSelect=(id,label,items,value)=>`<label>${label}<select id="${id}">${labChoices(items,value)}</select></label>`
const named=items=>items.map(x=>[x,x])
const systemLight=matchMedia('(prefers-color-scheme: light)')
function appearance(){
 const mode=localStorage.theme||'Dark'
 const light=mode==='Light'||mode==='System'&&systemLight.matches
 document.body.classList.toggle('day',light)
 const colors={Amber:['#ffba64','#904800'],Ocean:['#82ccff','#07599c'],Mint:['#77e4be','#00694f'],Violet:['#c2aaff','#6439ac']}
 document.body.style.setProperty('--key',(colors[localStorage.accent]||colors.Amber)[+light])
}
appearance()
systemLight.addEventListener('change',()=>{appearance();if($('.monitorTabs'))monitor()})
function preferences(){
 return '<section class="panel stack"><h2>Workspace</h2><p>Saved automatically in this browser.</p><div class="fields">'+
 select('Appearance','theme',['Dark','Light','System'],localStorage.theme||'Dark')+
 select('Accent','accent',['Amber','Ocean','Mint','Violet'],localStorage.accent||'Amber')+
 select('Open Studio on','landing',Object.keys(nav),localStorage.landing||'Monitor')+
 select('Controls','controls',['Beginner','Advanced'],localStorage.experience==='simple'?'Beginner':'Advanced')+
 '</div></section><section class="panel stack"><h2>New songs</h2><p>Imported settings and retakes keep their own values.</p>'+
 select('Default length in seconds','defaultLength',['30','60','90','120','180','240'],localStorage.defaultLength||'30')+
 check('Live audio on new Flash songs','defaultLiveAudio',localStorage.defaultLiveAudio==='true')+
 (state?.components?.vulkan?check('Use Vulkan FP16 for new Flash songs','defaultVulkan',localStorage.defaultVulkan==='true'):'')+
 select('Default audio worker VRAM budget (GiB)','defaultAudioMemory',['4','6','8.5','10','12','16','24'],localStorage.defaultAudioMemory||'8.5')+
 check('Also save a 320 kbps MP3','defaultMP3',localStorage.defaultMP3==='true')+'</section>'
}
function modeButton(){
 if(!$('#experience')){
  const b=document.createElement('div')
  b.id='experience';b.className='segments';$('header').append(b)
  for(const [id,text] of [['simple','Beginner'],['expert','Advanced']]){
   const item=document.createElement('button')
   item.type='button';item.textContent=text;item.dataset.mode=id
   item.title=id==='simple'?'Show essential controls with guidance. All values stay active.':'Show all training and sampling controls.'
   item.onclick=()=>{localStorage.experience=id;modeButton()}
   b.append(item)
  }
 }
 const simple=localStorage.experience==='simple'
 document.body.classList.toggle('simple',simple)
 for(const b of $('#experience').children)b.setAttribute('aria-pressed',String((b.dataset.mode==='simple')===simple))
 if($('[name=controls]'))$('[name=controls]').value=simple?'Beginner':'Advanced'
 const hints={
  Training:'Choose a dataset and target, then review the estimated steps before starting. Use Advanced to tune individual parameters.',
  Generate:'Choose a model, describe the sound and add lyrics or select instrumental. Check the duration before generating.',
  Datasets:'Create a dataset, add tracks and review the captions and lyrics before training.',
  Monitor:'Live shows the current task. Open Queue to manage waiting jobs or Log to troubleshoot.',
  Library:'Search by title, play a song or use its settings to start a new version.'}
 if(simple&&hints[page]&&!$('#guide')&&$('#view .title')){
  $('#view .title').insertAdjacentHTML('afterend','<p id="guide">'+hints[page]+' Hidden settings stay active.</p>')
 }
}
document.addEventListener('invalid',e=>{
 if(document.body.classList.contains('simple')&&!e.target.getClientRects().length){
  localStorage.experience='expert';modeButton()
  for(let n=e.target.parentElement;n;n=n.parentElement)if(n.tagName==='DETAILS')n.open=true
 }
},true)
let monitorTab='live'
function monitorTabs(){
 return '<div class="segments monitorTabs">'+['live','queue','log'].map((id,i)=>'<button type="button" data-monitor="'+id+'">'+['Live','Queue','Log'][i]+'</button>').join('')+'</div>'
}
function monitorLayout(){
 const tabs=$('.monitorTabs')
 if(!tabs)return
 const q=state.queue||{}
 tabs.children[1].textContent='Queue ('+(q.pending?.length||0)+')'+(q.hold?' · Held':'')
 for(const b of tabs.children){
  b.setAttribute('aria-pressed',String(b.dataset.monitor===monitorTab))
  b.onclick=()=>{monitorTab=b.dataset.monitor;monitorLayout();if(monitorTab==='live')monitor()}
 }
 const live=monitorTab==='live'
 $('#queueDisplay').hidden=monitorTab!=='queue'
 $('#monitorLog').hidden=monitorTab!=='log'
 $('#livePane').hidden=!live
 const busy=state.job.action&&!['Training','External run'].includes(state.job.action)
 $('#runPane').hidden=!!busy
 $('#taskPane').hidden=!busy||!!state.render_progress||state.job.action==='Installing'
 const step=state.job.action==='YuE2'&&state.log.trim().split('\n').at(-1)?.match(/^YuE2 synthesis: (\d+)\/(\d+) steps$/)
 if(step&&!$('#taskPane').hidden){
  $('#taskPane').innerHTML=meter('YuE2 synthesis',step[1]+' / '+step[2]+' steps',100*step[1]/step[2])
 }else if(!$('#taskPane').hidden)$('#taskPane').textContent=state.job.action+' · '+(state.log.trim().split('\n').at(-1)||'Starting…').slice(-180)
}
function persistentPlayer(){
 if($('#nowPlaying'))return
 document.body.insertAdjacentHTML('beforeend',`<section id="nowPlaying" hidden><strong></strong><audio controls></audio><button type="button" aria-label="Close player">Close</button></section>`)
 const dock=$('#nowPlaying'),p=dock.querySelector('audio')
 dock.querySelector('button').onclick=()=>{p.pause();p.removeAttribute('src');dock.hidden=true;document.body.classList.remove('listening')}
 document.addEventListener('play',e=>{
  if(e.target!==p&&e.target.tagName==='AUDIO'&&!dock.hidden)dock.querySelector('button').click()
 },true)
}
function playList(){
 const list=libraryResults.slice()
 if(!list.length)throw Error('No matching songs.')
 const next=()=>{
  const song=list.shift()
  if(song)return pinSong(song,'/file?id='+url(song.id),0,next)
 }
 return next()
}
function pinSong(f,source,pos=0,next=null){
 const dock=$('#nowPlaying'),p=dock.querySelector('audio')
 dock.hidden=false;document.body.classList.add('listening')
 dock.querySelector('strong').textContent=songTitle(f)||f.id
 p.onended=next;p.src=source;p.currentTime=pos;return p.play()
}
function songTools(f,i){
 const m=catalog[f.id]||{},parent=f.settings?.retake?.id||f.settings?.version_of
 return `<div class="row">${btn('pinMusic:'+i,'Play across pages','','compact')}${btn('starMusic:'+i,m.favorite?'★ Favorite':'☆ Favorite','','compact')}<span>${esc(m.playlist||'')} ${m.stars?'★ '+m.stars+'/5':''}</span></div>
 <details><summary>Playlist, tags &amp; versions</summary><div class="stack">
 <label>Playlist<input class="playlist" maxlength="100" value="${esc(m.playlist||'')}"></label><label>Tags<input class="tags" maxlength="200" value="${esc(m.tags||'')}"></label>
 <label>Rating<select class="rating">${opt(['0','1','2','3','4','5'],String(m.stars||0))}</select></label>
 ${btn('saveMusic:'+i,'Save details','','compact')}
 ${files.filter(x=>x.id===parent||x.settings?.retake?.id===f.id||x.settings?.version_of===f.id||x.id!==f.id&&parent&&(x.settings?.retake?.id===parent||x.settings?.version_of===parent)||x.id!==f.id&&f.settings?.family&&x.settings?.family===f.settings.family||x!==f&&x.settings?.options?.score&&x.settings.options.score===f.settings?.options?.score).map(x=>btn('pinMusic:'+files.indexOf(x),esc((x.id===parent?'Original · ':'')+(songTitle(x)||x.id)),'','compact')).join('')||'<p>No linked versions.</p>'}
 </div></details>`
}
async function musicAction(a,i,b){
 const f=files[i],card=b.closest('[data-song]')
 if(a==='pinMusic'){
  const p=card.querySelector('.audition audio')
  return pinSong(f,files.indexOf(f)===+card.dataset.song?p.src:'/file?id='+url(f.id),files.indexOf(f)===+card.dataset.song?p.currentTime:0)
 }
 const prev=catalog[f.id]||{}
 const d=a==='starMusic'?{...prev,id:f.id,favorite:!prev.favorite}:{id:f.id,favorite:!!prev.favorite,playlist:card.querySelector('.playlist').value.trim(),tags:card.querySelector('.tags').value.trim(),stars:+card.querySelector('.rating').value}
 await api('lab/music',d);catalog[f.id]=d
 card.querySelector('.songTools').innerHTML=songTools(f,+i)
 updateLists();$('#findSong').dispatchEvent(new Event('input'));toast('Saved')
}
const labTime=t=>new Date(t*1000).toLocaleString()
const gib=n=>(n/2**30).toFixed(2)+' GiB'
async function labPage(){
 view.innerHTML=title('Studio tools','Training diagnostics, library storage and system controls')+`<div class="row labTabs">${labTabs.map(x=>`<button type="button" class="${x===labTab?'primary':''}">${x}</button>`).join('')}</div><div class="stack" id="labBody"></div>`
 for(const b of document.querySelectorAll('.labTabs button'))b.onclick=()=>{labTab=b.textContent;return labPage()}
 const body=$('#labBody')
 const panel=(name,html)=>`<section class="panel stack"><h2>${name}</h2>${html}</section>`
 if(labTab==='Reports'){
  if(!state.jobs.length){body.innerHTML=panel('Training reports','Train a model to see validation and exposure.');return}
  body.innerHTML=panel('Training report',labSelect('reportRun','Run',named(state.jobs),run)+'<div class="stack" id="reportOut"></div>')
  const update=async()=>{
   const n=$('#reportRun').value,out=$('#reportOut')
   out.textContent='Reading training history…'
   try{
    const r=await api('lab/report?n='+url(n))
    if(!out.isConnected||$('#reportRun').value!==n)return
    out.innerHTML=`<div class="row">${labBtn('reportSave','Save report JSON')}${labBtn('recipeSave','Share training recipe')}${labBtn('printReport','Print / PDF')}</div>
    <p>Recipe exports omit filenames, paths, prompts, trigger and lyrics. Import in Training. Review before running.</p>
    ${r.trials?.length?'<h3>Trials by lowest validation loss</h3>'+r.trials.map(t=>line(esc(t.name)+' · rank '+t.rank+' · LR '+t.lr,t.loss.toFixed(5))).join(''):''}
    <div class="fields">${line('Best held-out loss',r.best?r.best.loss.toFixed(5)+' · epoch '+r.best.epoch:'No validation')}${line('Peak GPU',r.peak.toFixed(2)+' GiB')}${line('Gradient overflows',r.overflows)}</div>
    ${[r.train,r.refit].filter(Boolean).map((m,i)=>`<h3>${i?'Refit':'Training'} · ${esc(m.basis||'')}</h3><div class="fields">${Object.entries(m).filter(([k,v])=>k!=='basis'&&v!=null).map(([k,v])=>line(k,v)).join('')}</div>`).join('')}
    <p>R_song measures average draws per prepared track or clip. R_sec averages audio exposure. R_cap uses distinct configured captions. D uses peak LR × steps × alpha/rank. Scheduled D sums logged rates. These are comparison aids, not quality scores.</p>
    <details><summary>Validation by epoch</summary>${r.validation.map(e=>line('Epoch '+e.epoch,e.loss.toFixed(5))).join('')}</details>
    <h3>Checkpoint auditions</h3>${r.samples.map(x=>`<label>${esc(x.label)} ${x.metrics?.seconds?esc(x.metrics.seconds+'s · RMS '+x.metrics.rms+' dBFS · peak '+x.metrics.peak+' · '+x.metrics.quiet+'% quiet'):''}<audio controls preload="none" src="/file?id=${url(x.id)}"></audio></label>`).join('')||'<p>Enable listening samples in LM training to compare checkpoints with the same prompt and seed.</p>'}`
    $('#reportSave').onclick=()=>exportSettings('report',{...r,samples:r.samples.map(({label,metrics})=>({label,metrics}))})
    $('#recipeSave').onclick=()=>exportSettings('training',{...r.recipe,statistics:r.train,hardware:r.hardware,samples:false})
    $('#printReport').onclick=()=>window.print()
   }catch(e){out.textContent=e.message}
  }
  $('#reportRun').onchange=update;await update()
 }else if(labTab==='Dataset audit'){
  body.innerHTML=panel('Recording quality',labSelect('auditSet','Dataset',named(state.datasets),dataset)+`<p>Inspect original audio for silence, clipping risk, duplicates and lyric density. Suggested voice and language groups use annotations and text. Review uncertain labels before balancing.</p>${labBtn('scanMusic','Scan recordings')}<div id="auditOut" class="stack"></div>`)
  $('#auditSet').onchange=()=>$('#auditOut').replaceChildren()
  $('#scanMusic').onclick=async()=>{
   const n=$('#auditSet').value,out=$('#auditOut')
   out.textContent='Reading audio locally…'
   const [rows,checks]=await Promise.all([api('tracks?n='+url(n)),api('lab/audit?n='+url(n))])
   if(!out.isConnected||n!==$('#auditSet').value)return
   out.innerHTML=checks.map((x,i)=>`<details><summary>${esc(x.name)} · ${esc(x.voice)} / ${esc(x.language)} · ${esc(x.flags.join(', ')||'No flags')}</summary>
   <div class="stack"><p>${esc(rows[i].caption)}</p><div class="fields"><label>Voice group<select class="voiceGroup">${opt(['unknown','male','female','duet','instrumental'],x.voice)}</select></label><label>Language group<input class="langGroup" maxlength="7" value="${esc(x.language)}"></label></div><label>Alternate captions · one per line<textarea rows="3">${esc((rows[i].alternatives||[]).join('\n'))}</textarea></label>
   <button type="button" data-alt="${i}">Save groups &amp; captions</button></div></details>`).join('')||'Empty dataset'
   for(const b of out.querySelectorAll('[data-alt]'))b.onclick=async()=>{await api('lab/captions?n='+url(n)+'&i='+b.dataset.alt+'&sha='+url(rows[+b.dataset.alt].sha256)+'&voice='+url(b.parentElement.querySelector('.voiceGroup').value)+'&language='+url(b.parentElement.querySelector('.langGroup').value),b.parentElement.querySelector('textarea').value.split('\n').map(x=>x.trim()).filter(Boolean));toast('Groups and captions saved')}
  }
 }else if(labTab==='Adapters'){
  const [inventory,dit]=await Promise.all([api('files'),api('adapters')])
  if(!body.isConnected)return
  const lm=inventory.filter(x=>x.id.endsWith('.safetensors')).map(x=>[x.id,x.id])
  body.innerHTML=panel('Compatibility inspector',labSelect('inspectFile','Local adapter',[...lm,...dit.map(x=>[x.id,x.id])])+labBtn('inspectNow','Inspect tensor layout')+'<pre id="layout"></pre>')+panel('Combine LM adapters',`<p>Creates independent weights by concatenating matching Flash LM modules. The original files stay untouched. Combined rank cannot exceed 256. DiT weights use a separate format.</p>
  ${labSelect('mixA','First adapter',lm)}${labSelect('mixB','Second adapter',lm,lm[1]?.[0])}
  <div class="fields">${num('First strength','mixLeft',.5,0,2,.05)}${num('Second strength','mixRight',.5,0,2,.05)}</div>
  ${input('New adapter name','mixName','','maxlength=56')}${labBtn('blendNow','Save mixed adapter')}`)
  $('#inspectNow').onclick=async()=>$('#layout').textContent=JSON.stringify(await api('lab/inspect?id='+url($('#inspectFile').value)),null,2)
  $('#blendNow').onclick=async()=>{const name=await api('lab/mix',{left:$('#mixA').value,right:$('#mixB').value,a:+$('[name=mixLeft]').value,b:+$('[name=mixRight]').value,name:$('[name=mixName]').value});toast('Saved '+name);await labPage()}
 }else if(labTab==='Queue'){
  const q=(await api('status')).queue,night=q.night||{}
  if(!body.isConnected)return
  const jobs=[...q.pending,...q.history.slice(-25).reverse()]
  body.innerHTML=panel('Overnight settings',`${q.shutdown_at?'<p>Shutdown scheduled for '+labTime(q.shutdown_at)+'. Save with shutdown unchecked to cancel.</p>':''}
   <p>New jobs wait behind a scheduled first job. Training retries use the saved run. Duplicating training uses the current dataset and a new name. Failed generations can retry once. Check disk space before leaving.</p>
   ${num('Pause queue below (GiB)','reserve',night.reserve||5,5,500)}${check('Retry failed generations once, then hold on errors','nightRetry',night.retry)}${check('Shut down after a successful queue','nightShutdown',night.shutdown)}
   <div class="row">${labBtn('setNight','Save overnight settings')}${labBtn('refreshQueue','Refresh')}</div>`)+panel('Waiting and recent jobs',jobs.map((j,i)=>{
   const pending=i<q.pending.length
   return `<div class="stack line"><strong>${esc(j.title||j.name)} · ${pending?(j.after?labTime(j.after):'Waiting'):j.result===0?'Finished':'Stopped'}</strong>
    <div class="row">${(pending?['up','down','time','copy','remove']:j.result===0?['copy']:['retry','copy']).map(a=>`<button type="button" class="compact" data-queue="${i}" value="${a}">${({up:'Move up',down:'Move down',time:'Schedule',copy:'Duplicate',retry:'Retry',remove:'Remove'})[a]}</button>`).join('')}</div></div>`
  }).join('')||'Queue empty')
  $('#refreshQueue').onclick=labPage
  $('#setNight').onclick=async()=>{
   const off=$('[name=nightShutdown]').checked
   if(off&&!confirm('Shut down this PC two minutes after a successful queue? Save other work before leaving.'))return
   await api('lab/night?reserve='+Number($('[name=reserve]').value)+'&retry='+$('[name=nightRetry]').checked+'&shutdown='+off,{})
   toast('Queue settings saved')
  }
  for(const b of body.querySelectorAll('[data-queue]'))b.onclick=async()=>{
   const j=jobs[+b.dataset.queue],a=b.value
   let when=0
   if(a==='time'){
    const value=prompt('Local start time, YYYY-MM-DD HH:MM. Leave blank for now.')
    if(value===null)return
    if(value){when=Date.parse(value.replace(' ','T'))/1000;if(!Number.isFinite(when))throw Error('Invalid date')}
   }
   if(['retry','copy','remove'].includes(a)&&!confirm(b.textContent+' '+(j.title||j.name)+'?'))return
   await api('lab/job?key='+url(j.name)+'&action='+a+'&when='+when,{})
   await labPage()
  }
 }else if(labTab==='Hardware'){
  const g=state.gpu||{},result=await api('lab/probe')
  if(!body.isConnected)return
  const tests=state.queue.history.filter(j=>j.title?.startsWith('Speed test ·')&&j.result===0).slice(-6)
  const fastest=tests.slice(-2).sort((a,b)=>(a.finished-a.started)-(b.finished-b.started))[0]
  body.innerHTML=panel('Hardware wizard',`${line('Device',g.name||'Unavailable')}${line('VRAM',g.total?(g.total/1024).toFixed(1)+' GiB':'Unknown')}
   ${line('Native compute',state.gpu?.name?.includes('2080')?'FP16 · no native BF16':'Run the precision check below')}${labBtn('precision','Check CUDA precision')}<div id="precisionOut"></div><p>The Studio renderer uses staged FP16. Training → Benchmark measures full and adaptive gradient checkpointing on your selected dataset and checks loss consistency before recommending a mode.</p>
   <div class="row">${btn('page:Training','Training benchmark')}${labBtn('speedTest','Benchmark generation')}</div>
   <p>Generation tests queue a 15-second Flash song and a matching LvW preview when installed. Times include loading and queue completion checks.</p>
   ${tests.map(j=>line(esc(j.title),(j.finished-j.started).toFixed(1)+' s')).join('')}
   \${fastest?line('Fastest recent preview',esc(fastest.title)):''}
   <h3>Tokenizer comparison</h3><p>Start from Training. Lower frozen-model music loss indicates more predictable tokens for these prompts. It does not measure sound quality.</p>
   ${(result.results||[]).map(r=>line(esc(r.tokenizer),r.music_loss.toFixed(4)+' loss · '+r.peak+' GiB')).join('')}`)
  $('#precision').onclick=async()=>{
   const out=$('#precisionOut'),r=await api('lab/precision',{})
   out.textContent=r.name+' · CUDA '+r.cuda+' · '+r.total+' GiB · Native BF16 '+(r.bf16?'yes':'no')+' · '+r.advice
  }
  $('#speedTest').onclick=async()=>{if(confirm('Queue short generation benchmarks now?')){await api('lab/speed',{});await show('Monitor')}}
 }else if(labTab==='Storage'){
  body.textContent='Counting local files…'
  const d=await api('lab/space')
  if(!body.isConnected)return
  const choices=Object.entries(d.groups)
  body.innerHTML=panel('Disk space · '+gib(d.free)+' free',Object.entries(d.areas).map(([k,v])=>line(esc(k),gib(v))).join(''))+panel('Remove local files',`<p>Removing resume state prevents continuation. Removing epoch weights affects checkpoint comparisons. Optional models can be downloaded again in Settings. Deletion is permanent.</p>`+choices.map(([k,v],i)=>`<div class="between"><span>${esc(k)} · ${gib(v)}</span>${labBtn('removeGroup'+i,'Remove')}</div>`).join(''))
  choices.forEach(([k,v],i)=>$('#removeGroup'+i).onclick=async()=>{
   if(prompt('Permanently remove '+k+' ('+gib(v)+')? Type DELETE to confirm.')!=='DELETE')return
   await api('lab/clean?key='+url(k)+'&expected='+v,{});await labPage()
  })
 }else{
  body.innerHTML=panel('Model manager',`<p>Check installed models when Studio opens and every six hours while it stays open. Only compatible weight files can be updated. Studio keeps the tested version for rollback.</p>
 <label class="row"><input type="checkbox" id="autoModels">Automatic checks and in-app notices</label>
 <label class="row"><input type="checkbox" id="desktopModels">Desktop notifications while Studio is open</label><div class="row">${labBtn('checkHF','Check Hugging Face')}${btn('page:Settings','Install components')}</div><div class="stack" id="hfList"></div>${labBtn('discoverHF','Discover tagged releases')}<div class="stack" id="releaseList"></div>`)+panel('Studio updater',`<a href="https://github.com/ThuGie/Flash-LoRA-Studio/blob/main/CHANGELOG.md" target="_blank" rel="noopener">Read the full changelog</a><p>Official Git clones only. Changes require restarting Studio. Rollback restores the previous tracked code without changing your music.</p>${labBtn('checkGit','Check GitHub')}<div id="gitInfo" class="stack"></div>`)
  setupModelChecks()
  $('#discoverHF').onclick=async()=>{
   const out=$('#releaseList');out.textContent='Checking adapter and fine-tune tags…'
   const matches=await api('lab/discover')
   out.innerHTML=matches.length?'<p>Community releases · compatibility unverified</p>'+matches.map(id=>`<a href="https://huggingface.co/${esc(id)}" target="_blank" rel="noopener">${esc(id)}</a>`).join(''):'No releases returned. Check your connection.'
  }
  $('#checkGit').onclick=async()=>{
   const out=$('#gitInfo'),d=await api('lab/version?action=check',{})
   out.innerHTML=`<pre>${esc(d.changes||'Up to date')}</pre>${d.head!==d.latest?labBtn('gitUpdate','Apply verified fast-forward'):''}${d.previous?labBtn('gitBack','Return to '+d.previous.slice(0,8)):''}`
   for(const [id,a,sha] of [['gitUpdate','update',d.latest],['gitBack','rollback',d.previous]])if($('#'+id))$('#'+id).onclick=async()=>{
    if(!confirm('Change tracked code to '+sha+' and hold the queue for restart?'))return
    await api('lab/version?action='+a+'&expected='+sha,{});out.textContent='Restart Studio, then resume the queue.'
   }
  }
 }
}
let modelRows=[],checkingModels=null,nextModelCheck=0,updatingKey=''
function updateNotices(){
 const changes=modelRows.filter(r=>state?.components?.[r.key]&&r.latest&&r.latest!==r.pin&&localStorage['ack-'+r.key]!==r.latest)
 const weights=changes.filter(r=>Object.keys(r.changed).length&&!r.blocked.length)
 let b=$('#modelAlerts')
 if(!b){
  b=document.createElement('button');b.id='modelAlerts';b.className='compact'
  b.onclick=()=>{labTab='Updates';return show('Tools')}
  $('header').append(b)
 }
 b.hidden=!changes.length
 b.textContent=weights.length?weights.length+' model update'+(weights.length===1?'':'s'):changes.length+' repository change'+(changes.length===1?'':'s')
 b.title='Review new Hugging Face revisions in Tools → Updates'
 for(const r of changes){
  if(localStorage['seen-'+r.key]===r.latest)continue
  const message=extras[r.key][0]+(weights.includes(r)?' has new weights.':r.blocked.length?' needs compatibility review.':' repository changed. Installed weights are current.')
  toast(message+' Open Tools → Updates.')
  if(localStorage.desktopModels==='yes'&&window.Notification?.permission==='granted'){
   try{const note=new Notification('Flash Studio',{body:message,tag:r.key});note.onclick=()=>{window.focus();b.click()}}catch{}
  }
  localStorage['seen-'+r.key]=r.latest
 }
}
function modelTick(){
 if(!state)return
 if(state.job.action==='Updating')updatingKey=state.job.name
 else if(updatingKey){
  const key=updatingKey;updatingKey=''
  toast(state.exit?'Model update failed. See Monitor.':extras[key][0]+' updated.',!!state.exit)
  nextModelCheck=0
 }
 if(!checkingModels&&Date.now()>=nextModelCheck&&localStorage.modelAuto!=='off')checkModels().catch(()=>{})
}
async function checkModels(force=false){
 if(checkingModels)return checkingModels
 nextModelCheck=Date.now()+900000
 checkingModels=api('lab/models?force='+force).then(rows=>{
  modelRows=rows
  if(rows.every(r=>r.latest))nextModelCheck=Date.now()+21600000
  updateNotices();paintModels()
 }).finally(()=>{checkingModels=null})
 return checkingModels
}
function paintModels(){
 const out=$('#hfList')
 if(!out)return
 out.innerHTML=modelRows.map(r=>{
  const installed=state.components[r.key],changes=Object.keys(r.changed),bytes=Object.values(r.changed).reduce((a,v)=>a+v.size,0)
  const status=!r.latest?'Check unavailable':r.blocked.length?'Release needs a Studio compatibility update':changes.length?'New weights · '+(bytes/1048576).toFixed(1)+' MiB':r.latest===r.pin?'Current':'Repository changed · same weights'
  const note=r.key==='lvw'&&r.extra.includes('refine.safetensors')?'The optional refinement requires Apple MLX streaming. The NVIDIA renderer uses the merged DiT.':''
  return `<section class="stack modelItem"><div class="between"><strong>${esc(extras[r.key][0])}</strong><span>${esc(status)}</span></div>
  <p>${installed?'Installed':'Tested revision'} ${r.pin.slice(0,8)} · <a target="_blank" rel="noopener" href="https://huggingface.co/${esc(r.repo)}/commits/main">Release history ${r.latest.slice(0,8)}</a></p>
  ${note?'<p>'+note+'</p>':''}${changes.length?'<p>'+changes.map(esc).join(', ')+'</p>':''}
  <div class="row">
  ${!installed?btn('page:Settings','Install in Settings','','compact'):changes.length&&!r.blocked.length&&r.latest?labBtn('apply-'+r.key,'Update weights'):''}
  ${r.pin!==r.baseline?labBtn('restore-'+r.key,'Restore tested version'):''}
  ${installed&&r.latest&&r.pin!==r.latest&&localStorage['ack-'+r.key]!==r.latest?labBtn('ack-'+r.key,'Dismiss this revision'):''}</div></section>`
 }).join('')
 for(const r of modelRows){
  const ack=$('#ack-'+r.key)
  if(ack)ack.onclick=()=>{localStorage['ack-'+r.key]=r.latest;updateNotices();paintModels()}
  for(const back of [false,true]){
   const b=$('#'+(back?'restore-':'apply-')+r.key)
   if(b)b.onclick=async()=>{
    if(!confirm(back?'Switch back to the original tested weights?':'Install community weights for '+extras[r.key][0]+'? Studio verifies the checksum and tensor layout. Sound quality may change. The original weights stay available.'))return
    b.disabled=true
    try{
     await api('lab/model-update?key='+url(r.key)+'&revision='+(back?r.pin:r.latest)+'&rollback='+back,{})
     if(back){await checkModels(true);toast('Restored tested version.')}
     else{updatingKey=r.key;await show('Monitor')}
    }finally{b.disabled=false}
   }
  }
 }
}
function setupModelChecks(){
 const auto=$('#autoModels'),desktop=$('#desktopModels')
 auto.checked=localStorage.modelAuto!=='off'
 auto.onchange=()=>{localStorage.modelAuto=auto.checked?'on':'off';if(auto.checked)return checkModels()}
 desktop.checked=localStorage.desktopModels==='yes'&&window.Notification?.permission==='granted'
 desktop.onchange=async()=>{
  if(desktop.checked&&(!window.Notification||await Notification.requestPermission()!=='granted')){
   desktop.checked=false;toast('Desktop notifications unavailable. In-app alerts still work.')
  }
  localStorage.desktopModels=desktop.checked?'yes':'no'
 }
 $('#checkHF').onclick=async e=>{
  const b=e.currentTarget;b.disabled=true;b.textContent='Checking…'
  try{await checkModels(true)}finally{b.disabled=false;b.textContent='Check Hugging Face'}
 }
 if(modelRows.length)paintModels()
 else if(auto.checked)checkModels().catch(()=>toast('Could not check model updates. Try again later.'))
}
