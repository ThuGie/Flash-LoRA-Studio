const $=q=>document.querySelector(q),view=$('#view'),esc=s=>String(s??'').replace(/[&<>"']/g,x=>'&#'+x.charCodeAt(0)+';'),url=encodeURIComponent,icon=n=>`<i data-lucide="${n}"></i>`
const nav={Monitor:'activity',Datasets:'library',Stems:'split',Analyzer:'scan-line',Training:'sliders-horizontal',Generate:'audio-lines',Library:'folder-open',Settings:'settings-2'}
let ditFiles=[],selectedDit=''
let page='Monitor',state,run='',dataset='',phase='final',rows=[],idx=0,files=[],toastId,dirty=false,chosen='',draft=null
function toast(s,bad=false){let t=$('#toast');t.hidden=false;t.className=bad?'bad':'';t.textContent=s;clearTimeout(toastId);toastId=setTimeout(()=>t.hidden=true,7000)}
async function api(path,body){
 const res=await fetch('/'+path,body===undefined?{}:{method:'POST',headers:{'X-Studio':'local',...(body instanceof FormData?{}:{'Content-Type':'application/json'})},body:body instanceof FormData?body:JSON.stringify(body)})
 const data=await res.json();if(!res.ok)throw Error(typeof data.detail==='string'?data.detail:JSON.stringify(data.detail));return data
}
window.onunhandledrejection=e=>toast(e.reason.message,true)
function icons(){lucide.createIcons()}
const opt=(a,k)=>a.map(x=>`<option ${x===k?'selected':''}>${esc(x)}</option>`).join('')
const btn=(a,t,i='',cl='')=>`<button type="button" class="${cl}" data-action="${a}">${i?icon(i):''}${t}</button>`
const title=(t,p='',a='')=>`<div class="title"><div><h1>${esc(t)}</h1><p>${esc(p)}</p></div><div class="row">${a}</div></div>`
const line=(a,b)=>`<div class="line between"><span class="muted">${a}</span><span>${esc(b)}</span></div>`
const input=(label,k,v='',attrs='',type='text')=>`<label>${label}<input type="${type}" name="${k}" value="${esc(v)}" ${attrs}></label>`
const num=(l,k,v,min,max,step='1')=>input(l,k,v,`required min="${min}" max="${max}" step="${step}"`,'number')
const area=(l,k,v,n)=>`<label class="wide">${l}<textarea name="${k}" rows="${n}">${esc(v)}</textarea></label>`
const select=(l,k,a,v)=>`<label>${l}<select name="${k}">${opt(a,v)}</select></label>`
const check=(l,k,v)=>`<label class="row"><input type="checkbox" name="${k}" ${v?'checked':''}>${l}</label>`
const submit=(t,i)=>`<button class="primary" type="submit">${icon(i)}${t}</button>`
const time=s=>s>=3600?Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m':Math.floor(s/60)+'m '+Math.round(s%60)+'s'
const meter=(t,a,v)=>`<div class="resource"><div class="between"><span class="muted">${t}</span><span>${esc(a)}</span></div><progress value="${v}" max="100"></progress></div>`
const stat=(l,v)=>`<div><span class="muted">${l}</span><div class="stat">${v}</div></div>`
function chart(series){
 const c=$('canvas');if(!c||!c.clientWidth)return
 const w=c.clientWidth,h=c.clientHeight,d=devicePixelRatio,ctx=c.getContext('2d')
 c.width=w*d;c.height=h*d;ctx.scale(d,d)
 let all=series.flat(),xs=all.map(p=>p[0]),ys=all.map(p=>p[1])
 if(!all.length){ctx.fillStyle='#a3a6ae';ctx.fillText('Waiting for the first update',20,60);return}
 let min=Math.min(...ys)-.02,max=Math.max(...ys)+.02,end=Math.max(2,...xs)
 const start=Math.min(1,...xs)
 let X=x=>44+(x-start)*(w-62)/(end-start),Y=y=>12+(max-y)*(h-43)/(max-min)
 ctx.font='11px Inter';ctx.fillStyle='#a3a6ae'
 for(let i=0;i<5;i++){let y=min+(max-min)*i/4;ctx.fillText(y.toFixed(2),0,Y(y)+4);ctx.strokeStyle='#32353a';ctx.beginPath();ctx.moveTo(44,Y(y));ctx.lineTo(w-16,Y(y));ctx.stroke()}
 ctx.textAlign='center'
 for(let i=start;i<=end;i+=Math.ceil(end/(w<460?5:10)))ctx.fillText(i,X(i),h-6)
 series.forEach((s,j)=>{if(!s.length)return;ctx.beginPath();ctx.strokeStyle=ctx.fillStyle=['#ffba64','#83c0ff'][j];ctx.lineWidth=2.3;ctx.lineJoin='round';s.forEach(([x,y])=>ctx.lineTo(X(x),Y(y)));ctx.stroke();if(s.length<35)for(let [x,y] of s){ctx.beginPath();ctx.arc(X(x),Y(y),3.3,0,7);ctx.fill()}})
 c.onmousemove=e=>{let k=Math.round(start+(e.offsetX-44)*(end-start)/(w-62));c.title='Epoch '+k+'  '+series.map(s=>s.find(p=>p[0]===k)?.[1]?.toFixed(4)).filter(Boolean).join(' / ')}
}
function monitor(){
 if(!state.jobs.length){
  if($('#log'))$('#log').textContent=state.log
  const activity=state.job.action||state.last?.action
  $('#overview').innerHTML=queueCard(state)+(activity?title(activity+(state.job.action?' in progress':state.exit?' failed':' finished'),state.log.trim().split('\n').at(-1)?.slice(-160)||'Waiting for progress',btn('page:Training','Training','sliders-horizontal')):title('Start with your music','Create a dataset, add tracks and choose a training target.',btn('page:Datasets','Open datasets','library','primary')))
  return
 }
 const s=state,g=s.gpu,ev=s.events,val=ev.filter(e=>e.held?.length),best=val.at(-1)?.best_epoch
 const refit=!!(s.config.refit&&val.length&&!s.config.dit_only)
 const fin=ev.some(e=>e.phase==='final'||e.completed==='final')||(refit&&ev.some(e=>e.completed==='train'))
 const steps=ev.filter(e=>e.step&&((e.phase==='final')===fin)),last=steps.at(-1)
 const allSongs=phase==='final'||(!val.length&&!refit&&ev.some(e=>e.held&&!e.held.length))
 const epochs=allSongs?ev.filter(e=>e.held&&!e.held.length):val
 let total=last?.total||0,k=last?.step||0,p=total?100*k/total:0,active=['External run','Training'].includes(s.job.action)&&s.job.name===run,done=ev.some(e=>e.completed===(fin?'final':'train')),eta=(total-k)*steps.slice(-8).reduce((a,e)=>a+e.seconds,0)/Math.min(steps.length,8)
 let loss=epochs.map(e=>[e.epoch,e.train]),held=epochs.filter(e=>e.held.length).map(e=>[e.epoch,e.held.reduce((a,b)=>a+b)/e.held.length])
 const liveChart=allSongs===fin||(!fin&&!val.length&&allSongs)
 const partial=liveChart&&!s.config.dit_only&&last&&last.epoch>(loss.at(-1)?.[0]||0)?steps.filter(e=>e.epoch===last.epoch&&Number.isFinite(e.loss)):[]
 if(partial.length)loss.push([last.epoch,partial.reduce((sum,e)=>sum+e.loss,0)/partial.length])
 let rate=last?.lr
 const rendering=active&&s.log.trim().split('\n').at(-1)?.includes(' | ')&&s.log.includes('pipeline |')
 let status=rendering?(k?'Rendering sample':'Rendering baseline'):done?'Completed':s.paused?(active?'Pause requested':'Paused'):active?(k?'Training':'Preparing'):'Idle'
 let controls=s.job.action==='Training'&&active?(s.config.dit_only?(s.paused?btn('resume','Continue DiT','play'):btn('pause','Pause DiT','pause')):btn('pause','Pause after epoch','pause')):!s.job.action&&(!done||s.paused)?btn('resume','Resume','play'):''
 const showJob=s.job.action&&!['Training','External run'].includes(s.job.action)||s.exit||s.log.includes('pipeline |')
 const logMessage=s.log.trim().split('\n').at(-1)?.slice(-200)
 $('#overview').innerHTML=queueCard(state)+`${showJob?`<section class="panel"><div class="between"><h2>${esc(s.exit?'Job failed':s.job.action==='External run'?'Rendering samples':s.job.action||'Last job')}</h2>${btn('page:Library','Open library','folder-open','compact')}</div><p class="file">${esc(logMessage)}</p></section>`:''}<section class="panel"><div class="between"><h2>${esc(run)} · ${esc(state.presets[state.config?.tokenizer||'flash-audiotok-lm'])} <span class="muted">/ ${fin?'All songs':refit||val.length?'Validation run':'Training'}</span></h2><div class="row"><span class="${active||done?'good':'muted'} dot">${status}</span>${controls}</div></div>
 <div class="stats">${stat('Epoch',(last?.epoch||0)+' <span class="muted">/ '+(fin?best||s.config.epochs:s.config.epochs)+'</span>') }${stat('Optimizer step',k+' <span class="muted">/ '+total+'</span>')}${stat(s.config.dit_only?'DiT flow loss':'Music loss',last?.loss.toFixed(4)??'—')}${stat('Time remaining',done?'Finished':active&&eta?'~'+time(eta):active?'Estimating…':'—')}</div>
 <progress value="${done?100:p}" max="100"></progress><div class="between muted"><span>${s.tracks} tracks · Rank ${s.config.rank} · ${s.config.dit_only?'FP32':'FP16'}</span><span>${done&&p<100?'Early stop · ':''}${p.toFixed(1)}% of scheduled steps</span></div></section>
 <div class="grid"><section class="panel"><div class="between"><h2>${icon('chart-no-axes-combined')}Loss by epoch</h2><div class="tabs">${btn('valid','Validation','',allSongs?'':'active')}${btn('final','All songs','',allSongs?'active':'')}</div></div>
 <div class="legend row"><span><i></i>Training</span>${held.length?'<span><i style="background:var(--cool)"></i>Held out</span>':''}<span>${best?'Best validation · epoch '+best:''}</span></div>
 <canvas aria-label="Average loss per epoch including live estimates"></canvas><div class="between muted"><span>Epoch</span><span>${loss.length?(partial.length?'Live mean · ':'Latest mean · ')+loss.at(-1)[1].toFixed(4):allSongs&&!fin&&val.length?'Waiting for refit':'Waiting for data'}</span></div></section>
 <section class="panel"><h2>${icon('cpu')}Hardware</h2><p>${esc(g.name||'GPU unavailable')}</p>${g.total?meter('GPU usage',g.util+'%',g.util)+meter('Video memory',(g.used/1024).toFixed(1)+' / '+g.total/1024+' GiB',100*g.used/g.total)+meter('System RAM',s.ram+'%',s.ram)+line('Temperature',g.temp+' °C')+line('Power draw',Math.round(g.power)+' W'):''}${line('Free disk space',s.free+' GiB')}</section></div>
 <div class="grid"><section class="panel"><div class="between"><h2>Recent updates</h2><span class="muted">Newest first</span></div>${steps.slice(-5).reverse().map(e=>line('Step '+e.step+' · '+(e.time?new Date(e.time*1000).toLocaleTimeString():'Epoch '+e.epoch),e.loss.toFixed(4)+' loss · '+(Number.isFinite(e.seconds)&&e.seconds>0?e.seconds.toFixed(1)+'s':'—'))).join('')}</section>
 <section class="panel"><h2>Run settings</h2>${(s.config.dit_only?line('Target','DiT'):line('Trigger',s.config.trigger||'—'))+line('Learning rate',rate?.toExponential(3)||s.config.lr)+(s.config.dit_only?line('Excerpt',s.config.dit_window+' s')+line('Merge strength',s.config.dit_scale):line('Accumulation',s.config.accum||2)+line('Sequence limit',s.config.limit)+line('Gradient norm',last?.norm?.toFixed(4)||'—'))+line('Gradient checkpointing',s.config.checkpointing==='auto'?'Adaptive · '+s.config.margin+' GiB margin':'Full')+(last?.kept!=null?line('Layers kept',Array.isArray(last.kept)?last.kept.map(x=>x[1]).join(' / ')||'—':last.kept):'')+line('Peak allocated',last?.peak!=null?last.peak.toFixed(2)+' GiB':'—')}</section></div>`
 chart([loss,held]);icons()
}


function editor(){
 const s=rows[idx]
 $('#editor').innerHTML=s?`<form id="edit" class="panel stack"><div class="between"><h2>${esc(s.name)}</h2><span class="muted">${time(s.duration)}</span></div><audio preload="none" controls src="/audio?n=${url(dataset)}&i=${idx}"></audio><div class="fields">
 ${select('Split','role',['train','held','exclude'],s.role)}${input('BPM','bpm',s.bpm??'','min=1 max=500','number')}
 ${input('Key','keyscale',s.keyscale)}${input('Beats per bar','timesignature',s.timesignature)}
 ${input('Language code','language',s.language,'placeholder="e.g. no"') }${check('Instrumental','instrumental',s.lyrics==='[Instrumental]')}
 <div class="wide">${input('Vocal description · optional','vocal_description',s.vocal_description||'','maxlength="220" placeholder="e.g. low male verse, clear female chorus"')}<p>Prepended to the training caption for vocal tracks. Use the same words when generating.</p></div>${area('Description','caption',s.caption,5)}${area('Lyrics · keep section labels','lyrics',s.lyrics==='[Instrumental]'?'':s.lyrics,9)}</div><div class="between"><span class="muted">Original files are preserved</span>${submit('Save track','check')}</div></form>`:'<div class="panel">Import audio to begin editing.</div>'
 syncLyrics();icons()
}
function syncLyrics(){const c=$('[name=instrumental]');if(c){$('[name=lyrics]').disabled=c.checked;if($('[name=vocal_description]'))$('[name=vocal_description]').disabled=c.checked}}
function list(){
 let filter=$('#filter').value.toLowerCase()
 $('#songs').innerHTML=rows.map((s,i)=>s.name.toLowerCase().includes(filter)?btn('song:'+i,`<span>${esc(s.name)}<br><span class="muted">${time(s.duration)} · ${s.role}</span></span><span class="${s.caption&&s.lyrics?'good':'key'}">${s.caption&&s.lyrics?'✓':'Edit'}</span>`,'','track '+(idx===i?'active':'')):'').join('')
}
async function datasets(){
 rows=await api('tracks?n='+url(dataset))
 idx=Math.min(idx,Math.max(0,rows.length-1))
 view.innerHTML=title('Datasets','Edit a studio copy. Training jobs retain their own snapshots.',`<select aria-label="Dataset" id="dataset">${opt(state.datasets,dataset)}</select>`+btn('new','New dataset','plus','primary'))+`<div class="library"><div class="stack"><form hidden id="create" class="panel">${input('New dataset name','n','','required maxlength=56') }<div class="pad">${check('Copy current track list','copy',false)}</div><div class="pad">${submit('Create','plus')}</div></form>
 <div class="panel stack"><div class="between"><h2>${rows.length} tracks</h2><span class="muted">${time(rows.reduce((a,s)=>a+s.duration,0))}</span></div><label class="btn">${icon('upload')}Import audio & text<input hidden type="file" id="upload" multiple accept=".mp3,.flac,.wav,.ogg,.txt"></label><p>Pair each audio file with matching .txt, .lyrics.txt or .caption.txt files. Import them together.</p>
 <input id="filter" type="search" aria-label="Search tracks" placeholder="Search tracks"><div id="songs" class="scroll"></div>
 ${state.captioner?btn('caption','Caption missing tracks','wand-sparkles'):btn('settings','Get auto-captioner','download')}<p>Captions describe sound. Enter lyrics separately. Mark validation tracks as held.</p></div></div><div id="editor"></div></div>`
 list();editor()
}
function generate(){
 const v=draft?.options||{},m=v.sampling?.music||{},ad=files.filter(f=>f.id.endsWith('safetensors'))
 const selected=chosen||''; const activeAdapter=ad.find(x=>x.id===selected)
 return title('Generate','Compare adapters with the same seed, caption and lyrics.')+`<form id="render" class="grid"><div class="stack"><section class="panel stack"><h2>Song</h2>${area('Description','caption',v.caption??'Acoustic folk, clear lead vocal, fingerpicked guitar and brushed drums',4)}${check('Instrumental','instrumental',v.lyrics==='[Instrumental]')}${area('Custom lyrics','lyrics',v.lyrics==='[Instrumental]'?'':v.lyrics??'[Verse]\nUnderneath the station clock\nI can hear the last train home',10)}<div class="fields">${num('Duration (seconds)','duration',v.duration??30,10,600)}${num('Seed','seed',v.seed??42,0,2147483647)}${input('BPM · optional','bpm',v.bpm??'','min=1 max=300','number')}${input('Key · optional','keyscale',v.keyscale??'','placeholder="C minor"')}${input('Beats per bar','timesignature',v.timesignature??'','placeholder="4"')}${input('Vocal language','language',v.language??'','placeholder="no, en, is…" pattern="[a-z]{2,3}"')}</div></section></div>
 <div class="stack"><section class="panel stack"><h2>Adapter</h2><label>Audio renderer<select name="dit"><option value="">Original Flash DiT</option>${(state.dit_models||[]).map(k=>`<option value="${esc(k)}" ${(draft?.dit??selectedDit)===k?'selected':''}>${esc(k)}</option>`).join('')}</select></label><label>LM adapter<select name="adapter"><option value="">Original Flash LM</option>${ad.map(f=>`<option value="${esc(f.id)}" ${selected===f.id?'selected':''}>${esc(f.tokenizer)} · ${esc(f.id.split('/').pop())}</option>`).join('')}</select></label><p id="triggerInfo">${activeAdapter?.trigger?'Trigger · '+esc(activeAdapter.trigger):'Use either component independently or pair both.'}</p><button type="button" id="insertTrigger" ${activeAdapter?.trigger?'':'hidden'}>Insert trigger in description</button>${num('LM strength','scale',draft?.adapter?.scale??1,0,2,.01)}<div id="busy"></div>${submit('Generate audio','audio-lines')}</section>
 <section class="panel stack"><h2>Sampling</h2><div class="fields">${select('Sampler','sampler',['midpoint','euler','ab3'],v.sampler)}${num('Steps','steps',v.steps??16,1,100)}${num('CFG','cfg_scale',v.cfg_scale??1,1,20,.1)}${num('Temperature','temperature',m.temperature??1,.05,2,.01)}${num('Top K','top_k',m.top_k??100,1,1000)}${num('Top P','top_p',m.top_p??.95,.01,1,.01)}${num('Repetition penalty','penalty',m.penalty??1.2,1,2,.01)}${num('Penalty window','window',m.window??50,0,100)}</div>${check('Generate ABC score first','abc',v.abc)}</section></div></form>`
}
function library(){
 let wav=files.filter(f=>f.id.endsWith('.wav')),ad=files.filter(f=>f.id.endsWith('.safetensors'))
 return title('Library','Local samples and adapters',btn('refresh','Refresh','refresh-cw'))+`<div class="grid"><div class="stack"><h2>Samples · ${wav.length}</h2>${wav.map(f=>`<div class="panel stack"><div class="between"><h3 class="file">${esc(f.settings?.label||f.settings?.adapter?.name||f.id.split('/')[2])} · ${f.settings?.adapter?.scale??'Base'}</h3><time>${new Date(f.date*1000).toLocaleString()}</time></div><p>${f.settings?.dit?esc(f.settings.dit)+' · ':''}${esc(f.settings?.options.caption)}</p><audio controls preload="none" src="/file?id=${url(f.id)}"></audio><div class="between"><a download="music.wav" href="/file?id=${url(f.id)}">Save WAV</a>${f.settings?btn('reuse:'+files.indexOf(f),'Use settings','copy','compact'):''}</div><details><summary>Generation settings</summary><pre>${esc(JSON.stringify(f.settings,null,2))}</pre></details></div>`).join('')}</div>
 <section class="panel"><h2>DiT adapters · ${ditFiles.length}</h2>${ditFiles.map((a,i)=>`<div class="line"><strong class="file">${esc(a.name)}</strong><p>${esc(a.tokenizer)} · ${a.merged?'Merged at '+a.scale:'Weights only'}</p><div class="between"><a href="/dit-file?id=${url(a.id)}">Download</a>${a.merged?btn('ditUse:'+i,'Use renderer','play','compact'):''}</div></div>`).join('')}<h2>LM adapters · ${ad.length}</h2>${ad.map(f=>`<div class="line"><div class="file">${esc(f.id)}<p>${esc(f.tokenizer)} · ${(f.size/1048576).toFixed(1)} MiB · ${new Date(f.date*1000).toLocaleDateString()}</p></div><div class="between pad"><a href="/file?id=${url(f.id)}">Download</a>${btn('use:'+files.indexOf(f),'Generate','play','compact')}</div></div>`).join('')}</section></div>`
}


async function stems(){
 const a=await api('tracks?n='+url(dataset)),st=await api('stems')
 view.innerHTML=title('Stem separation','Isolate a voice or remove it from the mix. Your source audio stays untouched.',`<select aria-label="Source dataset" id="stemsource">${opt(state.datasets,dataset)}</select>`)+`<div class="grid"><section class="stack"><form id="separate" class="panel stack"><h2>Source track</h2><label>Audio<select name="i" id="stemtrack" required>${a.map((s,i)=>`<option value="${i}" ${idx===i?'selected':''}>${esc(s.name)}</option>`).join('')}</select></label><div id="preview"></div><div class="fields"><label>Model<select name="method"><option value="roformer">BS-RoFormer 1297</option><option value="demucs">HDemucs</option></select></label><label>Overlap<select name="overlap"><option value="2">2× · Faster</option><option selected value="4">4× · Balanced</option><option value="8">8× · Detailed</option></select></label></div><div class="between">${select('Device','device',['cuda','cpu'],'cuda')}${submit('Separate stems','split')}</div><div id="busy"></div></form>
 <div id="stemProgress"></div><div class="between"><h2>Exports</h2>${btn('refresh','Refresh','refresh-cw','compact')}</div>
 ${st.map(f=>`<section class="panel stack"><h2>${esc(f.track)}</h2><span class="key">${esc(f.model)} ${f.model.startsWith("BS")?f.overlap+"×":""}</span><p>${time(f.seconds)} · 44.1 kHz · Stereo WAV · 24-bit</p>${['Vocals','Instrumental'].map(k=>`<div><div class="between"><h3>${k}</h3><div class="row"><a href="/stem?id=${f.id}&k=${k}" download="${esc(f.track)} - ${k}.wav">Save WAV</a>${btn('addstem:'+f.id+'-'+k,'Add to dataset','plus','compact')}</div></div><audio class="pad" controls preload="none" src="/stem?id=${f.id}&k=${k}"></audio></div>`).join('')}</section>`).join('')}</section>
 <div class="panel stack"><h2>Training with stems</h2>${select('Add exports to','target',state.datasets,dataset)}<p>New stems need a fresh description. Instrumentals get the instrumental label. Vocals keep the original lyrics for review.</p><p>Keep related mixes in the same split to avoid leaking validation audio into training.</p><h2>Choosing a model</h2><p>Start with BS-RoFormer for vocals. More overlap blends additional predictions at different offsets. Use CUDA for this model. HDemucs is faster on CPU and has fixed overlap.</p><p>Both run locally. Some reverb and bleed may remain. Both files share a gain adjustment, so you can mix them back together.</p></div></div>`
 preview()
}
function preview(){
 let i=$('#stemtrack').value
 $('#preview').innerHTML=i===''?'Import audio on Datasets first.':`<audio controls preload="none" src="/audio?n=${url(dataset)}&i=${i}"></audio>`
}
function busy(){
 if(!$('#busy'))return
 let a=state.job.action
 $('#busy').innerHTML=a?`<span class="key">${esc(a)} · ${esc(state.job.name)} in progress</span>`:''
 const b=$('button[type=submit]');if(b)b.disabled=!!a&&!$('#train')
}
async function show(next){
 if(dirty&&!confirm('Discard unsaved edits?'))return
 dirty=false;page=next
 $('nav').innerHTML=Object.entries(nav).map(([k,i])=>btn('page:'+k,k,i,page===k?'active':'')).join('')
 $('#crumb').textContent='ACE Music V1 Flash   /   '+page
 if(page==='Monitor'){
 view.innerHTML=title('Run monitor','Live training metrics from this computer.',`<select aria-label="Run" id="run">${opt(state.jobs,run)}</select>`+btn('page:Training','New run','plus','primary'))+'<div id="overview" class="stack"></div><details class="panel pad"><summary>Process log</summary><pre id="log"></pre></details>'
 monitor()
 }else if(page==='Datasets')await datasets()
 else if(page==='Stems')await stems()
 else if(page==='Analyzer')await analysis()
 else if(page==='Training')await training()
 else if(page==='Generate'||page==='Library'){;[files,ditFiles]=await Promise.all([api('files'),api('adapters')]);view.innerHTML=page==='Generate'?generate():library();syncLyrics()}
 else view.innerHTML=title('Settings','Installed components and local preferences')+`<div class="grid"><div class="stack"><section class="panel stack"><h2>Optional downloads</h2><p>After setup, run Optional_Audio.bat for stems and analysis or Optional_Scores.bat for non-commercial score extraction. Restart Studio after installing.</p></section><section class="panel stack"><h2>Automatic captions</h2><p>Optional ACE-Step Captioner for Windows. The separate download needs about 7.5 GB on disk. It listens locally to tracks of at least 20 seconds. Existing captions and custom lyrics are preserved.</p><div id="download"></div>${state.captioner?btn('page:Datasets','Open datasets','library'):btn('install','Download captioner','download','primary')}<div id="busy"></div></section><section class="panel"><h2>Local workspace</h2>${line('Engine','ACE Music V1 Flash')+line('Tokenizers',Object.keys(state.presets).length+' supported')+line('Network','Loopback only')+line('Free disk',state.free+' GiB')}<p>Community tokenizer for research, learning and personal projects only.</p></section></div><section class="panel stack"><h2>Monitoring</h2>${select('Refresh interval in seconds','interval',['5','10','30','60'],localStorage.interval||'10')}<p>Refreshes measurements locally. Closing this page leaves the worker running.</p></section></div>`
 chromeUI();icons();window.scrollTo(0,0)
}
function chromeUI(){
 if($('#stemProgress'))$('#stemProgress').innerHTML=(state.stem_progress||[]).map(r=>'<div class="panel"><h2>'+esc(r.track)+' · Processing</h2>'+meter(r.model==='roformer'?'BS-RoFormer 1297':'HDemucs',r.device.toUpperCase()+' · '+r.percent+'%',r.percent)+'<p>Listen below once this export finishes.</p></div>').join('')
 let g=state.gpu,a=state.job.action
 $('#device').innerHTML=`<span class="good dot">Local GPU</span><strong>${esc(g.name?.replace('NVIDIA GeForce ','')||'Detecting…')}</strong>${g.total?meter('VRAM',(g.used/1024).toFixed(1)+' / '+g.total/1024+' GiB',100*g.used/g.total):''}`
 $('#connection').textContent=a?(a==='External run'?'Batch job':a)+' · '+state.job.name:state.exit?'Last job failed':'Local · Ready'
 $('#connection').style.color=!a&&state.exit?'var(--bad)':''
 if($('#log'))$('#log').textContent=state.log
 if($('#download'))$('#download').textContent=state.captioner?'Installed':state.download+'% downloaded'
 busy()
}
async function refresh(){
 const requested=run,old=state
 let s=await api('status?n='+url(requested))
 if(requested!==run)return
 const target=s.job.action==='Training'&&s.jobs.includes(s.job.name)?s.job.name:null
 const changed=target&&(!old||old.job.action!=='Training'||old.job.name!==target)
 const next=changed?target:!old&&s.jobs.includes(s.last?.name)?s.last.name:requested
 if(next!==requested){
   s=await api('status?n='+url(next))
   if(requested!==run)return
   run=next
 }
 state=s
 if(!s.jobs.includes(run))run=s.selected
 if(!s.datasets.includes(dataset))dataset=s.datasets[0]
 if(!s.datasets.includes(reviewSet))reviewSet=dataset
 if(page==='Training')$('#train')?.updatePlan?.()
 if(!old||next!==requested){
   phase=s.events.some(e=>e.phase==='final')?'final':'train'
   if(page==='Monitor'){await show('Monitor');return}
 }
 if($('#run')&&JSON.stringify(old.jobs)!==JSON.stringify(s.jobs))$('#run').innerHTML=opt(s.jobs,run)
 if(page==='Monitor'&&s.events.some(e=>e.phase==='final')&&!old?.events.some(e=>e.phase==='final'))phase='final';if(page==='Stems'&&old.stem_progress?.length&&!s.stem_progress?.length){await show('Stems');toast('Stem list refreshed')}if(old.job.action&&!s.job.action){toast(s.exit?'Job failed. See the monitor log.':'Job finished',!!s.exit);if(!dirty&&['Settings','Library','Datasets','Stems'].includes(page))await show(page)}
 chromeUI();if(page==='Monitor')monitor()
}
async function tick(){try{await refresh()}catch(e){$('#connection').textContent='Disconnected · Retrying';console.error(e)}finally{setTimeout(tick,1000*Number(localStorage.interval||10))}}
document.onclick=async e=>{
 if(e.target.id==='insertTrigger'){
 const tr=files.find(x=>x.id===$('[name=adapter]').value)?.trigger,field=$('[name=caption]')
 if(tr&&!field.value.startsWith(tr)){field.value=tr+', '+field.value;dirty=true}
 return
 }
 const b=e.target.closest('[data-action]');if(!b)return
 const [a,v]=b.dataset.action.split(':')
 if(a==='addstem'){
 const target=$('[name=target]').value,k=v.split('-').at(-1),id=v.slice(0,-k.length-1)
 idx=await api('addstem?n='+url(target)+'&id='+id+'&k='+k,{})
 dataset=target;await show('Datasets');toast('Stem added. Write a new description.');return
 }
 if(a==='hold'){await api('queue?hold='+v,{});return refresh()}
  if(a==='page')return show(v)
 if(a==='refresh')return show(page)
 if(a==='new')$('#create').hidden=!$('#create').hidden
 if(a==='song'){if(dirty&&!confirm('Discard unsaved edits?'))return;idx=+v;dirty=false;list();editor()}
 if(a==='settings')return show('Settings')
 if(a==='valid'||a==='final'){phase=a==='valid'?'train':'final';monitor()}
 if(a==='pause'||a==='resume'){await api('control?n='+url(run)+'&action='+a,{});await refresh()}
 if(a==='ditUse'){selectedDit=ditFiles[+v].name;draft=null;return show('Generate')}
 if(a==='use'||a==='reuse'){draft=a==='reuse'?files[v].settings:null;chosen=a==='use'?files[v].id:files.find(f=>f.id.endsWith('/'+draft?.adapter?.name+'.safetensors'))?.id||'base';return show('Generate')}
 if(a==='caption'||a==='install'){
  if(a==='install'&&!confirm('Download the optional captioner and its verified Windows runtime? Allow about 7.5 GB.'))return
  if(dirty)return toast('Save the current track first.')
  await api('caption?n='+url(dataset)+'&install='+(a==='install'),{});toast('Started. Follow progress on Monitor.');await refresh()
 }
}
document.oninput=e=>{if(e.target.id==='filter')list();else if(e.target.closest('#edit,#train,#render'))dirty=true}
document.onchange=async e=>{
 let t=e.target
 if(t.id==='stemsource'){dataset=t.value;idx=0;await show('Stems')}
 if(t.id==='stemtrack')preview()
 if(t.name==='adapter'){
 const tr=files.find(x=>x.id===t.value)?.trigger
 $('#triggerInfo').textContent=tr?'Trigger · '+tr:'No trigger required'
 $('#insertTrigger').hidden=!tr
 }
 if(t.name==='method')$('[name=overlap]').disabled=t.value==='demucs'
 if(t.id==='run'){run=t.value;state=await api('status?n='+url(run));phase=state.events.some(e=>e.phase==='final')?'final':'train';await show('Monitor')}
 if(t.id==='dataset'){if(dirty&&!confirm('Discard unsaved edits?')){t.value=dataset;return}dataset=t.value;idx=0;dirty=false;await datasets()}
 if(t.name==='interval')localStorage.interval=t.value
 if(t.name==='instrumental')syncLyrics()
 if(t.name==='sample_instrumental')$('[name=sample_lyrics]').disabled=t.checked
 if(t.id==='upload'&&t.files.length){
  if(dirty)return toast('Save the current track first')
  let form=new FormData;for(const f of t.files)form.append('files',f)
  toast('Importing files…');let res=await api('import?n='+url(dataset),form);toast([res.added+' imported',...res.skipped].join('\n'),!!res.skipped.length);await datasets()
 }
}
document.onsubmit=async e=>{
 e.preventDefault();let f=e.target,d={}
 for(let el of f.elements)if(el.name)d[el.name]=el.type==='checkbox'?el.checked:el.type==='number'?(el.value===''?null:+el.value):el.value
 if(d.sample_instrumental)d.sample_lyrics='[Instrumental]'
 delete d.sample_instrumental
 if(d.instrumental)d.lyrics='[Instrumental]'
 delete d.instrumental
 if(f.id==='separate'){
 await api('separate?n='+url(dataset)+'&i='+d.i+'&device='+d.device+'&method='+d.method+'&overlap='+d.overlap,{})
 await refresh();toast('Separating vocals and backing track…')
 }
 if(f.id==='create'){if(dirty&&!confirm('Discard unsaved track edits?'))return;await api('create?n='+url(d.n)+'&source='+(d.copy?url(dataset):''),{});dataset=d.n;idx=0;dirty=false;await refresh();await datasets()}
 if(f.id==='edit'){await api('edit?n='+url(dataset)+'&i='+idx,d);dirty=false;rows[idx]={...rows[idx],...d};list();toast('Track saved')}
 if(f.id==='render'){
  if(f.id==='render'&&!d.lyrics.trim())return toast('Enter lyrics or select Instrumental.',true)
  const reply=await api(f.id,d);dirty=false

  await refresh();await show('Monitor');toast(reply?.queued?'Queued '+reply.queued.length+' run(s)':'Job started')
 }
}
document.addEventListener('play',e=>{if(e.target.tagName==='AUDIO')document.querySelectorAll('audio').forEach(player=>{if(player!==e.target)player.pause()})},true)
window.onresize=()=>{if(page==='Monitor'&&state)monitor()}
tick()

function queueCard(s){
 const q=s.queue
 if(!q||!(q.running||q.pending.length||q.history.length||q.hold))return ''
 return `<section class="panel"><div class="between"><h2>GPU queue · ${q.hold?'On hold':q.pending.length+' waiting'}</h2>${btn('hold:'+!q.hold,q.hold?'Resume queue':'Hold next job',q.hold?'play':'pause','compact')}</div>
 ${q.running?line('Running',esc(q.running.name)):''}
 ${q.pending.map((j,i)=>line(i+1+' · '+j.action,esc(j.name))).join('')}
 ${q.history.length?`<details><summary>History · ${q.history.length}</summary>${q.history.slice().reverse().map(j=>line(esc(j.name),j.result===0?'Finished':esc(j.result??'Unknown'))).join('')}</details>`:''}</section>`
}
let reviewSet='',songNumber=0
async function analysis(){
 const key='?n='+url(reviewSet), a=await api('review'+key),p=a.progress,i=songNumber,r=a.lines?.[i]
 if(page!=='Analyzer')return
 view.innerHTML=title('Vocal analyzer','Review the lyrics and voices together. Voice groups are estimates and can change between songs.')+`<div id="analysis" class="stack"><section class="panel stack"><div class="fields"><label>Dataset<select id="reviewSet">${opt(state.datasets,reviewSet)}</select></label>
 ${a.lines?`<label>Track<select id="reviewTrack">${a.tracks.map((t,j)=>`<option value="${j}" ${i===j?'selected':''}>${esc(t.name)}</option>`).join('')}</select></label>`:''}</div>
 ${!a.lines?`<p id="analysisStage">${esc(p?.stage||'Separate vocals, align supplied lyrics and estimate line languages.')}</p><button id="analyzeNow">Start or resume analysis</button>`:
 `<div class="row"><label><input id="vocals" type="checkbox" checked> Vocals only</label><audio controls id="listen" src="/listen${key}&i=${i}&vocal=true"></audio></div>
 <p>Check long lines and possible overlaps by ear. A and B have no assigned gender. Only fully approved songs receive corrected lyrics in the exported dataset.</p><div class="row"><button id="saveLines" class="primary">Save track</button><button id="exportLines">Export combined dataset</button></div>`}</section>
 ${(r||[]).map((l,j)=>`<section class="panel stack lyricLine"><div class="between"><button data-seek="${j}">▶ Line ${j+1}</button><span>${l.overlap?'Possible overlap · ':''}${l.review||l.end-l.start>12?'Check timing or labels':''}</span><label><input type="checkbox" name="approved" ${l.approved?'checked':''}> Approved</label></div>
 ${input('Lyric','text',l.text)}<div class="fields">${num('Start · s','start',l.start,0,a.tracks[i].duration,'any')}${num('End · s','end',l.end,0,a.tracks[i].duration,'any')}${select('Voice','voice',['?','A','B','Both'],l.voice)}${select('Language','language',['unknown','en','no','da','fi','is','sv','other'],l.language)}</div></section>`).join('')}</div>`
 $('#reviewSet').onchange=e=>{if(dirty&&!confirm('Discard unsaved edits?')){e.target.value=reviewSet;return}dirty=false;reviewSet=e.target.value;songNumber=0;analysis()}
 if(!a.lines){
 $('#analyzeNow').onclick=async()=>{await api('analyze'+key,{});await refresh();await analysis()}
 if(state.job.action==='Analyzing'&&state.job.name===reviewSet){
 $('#analyzeNow').disabled=true
 if(p)$('#analysisStage').textContent=p.stage+' · '+(p.i+1)+' / '+p.n+' · '+p.track
 const node=$('#analysis');setTimeout(()=>{if(node.isConnected)analysis()},15000)
 }
 return
 }
 const audio=$('#listen'),nodes=[...document.querySelectorAll('.lyricLine')]
 let stop=Infinity,edited=false
 nodes.forEach(n=>n.oninput=()=>{dirty=edited=true})
 $('#reviewTrack').onchange=e=>{if(edited&&!confirm('Discard unsaved edits?')){e.target.value=i;return}dirty=false;songNumber=+e.target.value;analysis()}
 $('#vocals').onchange=e=>{let pos=audio.currentTime;audio.src='/listen'+key+'&i='+i+'&vocal='+e.target.checked;audio.currentTime=pos}
 audio.ontimeupdate=()=>{if(audio.currentTime>=stop){audio.pause();stop=Infinity}}
 nodes.forEach(n=>n.querySelector('button').onclick=()=>{stop=+n.querySelector('[name=end]').value;audio.currentTime=+n.querySelector('[name=start]').value;audio.play()})
 const save=async()=>{await api('review'+key+'&i='+i,nodes.map(n=>Object.fromEntries([...n.querySelectorAll('[name]')].map(e=>[e.name,e.type==='checkbox'?e.checked:e.type==='number'?+e.value:e.value]))));dirty=edited=false;toast('Saved track')}
 $('#saveLines').onclick=save
 $('#exportLines').onclick=async()=>{const name=prompt('New dataset name',reviewSet+' reviewed');if(name){await save();await api('review-export'+key+'&target='+url(name),{});await refresh();toast('Created '+name)}}
}
