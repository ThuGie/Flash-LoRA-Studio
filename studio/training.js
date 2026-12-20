// The form owns the draft. The server validates the plan again at submission.
const trainProfiles={
 balanced:{epochs:30,rank:32,alpha:32,lr:.00005,dropout:.05,accum:2,limit:6144,patience:4,save_every:4,shorten:.25},
 compact:{epochs:20,rank:16,alpha:16,lr:.0001,dropout:.05,accum:2,limit:4096,patience:3,save_every:4,shorten:0},
 capacity:{epochs:40,rank:64,alpha:64,lr:.00005,dropout:.05,accum:2,limit:6144,patience:4,save_every:8,shorten:.25}
}
const trainTargets=[['lm','mic-2','LM only','Voice, melody and style'],['dit','audio-lines','DiT only','Tone and texture'],['both','layers','Both','Two separate LoRAs']]
const drop=(l,k,choices,v)=>`<label>${helpLabel(l,k)}<select name="${k}">${choices.map(([id,n])=>`<option value="${esc(id)}" ${id===v?'selected':''}>${esc(n)}</option>`).join('')}</select></label>`
const fold=(t,body,open=false)=>`<details class="fold" ${open?'open':''}><summary>${t}</summary><div class="fields">${body}</div></details>`
const memoryFields=prefix=>drop('Gradient checkpointing',prefix+'checkpointing',[['auto','Adaptive'],['full','Full · minimum memory']],'auto')+num('Adaptive margin (GiB)',prefix+'margin',2.5,1,8,.25)
async function training(){
 const options=await api('training-options')
 if(page!=='Training')return
 const rec=options.benchmark
 const tok=options.tokenizers.filter(x=>x.ready)
 const starting=tok[0]?.id
 view.innerHTML=title('New training run','ACE Music V1 Flash · LoRA training',`<label class="row"><input type="checkbox" id="trainText">Include sample text and trigger</label>`+btn('saveplan','Export settings','download')+btn('loadplan','Import settings','upload'))+`
 <form id="train" class="grid" novalidate>
 <div class="stack">
 <section class="panel stack">
 <fieldset class="choices"><legend>Training target</legend>
 ${trainTargets.map(([id,i,t,desc])=>`<label><input type="radio" name="target" value="${id}" ${id==='lm'?'checked':''}>${icon(i)}<strong>${t}</strong><span>${desc}</span></label>`).join('')}</fieldset>
 <div class="fields">${select('Dataset','dataset',state.datasets,dataset)}${input('Run name','name','','required maxlength="43" pattern="[A-Za-z0-9][A-Za-z0-9 _\\-]*" placeholder="e.g. Winter sessions"')}
 <div id="split" class="wide muted" aria-live="polite"></div>
 <label class="wide">${helpLabel('Audio tokenizer','tokenizer')}<select name="tokenizer">${options.tokenizers.map(x=>`<option value="${x.id}" ${!x.ready?'disabled':''} ${starting===x.id?'selected':''}>${esc(x.label)}${!x.ready?' · unavailable':''}</option>`).join('')}<option value="all" ${tok.length===3?'':'disabled'}>Compare all three</option><option value="subset">Choose multiple…</option></select></label>
 <div id="tokList" class="wide row" hidden>${tok.map(x=>`<label class="row"><input type="checkbox" class="pickTok" value="${x.id}" checked>${esc(x.label)}</label>`).join('')}</div>
 <p class="wide" id="tokHint"></p>
 <div class="wide stack">${check('Omit oversized lyrics if alignment is unavailable','omit_oversize',false)}<p>Studio uses approved line timings to cut long songs into matching audio and lyric clips. The original tracks stay intact.</p></div>
 <div id="triggerWrap">${input('Trigger phrase','trigger',dataset,'required maxlength=96')}</div>${num('Training seed','seed',42,0,2147483647)}</div></section>
 <section class="panel stack"><h2>Dataset preparation</h2>
 ${check('Trim quiet edges in training copies','trim',false)}
 ${drop('Balance training draws','balance',[['off','Original distribution'],['voice','Vocal group'],['language','Language']],'off')}
 <p>Review labels and save alternate captions in Tools → Dataset audit. Balancing can increase training time.</p></section>
 <section class="panel stack" id="lmBlock"><div class="between"><h2>Language model</h2><span class="muted">LM LoRA</span></div>
 ${drop('Starting settings','profile',[['compact','Compact · rank 16'],['balanced','Balanced · rank 32'],['capacity','High capacity · rank 64'],['custom','Custom']],'balanced')}
 <div class="fields">${num('Rank','rank',32,1,128)}${num('Alpha','alpha',32,1,256)}${num('Maximum epochs','epochs',30,1,500)}${num('Peak learning rate','lr',.00005,.0000001,.01,'any')}${memoryFields('')}</div>
 ${fold('Training experiments',drop('Target modules','modules',[['all','Attention and MLP'],['attention','Attention only'],['mlp','MLP only']],'all')+drop('Optimizer','optimizer',[['adamw','AdamW'],['adam','Adam'],['fused','Fused AdamW'],...(state.components?.adam8?[['adamw8bit','8-bit AdamW']]:[])],'adamw')+drop('LM adapter','factorization',[['lora','Standard LoRA'],['adaptive','Adaptive rank · gradient proxy'],['loha','LoHa · factored'],['lokr','LoKr · factored'],['dora','DoRA · Studio only']],'lora')+num('EMA decay · 0 off','ema_decay',0,0,.9999,.0001)+num('Loss target · 0 off','loss_target',0,0,30,.01)+drop('Loss chunk · tokens','loss_chunk',[['128','128'],['256','256'],['384','384']],'256')+check('Reuse CUDA cache between songs','reuse_cache',false)+'<p>Experimental LM options. EMA exports a separate standard LoRA. Adaptive rank uses three initial updates. DoRA needs the patched Studio runtime.</p>'+num('Minimum improvement','delta',0,0,1,.0001)+check('Rotate alternate captions','rotate',false)+check('Search rank and learning rate · 3 trials','sweep',false))}
 ${fold('Optimization and validation',num('Dropout','dropout',.05,0,.99,.01)+num('Gradient accumulation','accum',2,1,64)+num('Maximum tokens','limit',6144,1024,6144)+num('Patience · 0 disables','patience',4,0,500)+select('Schedule','schedule',['cosine','linear','constant'])+num('Warmup fraction','warmup',.05,0,.5,.01)+num('Weight decay','decay',.01,0,1,.001)+num('Gradient clip','clip',1,.01,10,.01)+num('Save every N epochs','save_every',4,1,500)+check('Refit all songs at the best epoch count','refit',true))}
 ${fold('Lyrics, captions and scores',drop('Lyric conditioning','lyrics_mode',[['full','Full lyrics'],['optional','Occasionally omit lyrics'],['omit','Omit lyrics']])+num('Short caption probability','shorten',.25,0,1,.05)+num('Score share (%)','score_share',0,0,100)+'<p class="wide">'+(options.scores?'SheetSage runs locally on the CPU. Zero skips scores. Long or conflicting scores are skipped.':'Install score extraction in Settings to enable musical scores.')+' Long songs may use excerpts without the lyric sheet.</p>')}
 </section>
 <section class="panel stack" id="ditBlock"><div class="between"><h2>Audio rendering</h2><span class="muted">DiT LoRA</span></div>
 ${drop('Latent encoder','dit_encoder',[['acespec','AceSpec V2 · Default'],...(state.components?.ms2?[['ms2','MS2 · Bass correction']]:[]),...(state.components?.luni?[['luni','Luni SpecEncoder 4096']]:[])],'acespec')}
 <p>${(state.components?.ms2||state.components?.luni)?'Applies to DiT targets only. Each encoder uses its own cache.':'Install MS2 or Luni in Settings to compare latent encoders.'}</p>
 <p>Experimental. This adjusts how Flash renders the music tokens. It does not learn a singer on its own.</p>
 <div class="fields">${num('Rank','dit_rank',16,1,64)}${num('Alpha','dit_alpha',16,1,256)}${num('Maximum epochs','dit_epochs',4,1,40)}${num('Learning rate','dit_lr',.0001,.0000001,.01,'any') }${num('Excerpt seconds','dit_window',12.8,4,40,.1)}${num('Patience · 0 disables','dit_patience',2,0,40)}${num('Minimum improvement','dit_delta',.002,0,1,.0001)}${memoryFields('dit_') }${input('Fallback vocal language','dit_language','en','required pattern="[a-z]{2,3}" maxlength=3')}${num('Merge strength','dit_scale',1,.01,2,.01)}</div>
 ${check('Build a merged DiT for Generate','dit_merge',true)}<p>The original model stays intact. A merged copy needs about 6 GiB per tokenizer. DiT pause requires a live worker.</p></section>
 <section class="panel stack" id="samplesBlock"><h2>Listening samples</h2>
 ${check('Generate audio during LM training','samples',false)}
 <div class="fields" id="sampleFields">${check('Base model before training','sample_base',false)}${check('Finished adapter','sample_end',true)}${num('Every N epochs · 0 disables','sample_every',4,0,500)}${num('Duration in seconds','sample_duration',20,10,600)}${num('Sample seed','sample_seed',42,0,2147483647)}${num('LM strength','sample_scale',1,.01,2,.01)}${check('Instrumental','sample_instrumental',false)}${check('Use the paired DiT for LM samples','sample_use_dit',false)}${area('Description','sample_caption','',3)}${area('Lyrics','sample_lyrics','',5)}<p class="wide" id="sampleTextSize"></p><p class="wide">Sampling pauses training and reloads the trainer. The base sample always uses the original DiT.</p></div></section>
 </div>
 <div class="stack summaryRail"><section class="panel stack"><div class="between"><h2>Run plan</h2><span id="jobCount" class="key"></span></div>
 <div id="jobPlan" aria-live="polite"></div><div id="planFacts"></div>
 <div id="textErrors" role="alert" hidden></div><div id="planIssues" role="status"></div><button class="primary" type="submit">${icon('list-plus')}Review &amp; queue</button>
 <p id="afterJob"></p></section>
 <section class="panel stack"><h2>Recipe shelf</h2><a href="https://github.com/ThuGie/Flash-LoRA-Studio/tree/main/recipes" target="_blank" rel="noopener">Browse community recipes</a><p>Keep reusable settings in this browser without song text or paths. Share JSON files with other users.</p>
 <select id="recipeList" aria-label="Saved recipes"></select><div class="row"><button id="shelfSave" type="button">Save</button><button id="shelfLoad" type="button">Apply</button><button id="shelfDrop" type="button">Forget</button></div></section>
 <section class="panel stack"><h2>GPU benchmark</h2><div id="memoryForecast"></div>${check('Extended LM trials · cache and chunk sizes','extended_benchmark',false)}<p id="advice"></p><button id="applyRec" type="button" hidden>Apply measured settings</button><button type="button" id="measure">${icon('gauge')}Benchmark settings</button><button type="button" id="probeTokens">Compare installed tokenizers</button><p>Compares frozen LM loss on up to three training tracks. View results in Tools → Hardware.</p></section>
 <p>Check model and tokenizer licenses before distribution or commercial use.</p></div>
 </form><dialog id="confirmPlan"><h2>Review queue</h2><div id="previewRuns"></div><div class="row"><button id="backPlan">Back</button><button id="sendPlan" class="primary">Add to queue</button></div></dialog>
 <input id="loadConfig" type="file" accept=".json" hidden>`
 bindTraining(options)
}
function bindTraining(options){
 const form=$('#train'),f=form.elements,modal=$('#confirmPlan')
 let tracks=null,seq=0,plan=null
 const selected=()=>options.tokenizers.filter(x=>x.ready&&(f.tokenizer.value==='all'||(f.tokenizer.value==='subset'?[...form.querySelectorAll('.pickTok:checked')].some(c=>c.value===x.id):f.tokenizer.value===x.id)))
 function block(id,on){
  let b=$('#'+id);b.hidden=!on
  for(let el of b.querySelectorAll('input,select,textarea'))el.disabled=!on
 }
 function paint(){
  let target=f.target.value,lm=target!=='dit',dit=target!=='lm',keys=selected(),all=keys.length>1
  block('lmBlock',lm);block('triggerWrap',lm);block('ditBlock',dit);block('samplesBlock',lm)
  block('tokList',f.tokenizer.value==='subset')
  f.margin.disabled=!lm||f.checkpointing.value==='full'
  f.dit_margin.disabled=!dit||f.dit_checkpointing.value==='full'
  f.dit_scale.disabled=!dit||!f.dit_merge.checked
  f.score_share.disabled=!lm||!options.scores
  $('#tokHint').textContent=all?'Each tokenizer gets its own run and the same dataset split.':keys[0]?.id==='flash-audiotok-lm'?'Encodes the recording with its description and lyrics.':'Encodes audio directly. Each run trains a standard Flash LoRA.'
  const problems=[],list=[]
  for(let x of keys){
   const stem=(f.namedItem('name').value.trim()||'New run')+(all?'-'+x.suffix:'')
   if(dit)list.push([stem+'-DiT','DiT',f.dit_rank.value,f.dit_epochs.value])
   if(lm)list.push([stem,'LM',f.rank.value,f.epochs.value])
  }
  if(!keys.length)problems.push('Choose an installed tokenizer.')
  if(!options.encoder&&((dit&&f.dit_encoder.value==='acespec')||keys.some(x=>x.id==='flash-audiotok-lm')))problems.push('Audio encoder missing. Run Setup.bat.')
  if(lm&&!options.lm||dit&&!options.dit)problems.push('Flash model missing. Run Setup.bat.')
  if(list.some(x=>state.jobs.some(j=>j.toLowerCase()===x[0].toLowerCase())))problems.push('That run name is taken.')
  const search=lm&&f.sweep.checked
  f.samples.disabled=!lm||search
  block('sampleFields',lm&&f.samples.checked&&!search)
  f.sample_lyrics.disabled=!lm||search||!f.samples.checked||f.sample_instrumental.checked
  f.sample_use_dit.disabled=!(lm&&dit&&f.samples.checked&&f.dit_merge.checked&&!search)
  if(search){
   if(dit||keys.length!==1)problems.push('Choose one tokenizer and LM only for search.')
   else{
    const [base,target,rank,epochs]=list[0],r=Number(rank)
    list.splice(0,1,...[r,r,r<=64?r*2:Math.floor(r/2)].map((v,i)=>[base+'-T'+(i+1),target,v,Math.min(3,Number(epochs))]))
   }
   if(!tracks?.some(x=>x.role==='held'))problems.push('Reserve a validation track for search.')
  }
  const trialRanks=list.reduce((sum,row)=>sum+Number(row[2]),0)
  const required=5+(search?Math.max(0,Math.ceil(trialRanks*40000000/2**30)-4):0)+keys.length*((lm?4:0)+(dit?(f.dit_merge.checked?7:1):0))
  if(required>state.free)problems.push('Free more disk space or select fewer tokenizers.')
  const cleaned=text=>text.trim().split(/\r?\n/).map(x=>x.trim().replace(/\s+/g,' ')).filter(Boolean).join('\n')
  const size=chars(cleaned(f.sample_caption.value))+chars(f.sample_instrumental.checked?'[Instrumental]':cleaned(f.sample_lyrics.value))
  $('#sampleTextSize').textContent='Listening preview · '+size+' / 3,999 characters'
  $('#sampleTextSize').classList.toggle('key',size>3999)
  let train=tracks?.filter(x=>x.role==='train').length,held=tracks?.filter(x=>x.role==='held').length
  if(tracks){
   let bad=tracks.filter(x=>x.role!=='exclude'&&(!x.caption?.trim()||(!x.lyrics?.trim()&&(dit||f.lyrics_mode.value!=='omit'))))
   if(!train)problems.push('Add training tracks in Datasets.')
   if(bad.length)problems.push(bad.length+' incomplete · '+bad.slice(0,2).map(x=>x.name).join(', '))
  }
  $('#split').textContent=tracks?`${train} training · ${held} validation · ${tracks.length-train-held} excluded`:'Checking tracks…'
  $('#jobCount').textContent=list.length+(list.length===1?' job':' jobs')
  $('#jobPlan').innerHTML=list.map(([name,t,r,e],i)=>`<div class="jobRow"><span>${i+1}</span><div><strong>${esc(name)}</strong><p>${t} · Rank ${esc(r)} · Up to ${esc(e)} epochs</p></div></div>`).join('')
  $('#planFacts').innerHTML=line('Adapter format',lm?f.factorization.value.toUpperCase():'LoRA')+(dit?line('Latent encoder',f.dit_encoder.value==='luni'?'Luni':f.dit_encoder.value==='ms2'?'MS2':'AceSpec V2'):'')+line('Disk allowance',required+' GiB')+line('Free now',state.free+' GiB')+line('Audio samples',lm&&!search&&f.samples.checked?'Enabled':'Off')
  $('#planIssues').innerHTML=problems.length?problems.map(esc).join('<br>'):held===0?'Without validation tracks, early stopping and refitting are off.':''
  form.querySelector('[type=submit]').disabled=!!problems.length||!tracks
  $('#afterJob').textContent=state.queue.hold?'Queue on hold. Resume from Monitor.':state.job.action?'Jobs wait for the GPU. '+(state.queue.pending.length+1)+' ahead.':'Jobs run one at a time on this PC.'
  $('#measure').disabled=!train||!keys.length||!!state.job.action||!!state.queue.pending.length
  const rec=options.benchmark,valid=rec&&rec.gpu===state.gpu.name&&rec.dataset===f.dataset.value&&rec.tokenizer===keys[0]?.id&&JSON.stringify(rec.signature)===JSON.stringify([target,lm?+f.rank.value:32,lm?+f.limit.value:6144,lm?+f.accum.value:2,dit?+f.dit_rank.value:16,dit?+f.dit_window.value:12.8,lm?f.modules.value:'all',lm?f.optimizer.value:'adamw',dit?f.dit_encoder.value:'acespec',lm?f.factorization.value:'lora',lm?+f.ema_decay.value:0,lm?+f.loss_target.value:0])
  $('#advice').textContent=valid?rec.results.map(x=>x.target+' · '+x.mode+' · '+x.seconds+' s/step · '+x.peak+' GiB').join(' / '):state.job.action==='Benchmark'?'Benchmark running. Results appear here after the trials.':state.last?.action==='Benchmark'&&state.exit?'Benchmark failed. Check Monitor → Process log.':'Tests up to five songs without scores. Uses the first tokenizer and requires an idle GPU. No adapters are saved.'
  $('#applyRec').hidden=!valid
  memoryForecast(tracks,f,valid?rec:null)
 }
 async function loadTracks(){
  const req=++seq
  tracks=null;paint()
  let data=await api('tracks?n='+url(f.dataset.value))
  if(req!==seq||!form.isConnected)return
  tracks=data;paint()
 }
 function data(){
  let d={target:f.target.value,tokenizers:selected().map(x=>x.id),v4:true}
  for(const x of form.elements){
   if(!x.name||x.disabled||['target','tokenizer','profile','samples','sample_instrumental'].includes(x.name))continue
   d[x.name]=x.type==='number'?+x.value:x.type==='checkbox'?x.checked:x.value
  }
  if(!f.sample_instrumental.disabled&&f.sample_instrumental.checked)d.sample_lyrics='[Instrumental]'
  if(d.loss_chunk!=null)d.loss_chunk=Number(d.loss_chunk)
  return d
 }
 const set=(k,v)=>{const el=f.namedItem(k);if(!el||v==null)return;if(el.type==='checkbox')el.checked=v===true;else el.value=v}
 $('#probeTokens').onclick=async()=>{
  if(!confirm('Measure token predictability on up to three songs per installed tokenizer? No adapters are saved.'))return
  const d=data();d.name='Probe';d.trigger=d.trigger||d.dataset
  await api('lab/probe',d);toast('Tokenizer test started. Results appear in Tools → Hardware.')
 }
 form.oninput=()=>{dirty=true;$('#textErrors').hidden=true;paint()}
 form.onchange=e=>{
  const k=e.target.name
  if(k==='dataset'){f.trigger.value=f.dataset.value;loadTracks()}
  if(k==='profile')for(const [n,v] of Object.entries(trainProfiles[f.profile.value]||{}))set(n,v)
  if(k in trainProfiles.balanced)f.profile.value='custom'
  paint()
 }
 form.oninvalid=e=>{const el=e.target.closest('details');if(el)el.open=true}
 form.onsubmit=async e=>{
  e.preventDefault();e.stopPropagation()
  for(let x of form.elements)if(x.willValidate&&!x.validity.valid){let b=x.closest('details');if(b)b.open=true;x.reportValidity();return}
  plan=data()
  const warning=$('#textErrors')
  warning.hidden=true
  let result
  try{result=await api('train/preview',plan)}
  catch(e){warning.textContent=e.message;warning.hidden=false;warning.scrollIntoView({block:'nearest'});return}
  $('#previewRuns').innerHTML=`<p>${esc(plan.dataset)} · ${result.free_required} GiB disk allowance</p><p>${result.stats.train} training tracks or clips · ${result.stats.minutes} min · ${result.stats.captions} distinct captions · ${result.stats.held} held out</p>`+result.runs.map(r=>line(esc(r.name),r.target+(r.target==='DiT'?(plan.dit_encoder==='luni'?' · Luni':plan.dit_encoder==='ms2'?' · MS2':' · AceSpec V2'):'')+' · '+r.tracks+' tracks · Rank '+r.rank+' · α '+r.alpha+' · '+r.epochs+' epochs · LR '+r.lr)).join('')+`<p>${!plan.sweep&&(plan.sample_every||plan.sample_end||plan.sample_base)?'Audio sampling enabled.':'No audio will be generated.'} Jobs will use a snapshot of the current dataset.</p>`
  for(const r of result.runs){
   const m=r.exposure
   $('#previewRuns').insertAdjacentHTML('beforeend',`<p><b>${esc(r.name)}</b> · ${m.steps} planned steps · ${m.draws} draws<br>R_song ${m.R_song} · f ≈ ${m.f} · R_sec ≈ ${m.R_sec} · R_cap ${m.R_cap} · D ${m.D}</p>`)
  }
  $('#previewRuns').insertAdjacentHTML('beforeend','<p>Maximum first-pass budget. LM audio fraction is an upper estimate before text tokens. See Tools → Reports for measured results.</p>')
  if(result.notes?.length)$('#previewRuns').insertAdjacentHTML('beforeend',`<h3>Training text</h3><ul>${result.notes.map(s=>`<li>${esc(s)}</li>`).join('')}</ul>`)
  modal.showModal()
 }
 $('#backPlan').onclick=()=>modal.close()
 $('#sendPlan').onclick=async e=>{
  const b=e.currentTarget;b.disabled=true
  try{
   const r=await api('train',plan);archiveMode=false;dirty=false;modal.close();run=r.queued[0];phase='train';await refresh();await show('Monitor');toast('Queued '+r.queued.length+' job(s)')
  }catch(err){modal.close();toast(err.message,true)}finally{b.disabled=false}
 }
 $('#applyRec').onclick=()=>{
  for(const r of options.benchmark.results){
   let prefix=r.target==='DiT'?'dit_':''
   set(prefix+'checkpointing',r.mode);set(prefix+'margin',r.margin)
   if(!prefix){set('loss_chunk',r.loss_chunk||256);set('reuse_cache',!!r.reuse_cache)}
  }
  dirty=true;paint()
 }
 $('#measure').onclick=async()=>{
  if(!confirm('Run paired test updates on this dataset? This may take several minutes. No music or training checkpoints will be created.'))return
  const d=data()
  d.name='GPU benchmark';d.tokenizers=d.tokenizers.slice(0,1);d.sample_use_dit=d.sample_end=d.sample_base=false;d.sample_every=0
  await api('benchmark',d);measuring=true;await refresh();paint();toast('Benchmark running. Results will appear here.')
 }
 let measuring=!!state.job.action
 form.updatePlan=async()=>{
   if(measuring&&!state.job.action)Object.assign(options,await api('training-options'))
   measuring=!!state.job.action
   if(form.isConnected)paint()
 }
 $('[data-action=saveplan]').onclick=()=>{
  const d=data()
  delete d.name;delete d.dataset
  d.samples=f.samples.checked&&!f.samples.disabled
  d.sample_instrumental=f.sample_instrumental.checked&&d.samples
  const include=$('#trainText').checked
  if(!include)for(const k of ['sample_caption','sample_lyrics','trigger'])delete d[k]
  exportSettings('training',d)
  toast(include?'Exported with sample text and trigger.':'Exported without dataset, prompt or lyrics.')
 }
 const shelf=()=>JSON.parse(localStorage.studioRecipes||'[]')
 function renderShelf(){
  $('#recipeList').innerHTML=labChoices(shelf().map((x,i)=>[String(i),x.label]))
  $('#shelfLoad').disabled=$('#shelfDrop').disabled=!shelf().length
 }
 renderShelf()
 $('#shelfSave').onclick=()=>{
  const label=prompt('Recipe name')?.trim()
  if(!label)return
  const d=data()
  for(const key of ['name','dataset','trigger','sample_caption','sample_lyrics'])delete d[key]
  d.samples=false
  localStorage.studioRecipes=JSON.stringify([{label,version:1,kind:'training',settings:d},...shelf().filter(x=>x.label!==label)])
  renderShelf()
 }
 $('#shelfDrop').onclick=()=>{
  const list=shelf();list.splice(+$('#recipeList').value,1)
  localStorage.studioRecipes=JSON.stringify(list);renderShelf()
 }
 $('#shelfLoad').onclick=()=>$('#loadConfig').onchange({target:{files:[new Blob([JSON.stringify(shelf()[+$('#recipeList').value])])]}})
 $('[data-action=loadplan]').onclick=()=>$('#loadConfig').click()
 $('#loadConfig').onchange=async e=>{
  const file=e.target.files[0];if(!file)return
  try{
   if(file.size>50000)throw Error()
   const {version,kind,settings:d}=JSON.parse(await file.text())
   if(kind&&kind!=='training')throw Error()
   if(d.dit_encoder==='luni'&&!state.components?.luni)throw Error()
   if(d.dit_encoder==='ms2'&&!state.components?.ms2)throw Error()
   if(version!==1||!['lm','dit','both'].includes(d.target)||!Array.isArray(d.tokenizers)||!d.tokenizers.length||!d.tokenizers.every(id=>options.tokenizers.some(x=>x.ready&&x.id===id)))throw Error()
   if(dirty&&!confirm('Replace the current training settings?'))return
   const fields=new Set([...form.elements].map(x=>x.name))
   for(let [k,v] of Object.entries(d))if(fields.has(k)&&!['name','dataset','trigger','sample_caption','sample_lyrics','profile','tokenizer'].includes(k)&&['number','string','boolean'].includes(typeof v))set(k,v)
   f.profile.value='custom';f.tokenizer.value=d.tokenizers.length===1?d.tokenizers[0]:'subset'
   for(let x of form.querySelectorAll('.pickTok'))x.checked=d.tokenizers.includes(x.value)
   f.samples.checked=d.samples??!!(d.sample_every||d.sample_base||d.sample_end)
   for(const k of ['sample_caption','sample_lyrics','trigger'])if(typeof d[k]==='string')set(k,d[k])
   f.sample_instrumental.checked=d.sample_instrumental===true||d.sample_lyrics==='[Instrumental]'
   localStorage.experience='expert';modeButton();dirty=true;paint();toast('Settings imported. Check your local dataset and sample text.')
  }catch{toast('Invalid preset or missing tokenizer or encoder.',true)}
  e.target.value=''
 }
 if(restoreDraft){
  const d=restoreDraft;restoreDraft=null
  f.dataset.value=d.dataset;f.trigger.value=d.dataset;f.namedItem('name').value=d.name
  const file=new Blob([JSON.stringify({version:1,kind:'training',settings:d.settings})])
  $('#loadConfig').onchange({target:{files:[file]}})
 }
 loadTracks()
}
