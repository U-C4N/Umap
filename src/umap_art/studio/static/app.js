import { bootstrap, request, mutate, upload, artifactUrl, requestId } from './api.js';
import { t, language, languageOptions, setLanguage } from './i18n.js';
import { reconcileRefreshDraft } from './drafts.js';

const root = document.getElementById('app');
const S = {
  config:null, screen:'home', maps:[], drafts:[], map:null, spec:null, draft:null,
  pageId:null, selected:null, preview:null, lastPreview:null, jobs:new Map(),
  error:null, issues:[], needsData:false, mobileTab:'preview', mode:'select', zoom:1,
  modal:null, history:[], exportArtifacts:[], exportBusy:false, busy:false, wizard:null,
  draftStatus:'', saving:false, draftEpoch:0, csvFile:null, csvPhotos:[], csvPhotoPaths:{},
  importEntries:[], importRecipe:null, importMissing:null, draftBaseRevision:null,
  wizardDraft:null, wizardJob:null, regions:null,
  overlayAnchors:{},
};
let saveTimer, toastTimer, validationTimer, wizardSaveTimer, savingPromise = null, wizardSavingPromise=null, selectedDrag = null;
const clone = value => structuredClone(value);
const same = (a,b) => JSON.stringify(a) === JSON.stringify(b);
const id = value => encodeURIComponent(value);
const node = (tag, attrs = {}, ...children) => {
  const element = document.createElement(tag);
  for (const [key,value] of Object.entries(attrs)) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') element.className = value;
    else if (key === 'text') element.textContent = value;
    else if (key.startsWith('on')) element.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === 'value') element.value = value;
    else if (key === 'checked' || key === 'disabled' || key === 'hidden') element[key] = !!value;
    else element.setAttribute(key,value === true ? '' : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child !== null && child !== undefined && child !== false) element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return element;
};
const svgNode = (tag, attrs={}, ...children) => {
  const element = document.createElementNS('http://www.w3.org/2000/svg',tag);
  for (const [key,value] of Object.entries(attrs)) {
    if (key.startsWith('on')) element.addEventListener(key.slice(2).toLowerCase(),value);
    else element.setAttribute(key,String(value));
  }
  for (const child of children) element.append(child instanceof Node ? child : document.createTextNode(String(child)));
  return element;
};
const button = (label, action, attrs={}) => node('button',{type:'button',class:'btn',onclick:action,...attrs},label);
const hint = value => node('p',{class:'help'},value);
const section = (title,...children) => node('section',{class:'field-section'},node('h3',{},title),...children);
const selectedPlace = () => S.spec?.places?.find(p => p.id === S.selected);
const dirty = () => !!(S.map && S.spec && !same(S.map.spec,S.spec));
const field = (label,input) => node('label',{},node('span',{},label),input);
function textInput(value,onchange,attrs={}) {
  return node('input',{type:'text',value:value ?? '',oninput:event=>onchange(event.target.value),...attrs});
}
function numberInput(value,onchange,attrs={}) {
  return node('input',{type:'number',value:value ?? '',step:'any',oninput:event=>onchange(event.target.value === '' ? null : Number(event.target.value)),...attrs});
}
function selectInput(value,options,onchange,attrs={}) {
  const input = node('select',{onchange:event=>onchange(event.target.value),...attrs},options.map(option=>{
    const [key,label] = Array.isArray(option) ? option : [option,option];
    return node('option',{value:key},label);
  })); input.value=value; return input;
}
function toast(message) {
  const target=document.getElementById('toast'); target.textContent=message; target.classList.add('visible');
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>target.classList.remove('visible'),3400);
}
function showError(error) {
  S.error=error; S.busy=false; S.exportBusy=false; render();
  const path=error.details?.field_path || error.details?.field;
  if (path) focusField(path);
}
function focusField(path,placeId=null) {
  if(placeId){S.selected=placeId;S.mobileTab='places';render();}
  const matching=Array.from(document.querySelectorAll('[data-field]')).find(el=>el.dataset.field===path || path.endsWith(el.dataset.field));
  if(matching){matching.classList.add('field-error');matching.focus();matching.scrollIntoView({block:'center',behavior:'smooth'});}
}
function humanDate(value) {
  if(!value)return '';
  const date = new Date(typeof value === 'number' ? value*1000 : value);
  return Number.isNaN(date.getTime()) ? '' : new Intl.DateTimeFormat(language,{dateStyle:'medium',timeStyle:'short'}).format(date);
}
function update(path,value,{rerender=false}={}) {
  const keys=path.split('.');let object=S.spec;
  keys.slice(0,-1).forEach(key=>object=object[key] ??= {});object[keys.at(-1)]=value;
  draftChanged();if(rerender)render();
}
function updatePlace(key,value,rerender=false) {
  const place=selectedPlace(); if(!place)return;
  if(value === null && ['bearing','reference_photo'].includes(key)) delete place[key]; else place[key]=value;
  draftChanged();if(rerender)render();
  else if(['bearing','coordinates'].includes(key)){
    const overlay=document.querySelector('[data-testid="map-overlay"]');
    if(overlay&&canInteract())overlay.replaceWith(mapOverlay(previewPage()));
  }
}
function draftChanged() {
  S.error=null;S.issues=[];S.needsData=false;S.draftStatus='autosaving';S.draftEpoch++;
  refreshSaveStatus();clearTimeout(saveTimer);saveTimer=setTimeout(saveDraft,500);
  clearTimeout(validationTimer);validationTimer=setTimeout(validateDraft,900);
}
function refreshSaveStatus() {
  const target=document.querySelector('[data-testid="save-status"]');
  if(target){target.replaceChildren(...[node('span',{class:`status-dot ${dirty()?'dirty':''}`}),node('span',{},dirty()?t('unsaved'):t('saved')),S.draftStatus?node('span',{class:'draft-status'},`· ${t(S.draftStatus)}`):null].filter(Boolean));}
  const apply=document.querySelector('[data-testid="apply"]');if(apply)apply.disabled=S.busy || !dirty();
  const heading=document.querySelector('[data-testid="project-heading"]');if(heading)heading.textContent=S.spec?.title || t('untitled');
}
async function saveDraft() {
  if(!S.spec || !S.map)return;
  if(savingPromise){await savingPromise;if(S.draftEpoch !== S._savedEpoch)return saveDraft();return;}
  const epoch=S.draftEpoch,mapId=S.map.map_id,spec=clone(S.spec),existing=S.draft;
  const body={map_id:mapId,base_revision:S.draftBaseRevision ?? S.map.revision,spec,ui:{selected:S.selected,page_id:S.pageId}};
  savingPromise=(async()=>{
    try {
      const response=existing?await mutate(`/api/drafts/${id(existing.draft_id)}`,{...body,draft_version:existing.draft_version},'PUT'):await mutate('/api/drafts',body);
      if(S.map?.map_id===mapId){S.draft=response;sessionStorage.setItem(`umap-draft-${mapId}`,response.draft_id);S._savedEpoch=epoch;S.draftStatus='draftSaved';refreshSaveStatus();}
    } catch(error) {
      if(S.map?.map_id===mapId){S.draftStatus='draftError';refreshSaveStatus();toast(`${t('draftError')}: ${error.message}`);}
    } finally {savingPromise=null;}
  })();
  await savingPromise;
  if(S.map?.map_id===mapId && epoch!==S.draftEpoch){clearTimeout(saveTimer);saveTimer=setTimeout(saveDraft,100);}
}
async function validateDraft() {
  if(!S.map || !S.spec)return;
  const epoch=S.draftEpoch,mapId=S.map.map_id;
  try{
    const result=await mutate(`/api/maps/${id(mapId)}/validate`,{spec:S.spec});
    if(epoch===S.draftEpoch && S.map?.map_id===mapId){S.issues=result.issues || [];S.needsData=!!result.needs_data;refreshValidation();}
  }catch{/* Apply returns the authoritative error without interrupting typing. */}
}
function refreshValidation(){
  const target=document.querySelector('[data-testid="validation-results"]');
  if(target)target.replaceWith(validationBox());
}
function validationBox(){
  const issues=S.issues;
  const box=node('div',{'data-testid':'validation-results',hidden:!issues.length && !S.needsData,class:`validation-box ${!issues.length && !S.needsData?'ok':''}`});
  if(S.needsData)box.append(node('p',{},t('needsData')));
  for(const issue of issues.slice(0,8))box.append(button(`${issue.code}: ${issue.message}`,()=>focusField(issue.field_path || '',issue.place_id),{class:'btn btn-quiet btn-sm',style:'white-space:normal;text-align:left;display:block;color:inherit'}));
  if(S.needsData)box.append(button(t('refresh'),()=>applyDraft(true),{class:'btn btn-sm btn-primary',style:'margin-top:8px','data-testid':'source-refresh'}));
  return box;
}

function brand() {return button(node('span',{class:'row'},node('span',{class:'brand-symbol'},'u.'),node('span',{class:'brand-word'},'umap',node('small',{},'STUDIO'))),goHome,{class:'brand','aria-label':'Umap Studio'});}
function langControl(){return selectInput(language,languageOptions,value=>{setLanguage(value);render();},{class:'language-select','aria-label':t('uiLanguage'),'data-testid':'language-select'});}
function quitControl(){return S.config?.can_shutdown?button('⏻',quitStudio,{class:'icon-button','aria-label':t('quitStudio'),title:t('quitStudio'),'data-testid':'studio-exit'}):null;}
async function quitStudio(){
  clearTimeout(saveTimer);clearTimeout(wizardSaveTimer);clearTimeout(validationTimer);
  await saveWizardDraft();await saveDraft();
  try{
    await mutate('/api/shutdown',{});S.jobs.clear();S.draftStatus='';
    root.replaceChildren(node('main',{class:'loading-screen'},node('span',{class:'brand-symbol'},'u.'),node('h1',{},t('studioClosed')),node('p',{},t('studioClosedHint'))));
  }catch(error){showError(error);}
}
function header(editor=false){
  if(!editor)return node('header',{class:'app-header'},brand(),node('nav',{class:'header-nav'},node('span',{class:'header-local'},node('span',{class:'status-dot'}),t('local')),button(t('openProject'),()=>openModal('open'),{class:'btn btn-outline'}),langControl(),quitControl()));
  return node('header',{class:'app-header editor-header'},
    node('div',{class:'editor-identity'},button(node('span',{class:'brand-symbol'},'u.'),goHome,{class:'brand','aria-label':t('home')}),
      node('div',{class:'project-heading'},node('h1',{'data-testid':'project-heading'},S.spec.title || t('untitled')),
        node('div',{class:'save-status','data-testid':'save-status'},node('span',{class:`status-dot ${dirty()?'dirty':''}`}),dirty()?t('unsaved'):t('saved')))),
    node('nav',{class:'header-nav'},node('div',{class:'editor-actions'},
      button(t('history'),showHistory,{class:'btn btn-quiet','data-testid':'history'}),
      button(node('span',{class:'apply-label'},t('apply')),()=>applyDraft(false),{class:'btn btn-outline',disabled:!dirty() || S.busy,'data-testid':'apply'}),
      button(t('export'),()=>{S.exportArtifacts=[];openModal('export');},{class:'btn btn-primary','data-testid':'export',disabled:S.busy || !S.map.dataset_id})),langControl(),quitControl()));
}
function decorativeMap(type='poster'){
  const svg=svgNode('svg',{viewBox:'0 0 190 210','aria-hidden':'true'});
  svg.append(svgNode('rect',{width:190,height:210,fill:type==='guide'?'#eaf0ee':'#eef1e8'}));
  svg.append(svgNode('path',{d:'M137 -10L172 -10L150 38 163 72 148 110 158 145 135 183 130 225 95 225 111 177 123 142 117 109 132 72 124 34Z',fill:type==='guide'?'#9cb8c5':'#b9cbbd'}));
  for(let y=5;y<215;y+=17)for(let x=4;x<125;x+=18){if((x+y)%3)svg.append(svgNode('rect',{x:x+(y%4),y,width:10+(x%6),height:9+(y%5),fill:type==='atlas'?'#344a42':type==='guide'?'#6d8c97':'#97a591',transform:`rotate(-11 ${x} ${y})`}));}
  ['M-5 62L95 76 191 22','M5 170L73 121 189 152','M40 0L66 210','M0 111L190 99','M87 0L89 88 109 210'].forEach(d=>svg.append(svgNode('path',{d,fill:'none',stroke:'#fefdf7','stroke-width':6})));
  if(type!=='atlas'){[[47,62],[88,142],[117,80]].forEach(([cx,cy],index)=>svg.append(svgNode('circle',{cx,cy,r:8,fill:'#a27553',stroke:'#fff','stroke-width':1.5}),svgNode('text',{x:cx,y:cy+3,'text-anchor':'middle','font-size':8,fill:'white'},index+1)));}
  if(type==='field-cards'){svg.append(svgNode('rect',{x:0,y:136,width:190,height:74,fill:'#fffefb'}),svgNode('rect',{x:9,y:146,width:87,height:56,fill:'#c7d2bf'}),svgNode('path',{d:'M17 194L17 160 49 149 84 162 84 194Z',fill:'#879e89'}),svgNode('path',{d:'M78 80L78 48M70 58L78 48 86 58',fill:'none',stroke:'#a27553','stroke-width':4}));}
  if(type==='pocket'){svg.append(svgNode('rect',{x:8,y:152,width:175,height:48,fill:'#fffefb'}));for(let y=161;y<194;y+=10)svg.append(svgNode('path',{d:`M17 ${y}H172`,stroke:'#c9d5c4','stroke-width':2}));}
  return svg;
}
function presetCard(preset,demo=true){
  const key=preset.id;return button(node('div',{},node('div',{class:'preset-art'},node('span',{class:'preset-number'},`0${['poster','guide','atlas','pocket','field-cards'].indexOf(key)+1}`),decorativeMap(key)),node('div',{class:'card-copy'},node('h3',{},t(key)),node('p',{},t(`${key}Hint`)))),()=>demo?createDemo(key):startWizard(key),{class:'preset-card','data-testid':`${demo?'demo':'preset'}-${key}`});
}
function home(){
  const hero=node('section',{class:'hero'},node('div',{class:'hero-copy'},node('span',{class:'eyebrow'},t('eyebrow')),node('h1',{},t('headline')),node('p',{},t('intro')),
    node('div',{class:'hero-actions'},button(`${t('start')}  ↗`,()=>startWizard(),{class:'btn btn-primary','data-testid':'new-project'}),button(t('open'),()=>openModal('open'),{class:'btn btn-outline','data-testid':'open-project'})),node('div',{class:'hero-footnote'},node('span',{class:'status-dot'}),t('offline'))),
    node('div',{class:'hero-art'},node('span',{class:'art-tag'},'40.9850° N  /  29.0250° E'),node('div',{class:'map-poster'},decorativeMap(),node('h3',{},'KADIKÖY'),node('p',{},t('poster'))),node('div',{class:'mini-card'},node('p',{},t('field-cards')),decorativeMap('field-cards')),node('span',{class:'thumb-caption'},'1 : 5 000  ·  U-MAP')));
  const recent=node('section',{},node('div',{class:'section-title'},node('h2',{},t('recent')),node('p',{},t('localBadge'))));
  if(!S.maps.length && !S.drafts.length)recent.append(node('div',{class:'empty-projects'},t('noProjects')));
  else{
    const list=node('div',{class:'project-list'});
    for(const map of S.maps)list.append(button(node('div',{},node('h3',{},map.title || t('untitled')),node('div',{class:'row'},node('span',{},`${t(map.layout==='field_cards'?'field-cards':map.layout)} · r${map.revision}`),node('span',{},humanDate(map.updated_at)))),()=>openMap(map.map_id),{class:'project-card','data-testid':`project-${map.map_id}`}));
    for(const draft of S.drafts)list.append(button(node('div',{},node('h3',{},draft.title || draft.spec?.title || t('draft')),node('span',{class:'tag'},`${t('draft')} · r${draft.base_revision || 1}`)),()=>recoverDraft(draft.draft_id),{class:'project-card','data-testid':`draft-${draft.draft_id}`}));
    recent.append(list);
  }
  return node('main',{class:'home'},hero,node('section',{},node('div',{class:'section-title'},node('h2',{},t('examples')),node('p',{},t('examplesHint'))),node('div',{class:'preset-grid'},S.config.presets.map(p=>presetCard(p)))),recent,node('footer',{class:'home-footer'},node('span',{},'UMAP STUDIO  /  '+S.config.version)));
}
async function goHome(){
  clearTimeout(wizardSaveTimer);if(S.screen==='wizard')await saveWizardDraft();clearTimeout(saveTimer);await saveDraft();S.screen='home';S.map=null;S.spec=null;S.error=null;S.modal=null;S.preview=null;
  await loadProjects();render();
}
async function loadProjects(){try{const result=await request('/api/maps');S.maps=result.maps || [];S.drafts=result.drafts || [];}catch(error){S.error=error;}}
function startWizard(preset='poster'){
  const defaults=S.config.presets.find(p=>p.id===preset)?.spec;
  S.wizard={preset,mapLanguage:language==='tr'?'tr':'en',search:'',candidates:[],candidate:null,lat:null,lon:null,title:'',subtitle:'',theme:defaults?.style?.theme || 'vintage',size:preset==='pocket'||preset==='field-cards'?'A5':'A4',orientation:'portrait',scale:5000,station:'',bearing:null,photo:null,photoName:'',searching:false};
  S.wizardDraft=null;S.screen='wizard';S.error=null;render();
}
function wizardSpec(){
  const w=S.wizard,preset=S.config.presets.find(p=>p.id===w.preset),spec=clone(w.importSpec || preset.spec);
  if(!w.importSpec || w.locationModified || !spec.area?.bbox)spec.area={center:[w.lon,w.lat],place:null,bbox:null,scale_denominator:w.scale};
  spec.source={...(spec.source||{}),snapshot:null,offline:!!w.savedArea};
  if(w.savedArea && w.datasetId)spec.source.include_ocean=w.includeOcean;
  spec.page={...spec.page,size:w.size,orientation:w.orientation};spec.style={...spec.style,theme:w.theme};
  spec.language=w.importSpec?.language || w.mapLanguage || S.wizardDraft?.spec?.language || 'en';
  spec.title=w.title || w.candidate?.label?.split(',')[0] || t('untitled',spec.language);spec.subtitle=w.subtitle;if(!w.importSpec)spec.places=[];
  if(w.preset==='field-cards'){
    const first=spec.places?.[0] || {id:w.stationId ||= crypto.randomUUID(),coordinates:[w.lon,w.lat]};
    Object.assign(first,{label:w.station,bearing:w.bearing,reference_photo:w.photo});
    if(!spec.places?.length)spec.places=[first];
  }
  return spec;
}
function wizardChanged(){clearTimeout(wizardSaveTimer);wizardSaveTimer=setTimeout(saveWizardDraft,500);}
async function saveWizardDraft(){
  if(S.screen!=='wizard'||!S.wizard)return;
  if(wizardSavingPromise){await wizardSavingPromise;return saveWizardDraft();}
  const wizard=S.wizard,existing=S.wizardDraft,body={spec:wizardSpec(),ui:{screen:'wizard',wizard:clone(wizard)}};
  wizardSavingPromise=(async()=>{
    try{const result=existing?await mutate(`/api/drafts/${id(existing.draft_id)}`,{...body,draft_version:existing.draft_version},'PUT'):await mutate('/api/drafts',body);if(S.wizard===wizard)S.wizardDraft=result;}
    catch(error){toast(`${t('draftError')}: ${error.message}`);}
    finally{wizardSavingPromise=null;}
  })();await wizardSavingPromise;
}
function openImportedWizard(spec){
  const layout=spec.page?.layout || 'classic';
  const preset=layout==='field_cards'?'field-cards':layout==='classic'?'atlas':layout;
  startWizard(preset);
  const w=S.wizard,first=spec.places?.[0],a=spec.area || {};
  const center=a.center || (a.bbox?[(a.bbox[0]+a.bbox[2])/2,(a.bbox[1]+a.bbox[3])/2]:null);
  Object.assign(w,{importSpec:clone(spec),mapLanguage:spec.language,locationModified:false,title:spec.title || '',subtitle:spec.subtitle || '',theme:spec.style?.theme || 'vintage',size:spec.page?.size || 'A4',orientation:spec.page?.orientation || 'portrait',scale:a.scale_denominator || 5000,lon:center?.[0] ?? null,lat:center?.[1] ?? null,station:first?.label || '',bearing:first?.bearing ?? null,photo:first?.reference_photo || null,photoName:first?.reference_photo?t('photo'):''});
  if(a.place)w.search=a.place;
  render();
}
function chooseWizardPreset(preset){const w=S.wizard;if(w.preset!==preset){w.importSpec=null;w.theme=S.config.presets.find(p=>p.id===preset)?.spec.style.theme || 'vintage';}w.preset=preset;if(['pocket','field-cards'].includes(preset)){w.size='A5';w.orientation='portrait';}wizardChanged();render();}
async function loadRegions(wizard) {
  S.regions=null;render();
  try {
    const result=await request('/api/regions');
    if(S.wizard===wizard && wizard.savedArea){S.regions=result.regions;render();}
  } catch(error) {
    if(S.wizard===wizard && wizard.savedArea){S.regions=[];showError(error);}
  }
}
function selectAreaSource(value) {
  const w=S.wizard;
  w.downloadFromRegion=!!w.datasetId && value==='online';
  w.savedArea=value==='saved';w.datasetId=null;w.candidate=null;S.error=null;
  wizardChanged();
  if(w.savedArea)loadRegions(w);else render();
}
function regionPicker(w) {
  if(!S.regions)return hint(t('regionLoading'));
  if(!S.regions.length)return hint(t('noRegions'));
  const selected=S.regions.find(region=>region.dataset_id===w.datasetId);
  const options=[['',t('chooseRegion')],...S.regions.map(region=>[region.dataset_id,
    [region.title,region.osm_timestamp || t('unknownDate'),region.dataset_id.slice(0,8)].join(' · ')])];
  const picker=selectInput(selected?.dataset_id || '',options,value=>{
    const region=S.regions.find(item=>item.dataset_id===value);
    w.datasetId=value;S.error=null;
    if(region){
      [w.lon,w.lat]=region.center;w.scale=region.scale_denominator;
      w.includeOcean=region.include_ocean;w.locationModified=true;
    }
    wizardChanged();render();
  },{'data-testid':'saved-region'});
  const bounds=selected?.bbox.map((n,i)=>t(['west','south','east','north'][i])+' '+n.toFixed(5)).join(' · ');
  return node('div',{class:'stack'},field(t('savedRegion'),picker),
    selected?node('div',{'data-testid':'region-details'},hint(bounds),
      hint(t('osmDate')+' · '+(selected.osm_timestamp || t('unknownDate'))),
      selected.include_ocean?hint(t('oceanRelease')+' · '+(selected.overture_release || t('unknownDate'))):null):null);
}
function wizard(){
  const w=S.wizard;
  const searchInput=textInput(w.search,value=>w.search=value,{type:'search',placeholder:t('searchPlaceholder'),'data-testid':'location-search',onkeydown:e=>{if(e.key==='Enter'){e.preventDefault();searchLocation();}}});
  const candidates=node('div',{class:'candidate-list'},w.candidates.map(c=>button(c.label,()=>{w.candidate=c;w.locationModified=true;w.lon=c.center[0];w.lat=c.center[1];if(!w.title)w.title=c.context?.name || c.label.split(',')[0];wizardChanged();render();},{class:`candidate ${w.candidate?.candidate_id===c.candidate_id?'selected':''}`,'data-testid':'location-candidate'})));
  const sourceMode=field(t('source'),selectInput(w.savedArea?'saved':'online',
    [['online',t('onlineArea')],['saved',t('savedRegion')]],selectAreaSource,{'data-testid':'area-source'}));
  const form=node('div',{class:'wizard-form'},node('h2',{},t('location')),sourceMode,
    w.savedArea?regionPicker(w):[hint(t('locationHint')),field(t('search'),node('div',{class:'row'},searchInput,button(w.searching?'…':t('searchButton'),searchLocation,{class:'btn btn-outline',disabled:w.searching,'data-testid':'location-search-button'}))),candidates],
    node('div',{class:'grid2'},field(t('latitude'),numberInput(w.lat,value=>{w.lat=value;w.candidate=null;w.locationModified=true;},{min:-80,max:84,'data-testid':'wizard-latitude'})),field(t('longitude'),numberInput(w.lon,value=>{w.lon=value;w.candidate=null;w.locationModified=true;},{min:-180,max:180,'data-testid':'wizard-longitude'}))),
    section(t('appearance'),node('div',{class:'stack'},field(t('title'),textInput(w.title,value=>w.title=value,{'data-testid':'wizard-title',maxLength:180})),field(t('subtitle'),textInput(w.subtitle,value=>w.subtitle=value,{maxLength:240})),node('div',{class:'grid2'},field(t('theme'),selectInput(w.theme,S.config.themes.map(theme=>[theme,t(theme)]),value=>w.theme=value)),field(t('scale'),numberInput(w.scale,value=>w.scale=value,{min:100,max:1000000}))),node('div',{class:'grid2'},field(t('pageSize'),selectInput(w.size,['A3','A4','A5'],value=>w.size=value,{disabled:['pocket','field-cards'].includes(w.preset)})),field(t('orientation'),selectInput(w.orientation,[['portrait',t('portrait')],['landscape',t('landscape')]],value=>w.orientation=value,{disabled:['pocket','field-cards'].includes(w.preset)}))))));
  if(w.preset==='field-cards'){
    const photoInput=node('input',{type:'file',accept:'image/jpeg,image/png',onchange:async e=>{if(e.target.files[0]){try{const result=await upload(e.target.files[0],'photo');w.photo=`asset:${result.asset_id}`;w.photoName=e.target.files[0].name;wizardChanged();render();}catch(error){showError(error);}}},'data-testid':'wizard-station-photo'});
    form.append(section(t('firstStation'),hint(t('firstStationHint')),node('div',{class:'stack'},field(t('stationName'),textInput(w.station,value=>w.station=value,{maxLength:180,'data-testid':'wizard-station-name'})),field(t('bearing'),numberInput(w.bearing,value=>w.bearing=value,{min:0,max:359.999,step:.1,'data-testid':'wizard-station-bearing'})),field(t('photo'),photoInput),w.photoName?node('span',{class:'help'},w.photoName):null)));
  }
  const regionReady=!w.savedArea || S.regions?.some(region=>region.dataset_id===w.datasetId);
  form.append(node('div',{class:'divider',style:'margin:22px 0 13px'}),hint(t(w.savedArea?'regionOffline':'sourceRequest')),node('div',{class:'row',style:'justify-content:flex-end;margin-top:18px'},button(t('create'),createOwn,{class:'btn btn-primary','data-testid':'create-project',disabled:!regionReady || S.busy})));
  return node('main',{class:'wizard'},button(`← ${t('back')}`,goHome,{class:'btn btn-quiet'}),node('h1',{},t('chooseFormat')),node('div',{class:'wizard-layout'},node('nav',{class:'wizard-presets'},S.config.presets.map(p=>button(t(p.id),()=>chooseWizardPreset(p.id),{class:`wizard-preset ${w.preset===p.id?'active':''}`,'data-testid':`preset-${p.id}`}))),form));
}
async function searchLocation(){
  const w=S.wizard;if(!w.search.trim())return;w.searching=true;S.error=null;render();
  try{const result=await request(`/api/locations?q=${encodeURIComponent(w.search.trim())}`);w.candidates=result.candidates || [];if(!w.candidates.length)toast(t('noCandidates'));}catch(error){S.error=error;}
  w.searching=false;render();
}
async function createDemo(preset){
  S.busy=true;S.error=null;render();
  try{const result=await mutate('/api/maps',{demo:preset,request_id:requestId()});await openMap(result.map_id,null,false);watchJob(result.job_id,{mapId:result.map_id,kind:'create'});}catch(error){showError(error);}finally{S.busy=false;render();}
}
async function createOwn(){
  const w=S.wizard;
  if(S.busy || (w.savedArea && !w.datasetId))return;
  if(!Number.isFinite(w.lat)||!Number.isFinite(w.lon)||w.lat<-80||w.lat>84||Math.abs(w.lon)>180){showError(new Error(t('noLocation')));return;}
  if(w.preset==='field-cards'&&(!w.station.trim()||!Number.isFinite(w.bearing)||w.bearing<0||w.bearing>=360||!w.photo)){showError(new Error(t('stationRequired')));return;}
  const spec=wizardSpec();
  const keepWizard=w.savedArea || w.downloadFromRegion;
  S.busy=true;render();clearTimeout(wizardSaveTimer);
  try{
    const body={spec,request_id:requestId()};
    if(w.savedArea)body.dataset_id=w.datasetId;
    if(keepWizard){
      const signature=JSON.stringify([body.dataset_id,spec]);
      if(w.submission?.signature===signature)body.request_id=w.submission.id;
      w.submission={id:body.request_id,signature};
    }
    await saveWizardDraft();const initialDraft=S.wizardDraft;
    const result=await mutate('/api/maps',body);
    if(keepWizard){
      S.wizardJob=result.job_id;render();
      let job=await request('/api/jobs/'+id(result.job_id));
      while(['queued','running','cancelling'].includes(job.state)){
        await new Promise(resolve=>setTimeout(resolve,400));
        job=await request('/api/jobs/'+id(result.job_id));
      }
      if(job.state!=='succeeded'){delete w.submission;await saveWizardDraft();showError(job.error || new Error(t('failed')));return;}
    }
    if(initialDraft){await mutate('/api/drafts/'+id(initialDraft.draft_id),undefined,'DELETE');S.wizardDraft=null;}
    await openMap(result.map_id,null,false);
    if(!keepWizard)watchJob(result.job_id,{mapId:result.map_id,kind:'create'});
  }catch(error){showError(error);}finally{S.busy=false;S.wizardJob=null;render();}
}
async function recoverDraft(draftId){try{const draft=await request(`/api/drafts/${id(draftId)}`);if(draft.map_id)await openMap(draft.map_id,draft);else{if(draft.ui?.wizard){S.wizard=clone(draft.ui.wizard);S.screen='wizard';}else openImportedWizard(draft.spec);S.wizardDraft=draft;S.error=null;if(S.wizard.savedArea)await loadRegions(S.wizard);else render();toast(t('draftRecovered'));}}catch(error){showError(error);}}
async function openMap(mapId,recovered=null,lookupDraft=true){
  clearTimeout(saveTimer);clearTimeout(validationTimer);S.error=null;S.modal=null;
  try{
    const data=await request(`/api/maps/${id(mapId)}`);S.map=data;S.spec=clone(data.spec);S.draft=null;S.draftBaseRevision=data.revision;S.draftStatus='';S.screen='editor';S.issues=[];S.needsData=!data.dataset_id;S.error=data.last_error || null;S.selected=null;S.mode='select';S.pageId=null;S.zoom=1;S.overlayAnchors={};S.lastPreview=data.last_preview || null;
    if(!recovered && lookupDraft){const savedDraft=sessionStorage.getItem(`umap-draft-${mapId}`);if(savedDraft){try{recovered=await request(`/api/drafts/${id(savedDraft)}`);}catch{/* The user may have removed a draft elsewhere. */}}}
    if(recovered){S.draft=recovered;S.draftBaseRevision=recovered.base_revision;S.spec=clone(recovered.spec);S.selected=recovered.ui?.selected || null;S.pageId=recovered.ui?.page_id || null;S.draftStatus='draftSaved';sessionStorage.setItem(`umap-draft-${mapId}`,recovered.draft_id);toast(t('draftRecovered'));if(recovered.base_revision!==data.revision)S.error={code:'REVISION_CONFLICT',message:t('conflict')};}
    S.pageId=pages()[0]?.page_id && (pages().some(p=>p.page_id===S.pageId)?S.pageId:pages()[0].page_id);
    S.selected=S.spec.places?.some(p=>p.id===S.selected)?S.selected:S.spec.places?.[0]?.id || null;
    choosePreview(data);render();
    for(const job of data.jobs || [])if(['queued','running','cancelling'].includes(job.state))watchJob(job.id || job.job_id,{mapId,kind:'preview'});
    if(!S.preview && data.dataset_id && !(data.jobs||[]).some(j=>['queued','running','cancelling'].includes(j.state)))requestPreview();
  }catch(error){showError(error);}
}
function normalizePreview(preview){
  if(!preview)return null;
  return preview.page ? preview : preview.preview?.page?preview.preview:null;
}
function choosePreview(map){
  const matches=(map.previews || []).map(normalizePreview).filter(Boolean);
  const match=matches.find(p=>p.page.page_id===S.pageId && Number(p.revision ?? p.page.revision)===map.revision);
  const previous=normalizePreview(map.last_preview) || S.lastPreview;
  if(match){S.preview=match;S.lastPreview=match;}
  else{S.preview=previous || null;if(previous)S.lastPreview=previous;}
}
function pages(spec=S.spec || S.map?.spec){
  if(!spec)return [];
  if(spec.page.layout==='pocket')return [{page_id:'pocket-front',label:t('front')},{page_id:'pocket-back',label:t('reverse')}];
  if(spec.page.layout==='field_cards')return (spec.places||[]).map((place,index)=>({page_id:`field-card:${place.id}`,place_id:place.id,label:`${String(index+1).padStart(2,'0')} · ${place.label || t('newPlace')}`}));
  return (spec.views || ['general']).map(view=>({page_id:view,label:t(view)}));
}
function previewRevision(){return Number(S.preview?.revision ?? S.preview?.page?.revision ?? -1);}
function previewPage(){return S.preview?.page;}
function currentPreview(){return previewRevision()===S.map?.revision && previewPage()?.page_id===S.pageId;}
function sameFrame(){return same(S.spec?.area,S.map?.spec?.area)&&same(S.spec?.page,S.map?.spec?.page);}
function canInteract(){return !!(currentPreview() && sameFrame() && previewPage()?.map_frame_pt && !S.busy);}
async function requestPreview(){
  if(!S.map?.dataset_id || !S.pageId || !pages(S.map.spec).some(p=>p.page_id===S.pageId))return;
  const mapId=S.map.map_id,pageId=S.pageId;
  try{const result=await mutate(`/api/maps/${id(mapId)}/preview`,{revision:S.map.revision,page_id:pageId,request_id:requestId()});watchJob(result.job_id,{mapId,pageId,kind:'preview'});render();}catch(error){showError(error);}
}
async function selectPage(pageId){
  if(S.pageId===pageId)return;S.pageId=pageId;const page=pages().find(p=>p.page_id===pageId);if(page?.place_id)S.selected=page.place_id;S.zoom=1;
  const match=(S.map.previews || []).map(normalizePreview).find(p=>p?.page?.page_id===pageId && Number(p.revision ?? p.page.revision)===S.map.revision);
  if(match){S.preview=match;S.lastPreview=match;render();}
  else{render();await requestPreview();}
  if(S.draft){clearTimeout(saveTimer);saveTimer=setTimeout(saveDraft,500);}
}
function editableChanges(){
  const allowed=['area','title','subtitle','language','page','style','views','places'];const result={};
  for(const key of allowed)if(!same(S.spec[key],S.map.spec[key]))result[key]=clone(S.spec[key]);
  if(result.area)result.area={center:null,place:null,bbox:null,scale_denominator:5000,...result.area};
  return result;
}
async function applyDraft(refresh=false){
  if(S.busy||!S.map)return;
  if(S.draftBaseRevision!==S.map.revision){S.error={code:'REVISION_CONFLICT',message:t('conflict')};render();return;}
  clearTimeout(saveTimer);await saveDraft();S.error=null;
  try{
    const report=await mutate(`/api/maps/${id(S.map.map_id)}/validate`,{spec:S.spec});S.issues=report.issues || [];S.needsData=!!report.needs_data;
    if(!report.valid && S.issues.some(issue=>issue.severity==='error' && !['SNAPSHOT_EXTENT','SNAPSHOT_COVERAGE','OFFLINE_DATA_MISSING'].includes(issue.code))){render();const first=S.issues.find(issue=>issue.severity==='error');focusField(first.field_path || '',first.place_id);return;}
    if(S.needsData&&!refresh){render();return;}
    const changes=editableChanges();S.busy=true;render();
    const submittedSpec=clone(S.spec),submittedEpoch=S.draftEpoch,submittedBaseRevision=S.map.revision;
    const body={base_revision:submittedBaseRevision,request_id:requestId(),page_id:S.pageId};if(Object.keys(changes).length)body.changes=changes;
    let result;
    if(refresh)result=await mutate(`/api/maps/${id(S.map.map_id)}/refresh`,body);
    else if(Object.keys(changes).length)result=await mutate(`/api/maps/${id(S.map.map_id)}`,body,'PATCH');
    else{S.busy=false;await requestPreview();return;}
    const mapId=S.map.map_id;
    if(!refresh){const data=await request(`/api/maps/${id(mapId)}`);S.map=data;S.spec=clone(data.spec);S.overlayAnchors={};S.draftBaseRevision=data.revision;S.draftStatus='draftSaved';if(S.draft){S.draft.base_revision=data.revision;await saveDraft();}S.needsData=false;S.issues=[];}
    watchJob(result.job_id,{mapId,kind:refresh?'refresh':'preview',pageId:S.pageId,...(refresh?{submittedSpec,submittedEpoch,submittedBaseRevision}: {})});
  }catch(error){S.error=error;if(['SNAPSHOT_COVERAGE','SNAPSHOT_EXTENT'].includes(error.code))S.needsData=true;}
  finally{S.busy=false;render();}
}
async function watchJob(jobId,context={}){
  if(!jobId || S.jobs.has(jobId))return;
  S.jobs.set(jobId,{id:jobId,state:'queued',...context});renderJobBar();
  const poll=async()=>{
    if(!S.jobs.has(jobId))return;
    try{
      const job=await request(`/api/jobs/${id(jobId)}`);S.jobs.set(jobId,{...S.jobs.get(jobId),...job});
      if(['queued','running','cancelling'].includes(job.state)){renderJobBar();setTimeout(poll,900);return;}
      S.jobs.delete(jobId);
      if(context.kind==='export'){
        S.exportBusy=false;
        if(job.state==='succeeded'){const data=await request(`/api/maps/${id(context.mapId)}`);const artifacts=job.artifacts?.length?job.artifacts:data.artifacts || [];S.exportArtifacts=artifacts;}
        else if(job.state!=='cancelled')S.error=job.error || {code:job.state,message:t('failed')};
      }else if(context.mapId===S.map?.map_id){
        if(job.state==='succeeded'){
          const canonical=await request(`/api/maps/${id(context.mapId)}`);
          const hadDirty=dirty(),previousRevision=S.map.revision;
          S.map=canonical;
          if(context.kind==='refresh'){
            const reconciled=reconcileRefreshDraft(context.submittedSpec,S.spec,canonical,job.revision);
            if(reconciled.conflict){
              // Keep both the user's raw recipe and its original base. A later
              // explicit reload/rebase is required; no canonical auto-save.
              S.error={code:'REVISION_CONFLICT',message:t('conflict')};
            }else{
              S.spec=reconciled.spec;S.overlayAnchors={};S.draftBaseRevision=canonical.revision;S.draftEpoch++;
              S.needsData=false;S.issues=[];
              if(S.draft){S.draft.base_revision=canonical.revision;await saveDraft();}
              if(reconciled.hasLaterEdits){toast(t('refreshEditsPreserved'));validateDraft();}
            }
          }else if(!hadDirty){
            S.spec=clone(canonical.spec);S.draftBaseRevision=canonical.revision;S.needsData=false;S.issues=[];
            if(S.draft){S.draft.base_revision=canonical.revision;await saveDraft();}
          }else if(previousRevision!==canonical.revision){
            S.error={code:'REVISION_CONFLICT',message:t('conflict')};
          }
          const newPreview=normalizePreview(job.preview || job.result?.preview || job.results?.preview);
          if(newPreview&&newPreview.page.page_id===S.pageId&&Number(newPreview.revision ?? newPreview.page.revision)===canonical.revision){S.preview=newPreview;S.lastPreview=newPreview;}
          else choosePreview(canonical);
          if(!currentPreview()&&canonical.dataset_id&&context.kind==='refresh')await requestPreview();
        }else if(job.state!=='cancelled'){
          S.error=job.error || {code:job.state,message:t('failed')};
          S.map.last_error=S.error;S.needsData=!S.map.dataset_id;
        }
      }
      render();
    }catch(error){S.jobs.delete(jobId);showError(error);}
  };poll();
}
function relevantJobs(){return [...S.jobs.values()].filter(j=>j.mapId===S.map?.map_id);}
function jobBar(){
  const jobs=relevantJobs();const job=jobs.at(-1);
  if(!job)return node('div',{'data-testid':'job-status',hidden:true});
  const progress=job.progress || {};const label=t(progress.stage) || (job.kind==='create'?t('preparing'):t('rendering'));
  const pct=progress.total?Math.max(.03,Math.min(1,(progress.current||0)/progress.total)):.15;
  return node('div',{class:'job-bar','data-testid':'job-status',style:`position:relative;--progress:${pct}`},node('span',{class:'status-dot busy'}),node('span',{class:'job-message'},`${t(job.state)} · ${label}${progress.total?` ${progress.current||0}/${progress.total}`:''}`),button('×',async()=>{try{await mutate(`/api/jobs/${id(job.id)}/cancel`,{});toast(t('cancelled'));}catch(error){showError(error);}},{class:'icon-button','aria-label':t('cancelJob')}),node('div',{class:'job-progress'}));
}
function renderJobBar(){const target=document.querySelector('[data-testid="job-status"]');if(target)target.replaceWith(jobBar());}

function editor(){
  const mobile=node('nav',{class:'mobile-tabs'},['places','preview','settings'].map(tab=>button(t(tab),()=>{S.mobileTab=tab;render();},{class:S.mobileTab===tab?'active':'','data-testid':`mobile-tab-${tab}`})));
  return node('div',{},mobile,node('main',{class:'editor-layout'},placesPanel(),previewPanel(),settingsPanel()));
}
function placesPanel(){
  const places=S.spec.places || [];const canPlace=S.spec.page.layout!=='classic';
  const panel=node('aside',{class:`panel places-panel ${S.mobileTab==='places'?'mobile-active':''}`,'aria-label':t('places')},node('div',{class:'panel-heading'},node('h2',{},t('places')),node('span',{class:'counter'},`${places.length} / 12`)));
  if(!canPlace){panel.append(hint(t('noPlacesAtlas')));return panel;}
  panel.append(node('div',{class:'row'},button(`＋ ${t('addPlace')}`,()=>{S.mode=S.mode==='add'?'select':'add';S.mobileTab='preview';render();},{class:`btn btn-sm ${S.mode==='add'?'btn-primary':'btn-outline'}`,'data-testid':'place-add',disabled:places.length>=12 || !canInteract()}),button('↥ CSV',()=>{S.csvFile=null;S.csvPhotos=[];S.csvPhotoPaths={};openModal('csv');},{class:'btn btn-sm btn-quiet','aria-label':t('csv'),'data-testid':'csv-import'})));
  if(S.mode==='add')panel.append(hint(t('addPlaceHint')));
  const list=node('div',{class:'place-list','data-testid':'place-list'});
  for(const [index,place] of places.entries()){
    const row=node('div',{class:`place-row ${S.selected===place.id?'active':''}`,role:'button',tabindex:0,draggable:true,'data-testid':`place-row-${place.id}`,onclick:()=>selectPlace(place.id),onkeydown:e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();selectPlace(place.id);}},ondragstart:e=>{e.dataTransfer.setData('text/plain',place.id);},ondragover:e=>e.preventDefault(),ondrop:e=>{e.preventDefault();const source=places.findIndex(p=>p.id===e.dataTransfer.getData('text/plain'));if(source>=0)reorderPlace(source,index);}},
      node('span',{class:'place-number'},String(index+1).padStart(2,'0')),node('span',{class:'place-label'},place.label || t('newPlace')),
      node('div',{class:'row'},button('↑',e=>{e.stopPropagation();reorderPlace(index,index-1);},{class:'icon-button','aria-label':t('moveUp'),disabled:index===0,'data-testid':'place-move-up'}),button('↓',e=>{e.stopPropagation();reorderPlace(index,index+1);},{class:'icon-button','aria-label':t('moveDown'),disabled:index===places.length-1,'data-testid':'place-move-down'})));
    list.append(row);
  }
  panel.append(list);
  if(!places.length)panel.append(node('div',{class:'photo-empty'},t('emptyPlaces')));
  if(places.length>=12)panel.append(hint(t('maxPlaces')));
  const p=selectedPlace();
  if(p){
    const detail=node('div',{class:'place-detail stack'},node('h3',{},S.spec.page.layout==='field_cards'?t('stationName'):t('placeName')),
      field(t('placeName'),textInput(p.label,v=>updatePlace('label',v),{maxLength:180,'data-field':'label','data-testid':'place-name'})),
      node('div',{class:'grid2'},field(t('latitude'),numberInput(p.coordinates?.[1],v=>updatePlace('coordinates',[p.coordinates?.[0],v]),{min:-80,max:84,'data-field':'latitude','data-testid':'place-latitude'})),field(t('longitude'),numberInput(p.coordinates?.[0],v=>updatePlace('coordinates',[v,p.coordinates?.[1]]),{min:-180,max:180,'data-field':'longitude','data-testid':'place-longitude'}))),
      field(t('note'),node('textarea',{maxLength:240,'data-field':'note','data-testid':'station-note',oninput:e=>updatePlace('note',e.target.value)},p.note || '')));
    if(S.spec.page.layout==='field_cards'){
      detail.append(field(t('bearing'),numberInput(p.bearing,v=>updatePlace('bearing',v),{min:0,max:359.999,'data-field':'bearing','data-testid':'station-bearing'})),hint(t('trueNorth')));
      const photoInput=node('input',{type:'file',accept:'image/jpeg,image/png',hidden:true,'data-testid':'station-photo',onchange:e=>setStationPhoto(e.target.files[0])});
      detail.append(section(t('photo'),p.reference_photo?.startsWith('asset:')?node('img',{class:'photo-preview',src:`/api/uploads/${id(p.reference_photo.slice(6))}/content`,alt:t('photo')}):node('div',{class:'photo-empty'},t('noPhoto')),photoInput,button(p.reference_photo?t('replacePhoto'):t('choosePhoto'),()=>photoInput.click(),{class:'btn btn-outline btn-sm',style:'width:100%'}),hint(t('photoHint'))));
    }
    detail.append(button(t('remove'),()=>{const at=places.findIndex(place=>place.id===p.id);places.splice(at,1);S.selected=places[Math.max(0,at-1)]?.id || null;S.pageId=pages()[0]?.page_id || null;draftChanged();render();},{class:'btn btn-danger btn-sm','data-testid':'place-remove'}));panel.append(detail);
  }else if(places.length)panel.append(hint(t('selectPlace')));
  return panel;
}
function selectPlace(placeId){S.selected=placeId;if(S.spec.page.layout==='field_cards'){selectPage(`field-card:${placeId}`);return;}render();}
function reorderPlace(from,to){const list=S.spec.places;if(to<0||to>=list.length||from===to)return;const [place]=list.splice(from,1);list.splice(to,0,place);draftChanged();render();}
async function setStationPhoto(file){if(!file)return;try{toast(t('fileUploading'));const result=await upload(file,'photo');updatePlace('reference_photo',`asset:${result.asset_id}`,true);}catch(error){showError(error);}}
function settingsPanel(){
  const spec=S.spec,page=spec.page,style=spec.style;
  const panel=node('aside',{class:`panel settings-panel ${S.mobileTab==='settings'?'mobile-active':''}`,'aria-label':t('settings')},node('div',{class:'panel-heading'},node('h2',{},t('settings')),node('span',{class:'tag'},page.size)),
    section(t('textStyle'),node('div',{class:'stack'},field(t('title'),textInput(spec.title,v=>update('title',v),{maxLength:180,'data-testid':'project-title','data-field':'title'})),field(t('subtitle'),textInput(spec.subtitle,v=>update('subtitle',v),{maxLength:240,'data-field':'subtitle'})),node('div',{class:'grid2'},field(t('titleSize'),numberInput(page.title_size_pt,v=>update('page.title_size_pt',v),{min:8,max:48,'data-field':'title_size_pt'})),field(t('subtitleSize'),numberInput(page.subtitle_size_pt,v=>update('page.subtitle_size_pt',v),{min:7,max:24,'data-field':'subtitle_size_pt'}))),field(t('textMode'),selectInput(page.text_mode || 'editable',[['editable',t('editable')],['outline',t('outline')]],v=>update('page.text_mode',v))))),
    section(t('appearance'),node('div',{class:'stack'},field(t('theme'),selectInput(style.theme,S.config.themes.map(theme=>[theme,t(theme)]),v=>update('style.theme',v),{'data-testid':'theme-select'})),node('div',{class:'color-grid'},[['ink',t('ink'),'#243632'],['accent',t('accent'),'#12685e'],['background',t('background'),'#ffffff']].map(([key,label,fallback])=>field(label,node('input',{type:'color',value:style[key] || fallback,oninput:e=>update(`style.${key}`,e.target.value),'data-testid':`color-${key}`})))),
      node('div',{class:'grid2'},field(t('pageSize'),selectInput(page.size,['A3','A4','A5'],v=>update('page.size',v),{disabled:['pocket','field_cards'].includes(page.layout),'data-testid':'page-size'})),field(t('orientation'),selectInput(page.orientation,[['portrait',t('portrait')],['landscape',t('landscape')]],v=>update('page.orientation',v),{disabled:['pocket','field_cards'].includes(page.layout)}))),field(t('mapLanguage'),selectInput(spec.language,[['tr','Türkçe'],['en','English']],v=>update('language',v)))))
  );
  const area=spec.area,isBbox=!!area.bbox;
  const frame=node('div',{class:'stack'},hint(t('frameHint')),node('div',{class:'map-mode-toggle'},button(t('center'),()=>switchAreaMode(false),{class:!isBbox?'active':''}),button(t('bbox'),()=>switchAreaMode(true),{class:isBbox?'active':''})));
  if(isBbox){for(const [a,b] of [[0,1],[2,3]])frame.append(node('div',{class:'grid2'},...[a,b].map(index=>field(t(['west','south','east','north'][index]),numberInput(area.bbox[index],v=>{area.bbox[index]=v;draftChanged();},{'data-field':`area.bbox.${index}`})))));}
  else{
    const center=area.center || [0,0];frame.append(node('div',{class:'grid2'},field(t('latitude'),numberInput(center[1],v=>{area.center=[center[0],v];draftChanged();},{min:-80,max:84,'data-field':'area.latitude'})),field(t('longitude'),numberInput(center[0],v=>{area.center=[v,center[1]];draftChanged();},{min:-180,max:180,'data-field':'area.longitude'}))),field(t('scale'),numberInput(area.scale_denominator,v=>update('area.scale_denominator',v),{min:100,max:1000000,'data-testid':'map-scale','data-field':'scale_denominator'})));
  }
  panel.append(section(t('mapFrame'),frame),validationBox(),section(t('source'),node('div',{class:'stack'},node('span',{class:'tag','data-testid':'source-status','data-state':S.map.dataset_id?'pinned':'missing'},node('span',{class:'status-dot'}),t(S.map.dataset_id?'pinned':'sourceMissing')),hint(t('sourcesHint')),button(t(S.map.dataset_id?'refreshCurrent':'sourceRetry'),()=>applyDraft(true),{class:'btn btn-outline btn-sm','data-testid':'source-refresh-current',disabled:S.busy||relevantJobs().some(j=>['queued','running','cancelling'].includes(j.state))}),hint(t('refreshHint')))));
  return panel;
}
function switchAreaMode(bbox){const area=S.spec.area;if(bbox&&!area.bbox){const c=area.center || [0,0];area.bbox=[c[0]-.005,c[1]-.005,c[0]+.005,c[1]+.005];area.center=null;area.place=null;}else if(!bbox&&area.bbox){const [w,s,e,n]=area.bbox;area.center=[(w+e)/2,(s+n)/2];area.bbox=null;area.place=null;}draftChanged();render();}
function previewPanel(){
  const page=previewPage(),current=currentPreview(),logicalPages=pages(),pageIndex=logicalPages.findIndex(p=>p.page_id===S.pageId);
  const panel=node('section',{class:`preview-panel ${S.mobileTab==='preview'?'mobile-active':''}`,'aria-label':t('preview')});
  panel.append(node('div',{class:'preview-toolbar'},node('div',{class:'row'},node('span',{class:'tag'},t('preview')),node('span',{class:'revision-text','data-testid':'revision-label'},page?`${current?t('currentPreview'):t('stale')} · r${previewRevision()}${!current?` / ${S.map.revision}`:''}`:`${t('revision')} ${S.map.revision}`)),
    node('div',{class:'row'},button('−',()=>setZoom(S.zoom/1.2),{class:'icon-button','aria-label':`${t('zoom')} −`}),button(t('fit'),()=>setZoom(1),{class:'btn btn-quiet btn-sm'}),button('+',()=>setZoom(S.zoom*1.2),{class:'icon-button','aria-label':`${t('zoom')} +`}))));
  panel.append(jobBar());
  if(S.mode==='add')panel.append(node('div',{class:'job-bar'},t('addPlaceHint'),button(t('cancel'),()=>{S.mode='select';render();},{class:'btn btn-quiet btn-sm'})));
  if(page&&!sameFrame())panel.append(node('div',{class:'job-bar'},t('mapDisabled')));
  const viewport=node('div',{class:'preview-viewport','data-testid':'preview-viewport'});
  const imageId=page?.image_artifact_id || S.preview?.image_artifact_id;
  if(page&&imageId){
    const wrap=node('div',{class:`page-wrap ${current?'':'stale'}`,'data-testid':'preview-page',style:`width:${page.page_width_pt*S.zoom}px;max-width:${S.zoom>1?'none':'100%'};`});
    const image=node('img',{src:artifactUrl(imageId),alt:`${t('preview')} · ${logicalPages.find(p=>p.page_id===page.page_id)?.label || page.page_id}`,'data-testid':'preview-image',draggable:false});wrap.append(image);
    if(canInteract() && S.spec.page.layout!=='classic')wrap.append(mapOverlay(page));
    viewport.append(wrap);
  }else{
    const downloading=relevantJobs().some(j=>['queued','running','cancelling'].includes(j.state));
    const failed=!S.map.dataset_id&&!downloading&&!!(S.error||S.map.last_error);
    viewport.append(node('div',{class:'preview-empty'},node('div',{class:'empty-icon'},'⌘'),
      node('h3',{},t(failed?'sourceFailedTitle':!S.map.dataset_id?'sourceDownloading':'noPreview')),
      node('p',{},t(failed?'sourceFailedHint':!S.map.dataset_id?'sourcePendingHint':'noPreviewHint')),
      !S.map.dataset_id&&!downloading?button(t('sourceRetry'),()=>applyDraft(true),{class:'btn btn-primary','data-testid':'source-retry',disabled:S.busy}):null));
  }
  panel.append(viewport);
  panel.append(node('div',{class:'preview-footer'},node('div',{class:'page-tabs'},logicalPages.map((p,index)=>button(p.label,()=>selectPage(p.page_id),{class:`page-tab ${p.page_id===S.pageId?'active':''}`,'data-testid':`preview-page-${p.page_id}`,'aria-current':p.page_id===S.pageId?'page':null}))),
    node('div',{class:'row'},node('span',{class:'preview-info'},`${S.spec.page.size} · ${page?.scale_denominator?`1 : ${Math.round(page.scale_denominator).toLocaleString(language)}`:''}`),button('→',()=>{if(pageIndex<logicalPages.length-1)selectPage(logicalPages[pageIndex+1].page_id);},{class:'icon-button',disabled:pageIndex>=logicalPages.length-1,'aria-label':t('next'),'data-testid':'preview-page-next'}))));
  if(S.spec.page.layout==='pocket')panel.append(node('div',{class:'preview-info',style:'padding:7px 15px;background:#f5f7f0;border-top:1px solid #e3e8de'},t('pocketTip')));
  return panel;
}
function setZoom(value){S.zoom=Math.max(.5,Math.min(3,value));fitPreview();}
function fitPreview(){
  const wrap=document.querySelector('[data-testid="preview-page"]'),viewport=document.querySelector('[data-testid="preview-viewport"]'),page=previewPage();
  if(!wrap||!viewport||!page)return;
  const css=getComputedStyle(viewport),availableWidth=viewport.clientWidth-parseFloat(css.paddingLeft)-parseFloat(css.paddingRight),availableHeight=viewport.clientHeight-parseFloat(css.paddingTop)-parseFloat(css.paddingBottom);
  const width=Math.max(100,Math.min(availableWidth,availableHeight*page.page_width_pt/page.page_height_pt));
  wrap.style.width=`${width*S.zoom}px`;wrap.style.maxWidth=S.zoom>1?'none':'100%';
}
function mapOverlay(page){
  const width=page.page_width_pt,height=page.page_height_pt,[x,y,w,h]=page.map_frame_pt;
  const svg=svgNode('svg',{viewBox:`0 0 ${width} ${height}`,role:'group','aria-label':t('mapClick'),'data-testid':'map-overlay'});
  const surface=svgNode('rect',{x,y:height-y-h,width:w,height:h,class:'map-click-surface',onclick:async e=>{if(S.mode==='add')await addPlaceAt(e,svg,page);}});svg.append(surface);
  const anchors=(page.anchors || []).map(anchor=>({...anchor}));
  for(const place of S.spec.places){
    const pending=S.overlayAnchors[place.id];if(!pending)continue;
    let anchor=anchors.find(a=>a.place_id===place.id);
    if(anchor){const [oldX,oldY]=anchor.anchor_pt;svg.append(svgNode('line',{x1:oldX,y1:height-oldY,x2:pending[0],y2:height-pending[1],class:'bearing-line'}));anchor.anchor_pt=pending;}
    else anchors.push({place_id:place.id,anchor_pt:pending,marker_pt:pending});
  }
  for(const anchor of anchors){
    const place=S.spec.places.find(p=>p.id===anchor.place_id);if(!place)continue;
    const [ax,ay]=anchor.anchor_pt,[mx,my]=anchor.marker_pt || anchor.anchor_pt;
    svg.append(svgNode('circle',{cx:mx,cy:height-my,r:9,class:'marker-selector',tabindex:0,role:'button','aria-label':place.label,onclick:e=>{e.stopPropagation();selectPlace(place.id);},onkeydown:e=>{if(e.key==='Enter')selectPlace(place.id);}}));
    if(S.overlayAnchors[place.id]&&!page.anchors?.some(a=>a.place_id===place.id))svg.append(svgNode('circle',{cx:ax,cy:height-ay,r:9,fill:'#12685e',stroke:'#fff','stroke-width':1.5}),svgNode('text',{x:ax,y:height-ay+2.5,class:'anchor-label',fill:'#fff',style:'fill:#fff'},S.spec.places.indexOf(place)+1));
    if(S.selected===place.id){
      svg.append(svgNode('circle',{cx:ax,cy:height-ay,r:5,class:'anchor-halo'}));
      const handle=svgNode('circle',{cx:ax,cy:height-ay,r:4,class:'anchor-ring','data-testid':`place-anchor-${place.id}`,tabindex:0,role:'button','aria-label':`${t('coordinates')}: ${place.label}`,onpointerdown:e=>startDrag(e,svg,page,place,'position')});svg.append(handle);
      if(S.spec.page.layout==='field_cards'){
        const savedPlace=S.map.spec.places.find(p=>p.id===place.id),north=anchor.north_vector_pt;
        const validNorth=Array.isArray(north)&&north.length===2&&north.every(Number.isFinite)&&Math.hypot(...north)>0;
        // Only the server knows true north in this projected frame. A moved or
        // newly added point must first be applied to get its own local vector.
        if(validNorth&&savedPlace&&same(place.coordinates,savedPlace.coordinates)&&Number.isFinite(place.bearing)&&place.bearing>=0&&place.bearing<360){
          const rad=place.bearing*Math.PI/180,norm=Math.hypot(...north),nx=north[0]/norm,ny=north[1]/norm;
          const dx=(nx*Math.cos(rad)+ny*Math.sin(rad))*28,dy=-(-nx*Math.sin(rad)+ny*Math.cos(rad))*28;
          svg.append(svgNode('line',{x1:ax,y1:height-ay,x2:ax+dx,y2:height-ay+dy,class:'bearing-line'}),svgNode('circle',{cx:ax+dx,cy:height-ay+dy,r:5,class:'bearing-handle','data-testid':'bearing-handle','aria-label':t('bearing'),onpointerdown:e=>startDrag(e,svg,page,place,'bearing')}));
        }
      }
    }
  }
  return svg;
}
function svgPoint(event,svg){const pt=new DOMPoint(event.clientX,event.clientY);const point=pt.matrixTransform(svg.getScreenCTM().inverse());return {x:point.x,y:point.y};}
async function coordinatesAt(point,page,origin){
  const jobId=S.preview.job_id || page.job_id;
  return mutate(`/api/maps/${id(S.map.map_id)}/coordinates`,{job_id:jobId,page_id:page.page_id,u:point.x/page.page_width_pt,v:point.y/page.page_height_pt,...(origin?{origin}: {})});
}
async function addPlaceAt(event,svg,page){
  if(S.spec.places.length>=12)return;
  try{const point=svgPoint(event,svg);const result=await coordinatesAt(point,page);const place={id:crypto.randomUUID(),label:t('newPlace',S.spec.language),coordinates:result.coordinates};S.spec.places.push(place);S.overlayAnchors[place.id]=[point.x,page.page_height_pt-point.y];S.selected=place.id;S.mode='select';draftChanged();S.mobileTab='places';if(S.spec.page.layout==='field_cards')S.pageId=`field-card:${place.id}`;render();}catch(error){showError(error);}
}
function startDrag(event,svg,page,place,kind){
  if(!canInteract()||event.button!==0)return;event.preventDefault();event.stopPropagation();const target=event.currentTarget;target.setPointerCapture(event.pointerId);
  const anchor=(page.anchors||[]).find(a=>a.place_id===place.id);const start=kind==='position'?(S.overlayAnchors[place.id] || anchor?.anchor_pt):null;
  selectedDrag={placeId:place.id,kind};
  const move=e=>{const point=svgPoint(e,svg);target.setAttribute('cx',point.x);target.setAttribute('cy',point.y);if(kind==='bearing'){const line=target.previousElementSibling;if(line?.tagName==='line'){line.setAttribute('x2',point.x);line.setAttribute('y2',point.y);}}};
  const finish=async e=>{
    target.removeEventListener('pointermove',move);target.removeEventListener('pointerup',finish);target.removeEventListener('pointercancel',cancel);selectedDrag=null;
    try{const point=svgPoint(e,svg);const result=await coordinatesAt(point,page,kind==='bearing'?place.coordinates:undefined);if(kind==='bearing')place.bearing=result.bearing;else{place.coordinates=result.coordinates;S.overlayAnchors[place.id]=[point.x,page.page_height_pt-point.y];}draftChanged();render();}catch(error){if(start){target.setAttribute('cx',start[0]);target.setAttribute('cy',page.page_height_pt-start[1]);}showError(error);}
  };
  const cancel=()=>{selectedDrag=null;target.removeEventListener('pointermove',move);target.removeEventListener('pointerup',finish);render();};
  target.addEventListener('pointermove',move);target.addEventListener('pointerup',finish);target.addEventListener('pointercancel',cancel);
}

function errorBanner(){
  if(!S.error)return null;
  let message=S.error.code==='REVISION_CONFLICT'?t('conflict'):S.error.message || t('error');
  if(S.error.code==='source_unavailable')message=t('sourceUnavailable')+(S.error.details?.status?` (HTTP ${S.error.details.status})`:'');
  if(S.error.code==='source_timeout')message=t('sourceTimeout');
  if(S.screen==='wizard' && S.wizard.savedArea){
    if(S.error.code==='SNAPSHOT_EXTENT')message=t('regionExtent');
    if(['SNAPSHOT_SOURCES','PROVIDER_NOT_ALLOWED'].includes(S.error.code))message=t('regionSources');
    if(['REGION_NOT_FOUND','SNAPSHOT_INTEGRITY','SNAPSHOT_INVALID','SNAPSHOT_VERSION'].includes(S.error.code))message=t('regionMissing');
  }
  const banner=node('div',{class:'error-banner',role:'alert','data-testid':'error-banner'},node('strong',{},message),S.error.code?node('div',{class:'error-code'},S.error.code):null);
  if(S.error.details?.reason)banner.append(node('div',{},S.error.details.reason));
  banner.append(node('div',{class:'row'},S.error.code==='REVISION_CONFLICT'&&S.map?button(t('reload'),async()=>{const draft=clone(S.spec);const id=S.map.map_id;await openMap(id,null,false);S.spec=draft;S.draft=null;draftChanged();render();},{class:'btn btn-sm btn-outline'}):null,button(t('dismiss'),()=>{S.error=null;render();},{class:'btn btn-sm btn-quiet'})));
  if(S.needsData&&S.map?.dataset_id)banner.append(button(t('refresh'),()=>applyDraft(true),{class:'btn btn-sm btn-primary','data-testid':'source-refresh'}));
  return banner;
}
function openModal(type){S.modal=type;render();queueMicrotask(()=>document.querySelector('.modal button:not(.modal-close)')?.focus());}
function closeModal(){S.modal=null;render();}
async function showHistory(){try{const result=await request(`/api/maps/${id(S.map.map_id)}/history`);S.history=result.history || [];openModal('history');}catch(error){showError(error);}}
function modal(){
  if(!S.modal)return null;
  const box=node('section',{class:'modal',role:'dialog','aria-modal':'true','aria-labelledby':'modal-title',tabindex:-1},button('×',closeModal,{class:'icon-button modal-close','aria-label':t('close')}));
  if(S.modal==='open'){
    box.append(node('span',{class:'eyebrow'},t('openProject')),node('h2',{id:'modal-title'},t('openTitle')),hint(t('openHint')),node('div',{class:'import-choices'},button(`↥ ${t('zip')}`,()=>document.getElementById('zip-picker').click(),{class:'btn btn-outline','data-testid':'open-zip'}),button(`▱ ${t('folder')}`,()=>document.getElementById('folder-picker').click(),{class:'btn btn-outline','data-testid':'open-folder'}),button(`＋ ${t('recipe')}`,()=>document.getElementById('recipe-picker').click(),{class:'btn btn-outline','data-testid':'open-recipe'})),node('div',{style:'margin-top:18px'},hint(t('importHint'))));
    if(S.importEntries.length){
      box.append(section(t('csvSelected'),node('div',{class:'stack'},S.importEntries.map(entry=>node('span',{class:'tag'},entry.path)))));
      if(S.importMissing)box.append(node('div',{class:'validation-box'},`${t('missingFile')}: ${S.importMissing}`));
      box.append(node('div',{class:'modal-actions'},button(t('cancel'),()=>{S.importEntries=[];S.importRecipe=null;S.importMissing=null;render();},{class:'btn btn-quiet'}),button(t('retry'),()=>finishFileImport(),{class:'btn btn-primary','data-testid':'import-retry'})));
    }
  }else if(S.modal==='history'){
    box.append(node('span',{class:'eyebrow'},t('history')),node('h2',{id:'modal-title'},S.map.spec.title || t('untitled')),hint(t('historyHint')));
    if(!S.history.length)box.append(hint(t('noHistory')));
    for(const entry of [...S.history].reverse())box.append(node('div',{class:'history-item'},node('div',{class:'row spread'},node('strong',{},`r${entry.revision} · ${entry.title || t('untitled')}`),entry.revision===S.map.revision?node('span',{class:'tag'},t('currentPreview')):button(t('restore'),()=>restoreRevision(entry.revision),{class:'btn btn-outline btn-sm','data-testid':`restore-${entry.revision}`})),node('small',{},humanDate(entry.created))));
  }else if(S.modal==='export'){
    box.append(node('span',{class:'eyebrow'},`${t('revision')} ${S.map.revision}`),node('h2',{id:'modal-title'},t('exportTitle')),hint(t('exportHint')));
    if(dirty())box.append(node('div',{class:'validation-box',style:'margin-bottom:17px'},t('exportDraft')));
    for(const format of ['pdf','svg','png'])box.append(node('label',{class:'export-option'},node('input',{type:'checkbox',checked:true,value:format,name:'export-format','data-testid':`export-${format}`}),node('div',{},node('strong',{},format.toUpperCase()),node('small',{},t(`${format}Hint`)))));
    box.append(node('label',{class:'row',style:'font-size:12px;margin:16px 0'},node('input',{type:'checkbox',checked:true,'data-testid':'export-bundle'}),t('bundle')));
    if(S.exportArtifacts.length){box.append(node('h3',{style:'font-size:14px;margin-top:18px'},t('exportReady')),downloadList(S.exportArtifacts));}
    box.append(node('div',{class:'modal-actions'},button(t('close'),closeModal,{class:'btn btn-quiet'}),button(S.exportBusy?t('running'):t('exportSaved'),startExport,{class:'btn btn-primary','data-testid':'export-confirm',disabled:S.exportBusy})));
  }else if(S.modal==='csv'){
    box.append(node('span',{class:'eyebrow'},'CSV'),node('h2',{id:'modal-title'},t('csvTitle')),hint(t('csvHint')),node('div',{class:'stack'},button(t('csvFile'),()=>document.getElementById('csv-picker').click(),{class:'btn btn-outline','data-testid':'csv-file-select'}),S.csvFile?node('span',{class:'tag'},S.csvFile.name):null,button(t('csvPhotos'),()=>document.getElementById('csv-photos-picker').click(),{class:'btn btn-outline'}),...S.csvPhotos.map((file,index)=>field(`${file.name} → reference_photo`,textInput(S.csvPhotoPaths[index] || file.name,value=>S.csvPhotoPaths[index]=value,{placeholder:'photos/reference.jpg','data-testid':`csv-photo-path-${index}`})))),node('div',{class:'modal-actions'},button(t('cancel'),closeModal,{class:'btn btn-quiet'}),button(t('csvReplace'),importCsv,{class:'btn btn-primary',disabled:!S.csvFile,'data-testid':'csv-confirm'})));
  }
  const backdrop=node('div',{class:'modal-backdrop',onclick:e=>{if(e.target===e.currentTarget)closeModal();},onkeydown:e=>{
    if(e.key==='Escape')closeModal();
    if(e.key==='Tab'){const focusable=[...box.querySelectorAll('button:not(:disabled),input:not(:disabled),select,a[href]')];if(e.shiftKey&&document.activeElement===focusable[0]){e.preventDefault();focusable.at(-1)?.focus();}else if(!e.shiftKey&&document.activeElement===focusable.at(-1)){e.preventDefault();focusable[0]?.focus();}}
  }},box);return backdrop;
}
function artifactId(artifact){return artifact.artifact_id || artifact.id;}
function downloadList(artifacts){
  const list=node('div',{class:'download-list'});
  for(const a of artifacts){
    const aId=artifactId(a);if(!aId)continue;const name=a.name || a.path?.split(/[\\/]/).at(-1) || a.mime_type || aId;
    const isZip=a.mime_type==='application/zip'||name.endsWith('.zip');
    list.append(node('a',{class:'download-link',href:artifactUrl(aId,true),download:name,'data-testid':isZip?'export-download':`download-${aId}`},name,node('span',{},`${t('download')} ↓`)));
  }
  return list;
}
async function startExport(){
  const formats=[...document.querySelectorAll('input[name="export-format"]:checked')].map(el=>el.value);if(!formats.length){toast('PNG / SVG / PDF');return;}
  const bundle=!!document.querySelector('[data-testid="export-bundle"]')?.checked;
  S.exportBusy=true;S.error=null;S.exportArtifacts=[];
  try{const result=await mutate(`/api/maps/${id(S.map.map_id)}/export`,{revision:S.map.revision,formats,bundle,request_id:requestId()});watchJob(result.job_id,{mapId:S.map.map_id,kind:'export'});}catch(error){showError(error);}render();
}
async function restoreRevision(revision){
  try{await saveDraft();const mapId=S.map.map_id;const result=await mutate(`/api/maps/${id(mapId)}`,{base_revision:S.map.revision,restore_revision:revision,request_id:requestId()},'PATCH');sessionStorage.removeItem(`umap-draft-${mapId}`);S.modal=null;await openMap(mapId,null,false);watchJob(result.job_id,{mapId,kind:'preview'});}catch(error){showError(error);}
}
async function importZip(file){
  if(!file)return;S.busy=true;S.modal=null;render();
  try{const asset=await upload(file,'zip');const result=await mutate('/api/imports',{zip_asset_id:asset.asset_id,request_id:requestId()});if(result.needs_data){openImportedWizard(result.spec);}else{await openMap(result.map_id,null,false);watchJob(result.job_id,{mapId:result.map_id,kind:'create'});}}catch(error){showError(error);}finally{S.busy=false;render();}
}
function uploadKind(file,path){const name=path.toLowerCase();if(/\.(png|jpe?g)$/.test(name)&&!/(general|figure_ground|roads|water|green|pocket-front|pocket-back|field-card-\d+)\.png$/.test(name))return 'photo';if(name.endsWith('snapshot.json'))return 'snapshot';if(name.endsWith('recipe.json'))return 'recipe';return 'file';}
async function importFiles(files,folder=false){
  if(!files.length)return;S.busy=true;S.modal=null;render();
  try{
    const entries=folder?[]:[...S.importEntries];let recipePath=folder?null:S.importRecipe;let rootName='';
    if(folder){const first=files[0].webkitRelativePath || '';rootName=first.split('/')[0]+'/';}
    for(const file of files){
      const path=folder?(file.webkitRelativePath || file.name).slice(rootName.length):(files.length===1&&S.importMissing?S.importMissing:file.name);
      if(!path)continue;const kind=uploadKind(file,path);const asset=await upload(file,kind,path);const existing=entries.findIndex(entry=>entry.path===path);if(existing>=0)entries.splice(existing,1);entries.push({asset_id:asset.asset_id,path});
      if(path==='recipe.json'||(!recipePath&&/\.json$/i.test(path)&&!path.endsWith('snapshot.json')&&!path.endsWith('manifest.json')))recipePath=path;
    }
    S.importEntries=entries;S.importRecipe=recipePath;S.importMissing=null;
    await finishFileImport();
  }catch(error){S.error=error;S.modal='open';}finally{S.busy=false;render();}
}
async function finishFileImport(){
  S.busy=true;S.modal=null;S.error=null;render();
  try{
    if(!S.importRecipe)throw new Error(t('noRecipe'));
    const result=await mutate('/api/imports',{files:S.importEntries,recipe_path:S.importRecipe,request_id:requestId()});
    if(result.needs_data)openImportedWizard(result.spec);
    else{await openMap(result.map_id,null,false);watchJob(result.job_id,{mapId:result.map_id,kind:'create'});}
    S.importEntries=[];S.importRecipe=null;S.importMissing=null;
  }catch(error){S.error=error;S.modal='open';S.importMissing=error.code==='PROJECT_FILE_MISSING'?error.details?.path:null;}
  finally{S.busy=false;render();}
}
async function importCsv(){
  if(!S.csvFile)return;S.busy=true;render();
  try{
    const asset=await upload(S.csvFile,'csv');const files=[];
    for(const [index,file] of S.csvPhotos.entries()){const photo=await upload(file,'photo');files.push({asset_id:photo.asset_id,path:S.csvPhotoPaths[index] || file.name});}
    const result=await mutate('/api/places-csv',{asset_id:asset.asset_id,files});
    if(result.issues?.some(i=>i.severity==='error'))throw new Error(result.issues.map(i=>i.message).join('\n'));
    S.spec.places=result.places;S.selected=result.places[0]?.id || null;S.pageId=pages()[0]?.page_id;S.modal=null;draftChanged();toast(`${result.places.length} ${t('places').toLowerCase()}`);
  }catch(error){S.error=error;}finally{S.busy=false;render();}
}

function render(){
  if(selectedDrag)return;
  const busy=S.busy && S.screen!=='editor'?node('div',{class:'busy-screen',role:'status'},
    node('div',{class:'spinner'}),t('preparing'),S.wizardJob?button(t('cancelJob'),async()=>{
      try{await mutate('/api/jobs/'+id(S.wizardJob)+'/cancel',{});}catch(error){toast(error.message);}
    },{class:'btn btn-outline'}):null):null;
  root.replaceChildren(...[header(S.screen==='editor'),S.error?errorBanner():null,S.screen==='editor'?editor():S.screen==='wizard'?wizard():home(),modal(),busy].filter(Boolean));
  if(S.screen==='editor')refreshSaveStatus();
  requestAnimationFrame(fitPreview);
}
document.getElementById('zip-picker').addEventListener('change',e=>{importZip(e.target.files[0]);e.target.value='';});
document.getElementById('folder-picker').addEventListener('change',e=>{importFiles([...e.target.files],true);e.target.value='';});
document.getElementById('recipe-picker').addEventListener('change',e=>{importFiles([...e.target.files],false);e.target.value='';});
document.getElementById('csv-picker').addEventListener('change',e=>{S.csvFile=e.target.files[0] || null;e.target.value='';render();});
document.getElementById('csv-photos-picker').addEventListener('change',e=>{S.csvPhotos=[...e.target.files];e.target.value='';render();});
window.addEventListener('beforeunload',event=>{if(S.draftStatus==='autosaving'||S.draftStatus==='draftError'){event.preventDefault();event.returnValue='';}});
document.addEventListener('keydown',event=>{if((event.ctrlKey||event.metaKey)&&event.key==='s'&&S.screen==='editor'){event.preventDefault();applyDraft(false);}});
for(const type of ['input','change'])document.addEventListener(type,event=>{if(S.screen==='wizard'&&event.target.closest('.wizard-form'))wizardChanged();});
window.addEventListener('resize',fitPreview);

try {
  await bootstrap();S.config=await request('/api/config');await loadProjects();render();
} catch(error) {
  root.replaceChildren(node('main',{class:'fatal'},node('span',{class:'brand-symbol'},'u.'),node('h1',{},'Umap Studio'),node('p',{},t('localSession')),node('p',{style:'margin:15px 0;font-family:monospace;font-size:11px'},error.message),button(t('retry'),()=>location.reload(),{class:'btn btn-primary'})));
}
