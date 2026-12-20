/* Flash-specific arrangement and same-code listening tools. */
function routeFields(){
 const paths=[['flash','Flash audio']]
 if(state.components?.yue2)paths.push(['yue2','YuE2 only · skip Flash audio'],['both','Flash and YuE2 · same codes'])
 return drop('Audio output','audio_route',paths,draft?.audio_route||'flash')+
 '<div id="yueControls" hidden>'+select('YuE2 synthesis steps','yue_steps',['8','12','16','24','32'],String(draft?.yue2_steps||draft?.yue_steps||16))+
 '<p>16 is the reference setting. YuE2 uses the LM codes and replaces the Flash DiT. The singer can change.</p></div>'+
 (!state.components?.yue2?btn('settings','Get YuE2','','compact'):'')+
 (state.components?.lvw_head?'<div id="residual" hidden>'+check('LvW correction · experimental','lvw_refine',draft?.lvw_refine||false)+'</div>':'')
}
function syncRoute(){
 const form=$('#render')
 if(!form)return
 const f=form.elements,direct=f.audio_route.value==='yue2'
 $('#yueControls').hidden=f.audio_route.value==='flash'
 f.dit.disabled=direct
 if(f.hissyfilter)f.hissyfilter.disabled=direct
 if($('#residual'))$('#residual').hidden=direct||f.dit.value!=='@lvw'
 if(direct)$('#ditNote').textContent='Direct YuE2 skips the Flash audio stage and its filters. Flash sampling controls are ignored.'
}
function setupSections(){
 const field=$('#songLyrics'),f=$('#render').elements
 const sets={
 'Solo lead':['Verse 1','Pre-Chorus','Chorus','Verse 2','Chorus','Bridge','Final Chorus'],
 'Duet':['Verse 1 - Female','Verse 2 - Male','Chorus - Together','Bridge - Male','Final Chorus - Together'],
 'Bilingual':['Verse 1','Chorus','Verse 2','Chorus','Bridge','Final Chorus'],
 'Rap and hook':['Intro','Verse 1 - Rap','Chorus - Sung','Verse 2 - Rap','Breakdown','Final Chorus'],
 'Instrumental arc':['Intro','Build','Drop','Breakdown','Outro']}
 field.insertAdjacentHTML('beforebegin','<details class="sectionBuilder"><summary>Arrange sections and check prompt</summary><div class="stack">'+
 '<div class="row"><select aria-label="Section template" id="sectionPreset">'+opt(Object.keys(sets),'')+'</select><button type="button" id="addSections">Append template</button></div>'+
 '<div class="fields"><label>Verse language<input id="verseLang" placeholder="English"></label><label>Hook language<input id="hookLang" placeholder="Icelandic"></label></div>'+
 '<p>Templates append editable tags. Drag or use arrows to reorder your existing sections. Lyrics travel with their heading.</p><div id="sectionOrder"></div><button type="button" id="checkPrompt">Review prompt</button><pre id="promptReview" hidden></pre></div></details>')
 const parts=()=>field.value.trim().split(/\n(?=\s*\[[^\]\n]+\])/).map(x=>x.trim()).filter(Boolean)
 function move(a,b){
  const blocks=parts()
  if(!Number.isInteger(a)||a<0||a>=blocks.length||b<0||b>=blocks.length)return
  blocks.splice(b,0,blocks.splice(a,1)[0]);field.value=blocks.join('\n\n')
  field.dispatchEvent(new Event('input',{bubbles:true}))
 }
 function paint(){
  const blocks=parts(),box=$('#sectionOrder')
  box.replaceChildren()
  blocks.forEach((v,i)=>{
   const row=document.createElement('div')
   row.className='between';row.draggable=true
   row.innerHTML='<span>'+esc(v.split('\n')[0].slice(0,55))+'</span><div class="row"><button type="button" class="compact" aria-label="Move up">↑</button><button type="button" class="compact" aria-label="Move down">↓</button></div>'
   row.querySelectorAll('button').forEach((b,k)=>{b.disabled=k?i===blocks.length-1:i===0;b.onclick=()=>move(i,i+(k?1:-1))})
   row.ondragstart=e=>e.dataTransfer.setData('application/x-flash-section',String(i))
   row.ondragover=e=>e.preventDefault()
   row.ondrop=e=>{e.preventDefault();const n=e.dataTransfer.getData('application/x-flash-section');if(n!=='')move(Number(n),i)}
   box.append(row)
  })
  $('#promptReview').hidden=true
 }
 $('#addSections').onclick=()=>{
  const preset=$('#sectionPreset').value
  const lines=sets[preset].map(x=>{
   const lang=preset==='Bilingual'?$(x.includes('Chorus')?'#hookLang':'#verseLang').value.trim():''
   return '['+x+(lang?' - '+lang:'')+']'
  })
  field.value=[field.value.trim(),...lines].filter(Boolean).join('\n\n')+'\n'
  field.dispatchEvent(new Event('input',{bubbles:true}))
 }
 $('#checkPrompt').onclick=()=>{
  const notes=[],out=$('#promptReview'),lyrics=field.value.trim(),caption=f.caption.value.trim()
  if(!caption)notes.push('Add a sound description.')
  if(!lyrics.replace(/\[[^\]]+\]/g,'').trim())notes.push('Tags alone produce instrumental music.')
  if(!f.language.value)notes.push('Language will be inferred.')
  if(chars(lyrics+caption)>3999)notes.push('Prompt exceeds the Studio limit.')
  if(/rasp|grit|husky/i.test(caption)&&/clean vocal|pure tone/i.test(caption))notes.push('Check conflicting vocal directions.')
  if(f.audio_route.value!=='flash')notes.push('YuE2 can change vocal texture.')
  out.hidden=false;out.textContent=[...notes,'','# Caption',caption,'','# Lyric',lyrics].join('\n')
 }
 field.addEventListener('input',paint)
 $('#render').addEventListener('change',()=>{syncRoute();paint()})
 paint();syncRoute()
}
function replayBox(f,index){
 if(!f.codes)return ''
 const choices=[['','Original Flash'],...(state.components?.lvw?[['@lvw','LvW f4']]:[]),...(state.dit_models||[]).map(n=>[n,n])]
 return '<details class="replayBox"><summary>Render the same music codes</summary><div class="stack"><p>Reuse the exact LM performance. Change only how it sounds.</p>'+
 labSelect('replay-'+index,'Flash renderer',choices,'')+btn('replay:'+index,'Render Flash copy','','compact')+
 (state.components?.yue2?labSelect('synthesis-'+index,'YuE2 steps',named(['8','12','16','24','32']),'16')+btn('yue2:'+index,'Render YuE2 copy','','compact'):btn('settings','Get YuE2','','compact'))+'</div></details>'
}
async function replayFlash(i){
 const dit=$('#replay-'+i).value,f=files[i]
 const result=await api('replay-codes',{id:f.id,dit,sampler:dit==='@lvw'?'euler':'midpoint',steps:dit==='@lvw'?4:24,save_mp3:true})
 toast(result.queued.length+' queued');await refresh()
}
function memoryForecast(tracks,f,rec){
 const peaks=(rec?.results||[]).map(r=>Number(r.peak)).filter(Number.isFinite)
 document.getElementById('memoryForecast').textContent=peaks.length?'Highest measured peak for these trials was '+Math.max(...peaks)+' GiB. Longer tracks can require more memory.':'Run the benchmark to measure peak GPU memory for these settings.'
}
function setupBatch(){
 const box=document.createElement('details')
 $('#songs').before(box)
 box.innerHTML='<summary>Batch edit metadata</summary><div class="stack"><label>Language code<input id="bulkLang" maxlength="3"></label><label>Vocal description<input id="bulkVoice" maxlength="220"></label><label><input id="bulkMissing" type="checkbox" checked> Only fill empty vocal and language fields</label><label>Append to every caption<input id="bulkAppend" maxlength="240"></label><button id="bulkPreview">Preview entire dataset</button><pre id="bulkDiff" style="white-space:pre-wrap;max-height:18rem;overflow:auto"></pre><button id="bulkApply" hidden>Apply preview</button><button id="bulkUndo">Undo last batch edit</button></div>'
 const target=dataset,path='batch-edit?n='+url(target),apply=$('#bulkApply'),diff=$('#bulkDiff')
 let revision=''
 box.oninput=()=>{revision='';apply.hidden=true;diff.textContent=''}
 async function submit(action){
  if(dirty)return toast('Save your current track first.')
  const body={action,revision,language:$('#bulkLang').value.trim().toLowerCase(),voice:$('#bulkVoice').value,append:$('#bulkAppend').value,missing:$('#bulkMissing').checked}
  try{
   const result=await api(path,body)
   if(!box.isConnected||target!==dataset)return
   if(action!=='preview'){await datasets();return}
   revision=result.revision
   apply.hidden=!result.changes.length
   diff.textContent=result.changes.length+' tracks would change\n'+result.changes.map(c=>c.name+'\n'+Object.entries(c.fields).map(([k,[a,b]])=>k+' · '+(a||'empty')+' → '+b).join('\n')).join('\n\n')
  }catch(e){toast(e.message)}
 }
 $('#bulkPreview').onclick=()=>submit('preview')
 apply.onclick=()=>submit('apply')
 $('#bulkUndo').onclick=()=>{if(confirm('Restore the metadata from before the last batch edit?'))submit('undo')}
}
function setupStaff(){
 const f=$('#render').elements
 const host=document.createElement('div')
 $('#covers').append(host)
 host.innerHTML='<div class="row"><button type="button" id="staffPreview">Preview score</button><button type="button" id="staffSettings">Use ABC key, meter and tempo</button><button type="button" id="staffSave" hidden>Export SVG</button></div><div id="staff" style="overflow:auto"></div>'
 const staff=$('#staff'),save=$('#staffSave')
 let source
 $('#staffPreview').onclick=async()=>{
  try{
   if(!window.ABCJS)await new Promise((ok,fail)=>{
    const script=document.createElement('script')
    script.src='/ui/abcjs.js';script.onload=ok;script.onerror=()=>fail(Error('Run Setup to install the Flash score viewer.'))
    document.head.append(script)
   })
   source=f.score.value
   staff.replaceChildren()
   ABCJS.renderAbc(staff,source,{responsive:'resize'})
   save.hidden=!staff.querySelector('svg')
   if(save.hidden)toast('Enter a valid ABC score.')
  }catch(e){toast(e.message)}
 }
 save.onclick=()=>{
  if(source!==f.score.value)return toast('Preview the edited score first.')
  const svg=staff.querySelector('svg').cloneNode(true)
  svg.style.color='black'
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'}))
  a.download='score.svg';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
 }
 $('#staffSettings').onclick=()=>{
  const text=f.score.value,key=text.match(/^K:\s*([A-G][#b]?)(m|min|minor|maj|major)?\s*$/im)
  const meter=text.match(/^M:\s*(\d+)\/4\s*$/m),tempo=text.match(/^Q:\s*(?:1\/4\s*=\s*)?(\d+)\s*$/m)
  const changed=[]
  function set(field,value){
   if(!field||field.disabled||field.options&&![...field.options].some(o=>o.value===value))return
   field.value=value;field.dispatchEvent(new Event('change',{bubbles:true}));changed.push(value)
  }
  if(key)set(f.keyscale,key[1]+(/^m(in|inor)?$/i.test(key[2])?' minor':' major'))
  if(meter)set(f.timesignature,meter[1])
  if(tempo&&+tempo[1]>0&&+tempo[1]<=300)set(f.bpm,tempo[1])
  toast(changed.length?'Applied '+changed.join(' · '):'No supported headers found.')
 }
}
