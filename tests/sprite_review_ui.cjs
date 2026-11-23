/* Exercise the real editor with a controlled DOM/canvas and network. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../scripts/sprite_review.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const elementIds = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(match=>match[1]));
const inputIds = new Set([...html.matchAll(/<input[^>]*\bid="([^"]+)"/g)].map(match=>match[1]));
const hiddenIds = new Set([...html.matchAll(/<[a-z]+\b[^>]*\bid="([^"]+)"[^>]*\bhidden\b[^>]*>/g)].map(match=>match[1]));
const sample = [
  {region_id:'region_001', role:'export', bbox:[20,20,100,50], name:'资源底板'},
  {region_id:'region_002', role:'exclude', bbox:[200,20,100,50], asset_ref:'region_001'},
  {region_id:'region_003', role:'export', bbox:[400,20,100,50]},
];
// The page image is 1000 × 600 and the stage 1000 × 600, so screen and image coordinates match at scale 1.
function harness(search='') {
  const nodes = new Map(), events = new Map(), timers = new Map(), requests = [], gets = {};
  let doc, timerId = 0, activeRequests = 0, maxRequests = 0;
  let respond = async () => ({ok:true, json:async()=>({path:'/mock/regions.json'})});
  const paint = {setLineDash(){}, drawImage(){}, clearRect(){}, strokeRect(){}, fillRect(){}, fillText(){}, setTransform(){}, save(){}, restore(){},
    beginPath(){}, rect(){}, clip(){}, moveTo(){}, lineTo(){}, stroke(){}, measureText:t=>({width:t.length*10})};
  const element = tag => ({
    tagName:tag.toUpperCase(), id:'', children:[], attrs:{}, style:{}, value:'', scrollTop:0, width:240, height:140, className:'', textContent:'',
    append(...children){this.children.push(...children.map(child=>typeof child==='object'?child:{tagName:'#text',textContent:String(child),children:[],contains(node){return node===this;}}));},
    replaceChildren(...children){this.children=[];this.append(...children);},
    setAttribute(k,v){this.attrs[k]=v;}, getAttribute(k){return this.attrs[k]??null;},
    contains(node){return node===this||this.children.some(child=>child.contains(node));},
    querySelectorAll(){const buttons=[];const visit=n=>{if(n.tagName==='BUTTON')buttons.push(n);n.children.forEach(visit);};this.children.forEach(visit);return buttons;},
    querySelector(s){return this.querySelectorAll().find(n=>s==='button'||n.attrs['aria-current']==='page'||n.attrs['aria-pressed']==='true')||null;},
    focus(){doc.activeElement=this;}, select(){}, scrollIntoView(){},
    showModal(){this.open=true;}, close(value){this.returnValue=value;this.open=false;return this.onclose?.();},
    closest(){return ['INPUT','SELECT','TEXTAREA'].includes(this.tagName)?this:null;},
    getBoundingClientRect:()=>({left:0,top:0,right:1000,bottom:600,width:1000,height:600}),
    getContext:()=>paint, setPointerCapture(){},
  });
  const subscribe=(type,fn)=>{if(!events.has(type))events.set(type,[]);events.get(type).push(fn);};
  doc={activeElement:null,visibilityState:'visible',body:null,title:'',getElementById(id){
    if(!elementIds.has(id))return null;
    if(!nodes.has(id)){const n=element(inputIds.has(id)?'input':id==='canvas'?'canvas':'div');n.id=id;n.hidden=hiddenIds.has(id);nodes.set(id,n);}
    return nodes.get(id);
  },createElement:element,addEventListener:subscribe};
  const context={document:doc,window:{innerWidth:1200,innerHeight:800,devicePixelRatio:1,addEventListener:subscribe},location:{protocol:'file:',search},
    structuredClone, Date, URL, Image:class{constructor(){this.naturalWidth=1000;this.naturalHeight=600;}},
    setTimeout(fn){const id=++timerId;timers.set(id,fn);return id;},clearTimeout:id=>timers.delete(id),
    fetch:async(url,options)=>{
      if(!options){assert.ok(url in gets,`unexpected GET ${url}`);return {ok:true,json:async()=>gets[url]};}
      assert.ok(['/api/regions'+search,'/api/promote'+search].includes(url));
      const data=JSON.parse(options.body);requests.push(data);activeRequests++;maxRequests=Math.max(maxRequests,activeRequests);
      try{return await respond(data);}finally{activeRequests--;}
    },
  };
  context.window.addEventListener=subscribe;
  vm.createContext(context);vm.runInContext(script,context);context.sample=structuredClone(sample);
  const run=code=>vm.runInContext(code,context);
  // Scale 1 with no offset keeps the expected coordinates readable.
  run("regions=loadRegions(sample);view.s=1;view.ox=0;view.oy=0;view.fit=false;selectOnly(2);saveReady=true;redraw();");context.location.protocol='http:';
  const json=code=>JSON.parse(run(`JSON.stringify(${code})`));
  const key=(name,extra={})=>{const event={key:name,target:extra.target??null,preventDefault(){this.prevented=true;},...extra};for(const fn of events.get('keydown'))fn(event);return event;};
  return {context,nodes:{get:id=>doc.getElementById(id)},events,requests,gets,run,json,key,
    network(fn){respond=fn;}, maxRequests:()=>maxRequests,
    async tick(){const batch=[...timers.values()];timers.clear();await Promise.all(batch.map(fn=>fn()));},
    flush:()=>run('flushSave()'),
    name(value){nodes.get('assetName').value=value;nodes.get('assetName').oninput();run('flushPendingEdit()');},
    pointer(x,y,extra={}){return {button:0,clientX:x,clientY:y,pointerId:1,...extra};},
    async clean(){timers.clear();await run('flushSave()');},
  };
}
const text=node=>[node.textContent||'',...node.children.map(text)].join('');
const settle=()=>new Promise(resolve=>setImmediate(resolve));
async function main(){
  {
    const h=harness(),canvas=h.nodes.get('canvas');h.nodes.get('addText').onclick();
    canvas.onpointerdown(h.pointer(30,25));canvas.onpointermove(h.pointer(70,45));canvas.onpointerup();
    assert.deepEqual(h.json('[regions[3].bbox,regions[3].role]'),[[30,25,40,20],'text-remove']);
    h.nodes.get('typeTextKeep').onclick();await h.tick();
    assert.equal(h.requests.at(-1).regions[3].role,'text-keep');
    assert.equal(await h.run('confirmRegions()'),true);assert.equal(h.requests.at(-1).confirm,true);
    h.nodes.get('typeTextRemove').onclick();await h.tick();
    assert.equal(h.requests.at(-1).regions[3].role,'text-remove');assert.ok(!h.requests.at(-1).confirm);
    await h.clean();
  }
  {
    // A type change is one undo step and one save.
    const h=harness();h.run("setType('clean')");assert.equal(h.json('regions[2].role'),'exclude');
    h.run('undoChange()');assert.equal(h.json('regions[2].role'),'export');
    h.run('redoChange()');assert.equal(h.json('regions[2].role'),'exclude');
    await h.tick();assert.equal(h.requests.length,1);assert.equal(h.requests[0].regions[2].role,'exclude');
    assert.match(h.nodes.get('saveStatus').textContent,/已自动保存/);
  }
  {
    // An export another box references cannot change type; a batch of boxes is renamed and linked together.
    const h=harness();h.run("selectOnly(0);setType('clean')");
    assert.equal(h.json('undoStack.length'),0);assert.equal(h.json('regions[0].role'),'export');
    h.run('selectOnly(1);selectRegion(2,{ctrlKey:true});');h.name('同组控件');
    assert.deepEqual(h.json('regions.slice(1).map(r=>r.name)'),['同组控件','同组控件']);
    h.run("applyReference('region_001')");
    assert.equal(h.json('regions[2].asset_ref'),'region_001');assert.equal(h.json('regions[2].role'),'exclude');
    h.run('undoChange()');assert.equal(h.json('regions[2].asset_ref||null'),null);assert.equal(h.json('regions[2].role'),'export');
    h.run('undoChange()');assert.deepEqual(h.json('regions'),sample);await h.clean();
  }
  {
    // The drawing tool draws inside an existing box; a drawn box is one step and returns to the select tool.
    const h=harness(),canvas=h.nodes.get('canvas');h.nodes.get('add').onclick();assert.equal(h.json('tool'),'draw');
    canvas.onpointerdown(h.pointer(30,25));for(let n=1;n<=20;n++)canvas.onpointermove(h.pointer(30+n*2,25+n));
    assert.equal(h.json('undoStack.length'),0);assert.equal(h.requests.length,0);
    canvas.onpointerup();canvas.onlostpointercapture();assert.equal(h.json('undoStack.length'),1);
    assert.deepEqual(h.json('regions[3].bbox'),[30,25,40,20]);assert.equal(h.json('tool'),'select');
    await h.tick();assert.equal(h.requests[0].regions.length,4);
    h.run('undoChange()');assert.equal(h.json('regions.length'),3);await h.tick();assert.equal(h.requests.at(-1).regions.length,3);
  }
  {
    // With the select tool, a click on empty space clears the selection and draws nothing; a drag there draws.
    const h=harness(),canvas=h.nodes.get('canvas');
    canvas.onpointerdown(h.pointer(600,300));canvas.onpointermove(h.pointer(602,301));canvas.onpointerup();
    assert.equal(h.json('regions.length'),3);assert.equal(h.json('selectedIds.size'),0);assert.equal(h.json('undoStack.length'),0);
    canvas.onpointerdown(h.pointer(600,200));for(let n=1;n<=10;n++)canvas.onpointermove(h.pointer(600+n*8,200+n*4));canvas.onpointerup();
    assert.deepEqual(h.json('regions[3].bbox'),[600,200,80,40]);assert.equal(h.json('regions[selected].region_id'),'region_004');
    await h.clean();
  }
  {
    // Move, edge resize, corner resize and cancel.
    const h=harness(),canvas=h.nodes.get('canvas');canvas.onpointerdown(h.pointer(450,40));
    canvas.onpointermove(h.pointer(480,60));canvas.onpointerup();assert.deepEqual(h.json('regions[2].bbox'),[430,40,100,50]);
    h.run('undoChange()');assert.deepEqual(h.json('regions[2].bbox'),[400,20,100,50]);
    canvas.onpointerdown(h.pointer(500,45));canvas.onpointermove(h.pointer(600,45));canvas.onpointerup();
    assert.deepEqual(h.json('regions[2].bbox'),[400,20,200,50]);h.run('undoChange()');
    canvas.onpointerdown(h.pointer(400,20));canvas.onpointermove(h.pointer(390,10));canvas.onpointerup();
    assert.deepEqual(h.json('regions[2].bbox'),[390,10,110,60]);h.run('undoChange()');
    canvas.onpointerdown(h.pointer(450,40));canvas.onpointermove(h.pointer(480,60));canvas.onpointercancel();
    assert.deepEqual(h.json('regions[2].bbox'),[400,20,100,50]);assert.equal(h.json('drag'),null);await h.clean();
  }
  {
    // Several selected boxes move together.
    const h=harness(),canvas=h.nodes.get('canvas');h.run('selectOnly(0);selectRegion(2,{ctrlKey:true});redraw()');
    canvas.onpointerdown(h.pointer(450,40));canvas.onpointermove(h.pointer(460,50));canvas.onpointerup();
    assert.deepEqual(h.json('[regions[0].bbox,regions[2].bbox]'),[[30,30,100,50],[410,30,100,50]]);
    assert.equal(h.json('undoStack.length'),1);await h.clean();
  }
  {
    const h=harness();h.nodes.get('x').value='410';h.nodes.get('x').oninput();
    h.nodes.get('w').value='140';h.nodes.get('w').oninput();assert.equal(h.json('undoStack.length'),0);
    await h.tick();assert.equal(h.json('undoStack.length'),1);assert.deepEqual(h.json('regions[2].bbox'),[410,20,140,50]);
    await h.tick();assert.equal(h.requests.length,1);h.run('undoChange()');
    assert.deepEqual(h.json('regions[2].bbox'),[400,20,100,50]);
    h.nodes.get('w').value='-1';h.nodes.get('w').oninput();h.run('flushPendingEdit()');
    assert.deepEqual(h.json('regions[2].bbox'),[400,20,100,50]);await h.clean();
  }
  {
    // Arrow keys nudge the selection; repeated presses are one undo step.
    const h=harness(),canvas=h.nodes.get('canvas');
    h.key('ArrowRight',{target:canvas});h.key('ArrowRight',{target:canvas});h.key('ArrowDown',{target:canvas,shiftKey:true});
    assert.deepEqual(h.json('regions[2].bbox'),[402,30,100,50]);assert.equal(h.json('undoStack.length'),0);
    await h.tick();assert.equal(h.json('undoStack.length'),1);assert.equal(h.json('undoStack[0].label'),'微调位置');
    h.run('undoChange()');assert.deepEqual(h.json('regions[2].bbox'),[400,20,100,50]);
    // A nudge stops at the image edge.
    h.run("regions[2].bbox=[990,20,10,10];redraw()");h.key('ArrowRight',{target:canvas});assert.deepEqual(h.json('regions[2].bbox'),[990,20,10,10]);
    await h.clean();
  }
  {
    // Delete removes the selection; Escape clears it; Tab walks the boxes; ⌘A selects all.
    const h=harness(),canvas=h.nodes.get('canvas');
    h.key('Escape',{target:canvas});assert.equal(h.json('selectedIds.size'),0);
    h.key('Tab',{target:canvas});assert.equal(h.json('selected'),0);h.key('Tab',{target:canvas});assert.equal(h.json('selected'),1);
    h.key('a',{target:canvas,metaKey:true});assert.equal(h.json('selectedIds.size'),3);
    h.run('selectOnly(2);redraw()');const del=h.key('Delete',{target:canvas});await settle();
    assert.equal(del.prevented,true);assert.equal(h.json('regions.length'),2);h.run('undoChange()');assert.equal(h.json('regions.length'),3);
    // Keys typed into a field stay there.
    h.run('selectOnly(2);redraw()');h.key('Delete',{target:h.nodes.get('assetName')});assert.equal(h.json('regions.length'),3);
    await h.clean();
  }
  {
    const h=harness();h.nodes.get('assetName').value='输入后自动保存';h.nodes.get('assetName').oninput();
    await h.tick();assert.equal(h.json('regions[2].name'),'输入后自动保存');assert.equal(h.json('undoStack.length'),1);
    await h.tick();assert.equal(h.requests[0].regions[2].name,'输入后自动保存');
    const e=h.key('z',{ctrlKey:true,target:h.nodes.get('assetName')});assert.equal(e.prevented,true);assert.equal(h.json('regions[2].name||null'),null);
    await h.clean();
  }
  {
    const h=harness();h.nodes.get('assetName').value='切换前输入';h.nodes.get('assetName').oninput();
    h.run('selectOnly(0);redraw();');h.nodes.get('assetName').onchange();
    assert.equal(h.json('regions[2].name'),'切换前输入');assert.equal(h.json('regions[0].name'),'资源底板');
    assert.equal(h.json('undoStack.length'),1);await h.clean();
  }
  {
    const h=harness();h.nodes.get('x').value='410';h.nodes.get('x').oninput();
    h.run('selectOnly(0);redraw();');h.nodes.get('x').onchange();
    assert.deepEqual(h.json('regions[2].bbox'),[410,20,100,50]);assert.deepEqual(h.json('regions[0].bbox'),sample[0].bbox);
    assert.equal(h.json('undoStack.length'),1);await h.clean();
  }
  {
    const h=harness();h.nodes.get('x').oninput();h.run('flushPendingEdit()');assert.equal(h.json('undoStack.length'),0);
    assert.equal(h.requests.length,0);assert.equal(h.nodes.get('saveStatus').textContent,'没有待保存的修改');
  }
  {
    const h=harness();h.run('selectOnly(0);selectRegion(2,{shiftKey:true});removeSelected();');
    assert.equal(h.json('regions.length'),0);await h.tick();assert.deepEqual(h.requests.at(-1).regions,[]);
    h.run('undoChange()');assert.deepEqual(h.json('regions'),sample);h.run('redoChange()');assert.equal(h.json('regions.length'),0);await h.clean();
  }
  {
    const h=harness();for(let n=0;n<105;n++)h.name(`name-${n}`);assert.equal(h.json('undoStack.length'),100);
    for(let n=0;n<100;n++)h.run('undoChange()');assert.equal(h.json('regions[2].name'),'name-4');
    assert.equal(h.json('redoStack.length'),100);h.name('new-branch');assert.equal(h.json('redoStack.length'),0);await h.clean();
  }
  {
    const h=harness(),waiting=[];h.network(()=>new Promise(resolve=>waiting.push(resolve)));
    h.name('first');const pending=h.flush();assert.equal(h.requests.length,1);
    h.name('second');h.name('third');h.run('undoChange()');const other=h.flush();assert.equal(pending,other);assert.equal(h.requests.length,1);
    waiting.shift()({ok:true,json:async()=>({path:'/mock/regions.json'})});await settle();
    assert.equal(h.requests.length,2);assert.equal(h.requests[1].regions[2].name,'second');
    waiting.shift()({ok:true,json:async()=>({path:'/mock/regions.json'})});await pending;
    assert.equal(h.maxRequests(),1);assert.equal(h.json('pendingSave'),null);assert.match(h.nodes.get('saveStatus').textContent,/已自动保存/);
  }
  {
    const h=harness();assert.equal(h.nodes.get('retrySave').hidden,true);
    h.network(async()=>({ok:false,json:async()=>({error:'disk full'})}));h.name('保留失败的修改');await h.flush();
    assert.match(h.nodes.get('saveStatus').textContent,/保存失败/);assert.equal(h.json('pendingSave.data.regions[2].name'),'保留失败的修改');
    assert.equal(h.nodes.get('retrySave').hidden,false);
    const unload={preventDefault(){this.prevented=true;}};h.events.get('beforeunload')[0](unload);assert.equal(unload.prevented,true);
    h.network(async()=>({ok:true,json:async()=>({path:'/mock/regions.json'})}));await h.nodes.get('retrySave').onclick();
    assert.equal(h.json('pendingSave'),null);assert.match(h.nodes.get('saveStatus').textContent,/已自动保存/);assert.equal(h.nodes.get('retrySave').hidden,true);
    const clean={preventDefault(){this.prevented=true;}};h.events.get('beforeunload')[0](clean);assert.equal(clean.prevented,undefined);
  }
  {
    // A hidden tab saves typed edits but lets a drag in progress finish.
    const h=harness(),canvas=h.nodes.get('canvas');
    canvas.onpointerdown(h.pointer(450,40));canvas.onpointermove(h.pointer(470,40));
    h.context.document.visibilityState='hidden';for(const fn of h.events.get('visibilitychange'))fn();
    canvas.onpointermove(h.pointer(490,40));canvas.onpointerup();
    assert.deepEqual(h.json('regions[2].bbox'),[440,20,100,50]);assert.equal(h.json('undoStack.length'),1);await h.clean();
  }
  {
    // The inspector follows the selection: one box shows its crop and geometry; several share one panel.
    const h=harness();
    assert.equal(h.nodes.get('editor').hidden,false);assert.equal(h.nodes.get('emptyState').hidden,true);
    assert.equal(h.nodes.get('editorNumber').textContent,'#03');assert.equal(h.nodes.get('dimSize').textContent,'100 × 50 px');
    assert.equal(h.nodes.get('typeExport').attrs['aria-checked'],'true');assert.equal(h.nodes.get('componentFields').hidden,false);
    h.run('selectOnly(1);redraw()');
    assert.equal(h.nodes.get('typeRef').attrs['aria-checked'],'true');assert.equal(h.nodes.get('refBox').hidden,false);
    assert.match(text(h.nodes.get('refCurrent')),/资源底板本页素材 #01/);assert.equal(h.nodes.get('picker').hidden,true);
    h.run('selectOnly(0);selectRegion(2,{ctrlKey:true});redraw()');
    assert.equal(h.nodes.get('editorNumber').textContent,'2 个');assert.equal(h.nodes.get('typeShared').disabled,true);
    assert.equal(h.nodes.get('geometry').hidden,true);assert.equal(h.nodes.get('remove').textContent,'删除所选 2 个');
    h.run('selectOnly(-1);redraw()');
    assert.equal(h.nodes.get('editor').hidden,true);assert.match(h.nodes.get('emptySummary').textContent,/3 个选区：导出 2，公共 0，引用 1，去字 0，留字 0，清理 0/);
  }
  {
    // The list shows type and name, filters by type and flags boxes that still need a look.
    const h=harness(),list=h.nodes.get('list'),filters=h.nodes.get('filters');
    assert.equal(list.children.length,3);assert.equal(h.nodes.get('regionCount').textContent,3);
    assert.deepEqual(list.children.map(row=>text(row.children[2])),['资源底板导出 100 × 50','未命名引用 #01 资源底板','未命名导出 100 × 50']);
    assert.equal(list.children[2].children[3].attrs['data-level'],'warn');assert.equal(list.children[1].children[3].attrs['data-level'],undefined);
    const chips=filters.children.map(text);assert.deepEqual(chips,['全部 3','导出 2','公共 0','引用 1','去字 0','留字 0','清理 0','待处理 1']);
    filters.children[3].onclick();assert.deepEqual(list.children.map(row=>row.children[0].textContent),['02']);
    const issues=filters.children.at(-1);issues.onclick();assert.deepEqual(list.children.map(row=>row.children[0].textContent),['03']);
    filters.children.at(-1).onclick();assert.equal(list.children.length,3);
    // Hovering a row highlights its box; clicking selects it.
    list.children[0].onmouseenter();assert.equal(h.json('hot'),0);list.children[0].onmouseleave();assert.equal(h.json('hot'),-1);
    list.children[0].onclick({});assert.equal(h.json('selected'),0);
  }
  {
    // Confirmation first lists what needs attention; a clean list confirms and moves to the next unconfirmed page.
    const h=harness('?page=shop'),status=h.context.document.getElementById('confirmStatus');
    h.gets['/api/library']={assets:[],marks:[],references:[]};
    h.gets['/api/pages?page=shop']={current:'shop',pages:[{id:'shop',title:'商店',confirmed:false,region_count:3},{id:'bag',title:'背包',confirmed:false,region_count:1}]};
    await h.run('loadSession()');
    await h.nodes.get('confirmRegions').onclick();
    assert.equal(h.nodes.get('checkPanel').hidden,false);assert.equal(h.requests.length,0);
    assert.match(text(h.nodes.get('checkBody')),/必须处理没有，可以确认。建议看一眼（1）#03 还没有名字/);
    assert.match(h.nodes.get('checkSummary').textContent,/本页将切出 2 个素材。另有 1 处引用其他素材，0 处只清理背景/);
    assert.equal(h.nodes.get('checkConfirm').textContent,'确认并去「背包」');assert.equal(h.nodes.get('checkConfirm').disabled,false);
    await h.nodes.get('checkConfirm').onclick();
    assert.equal(h.requests.at(-1).confirm,true);assert.equal(status.attrs['data-state'],'confirmed');
    assert.equal(h.nodes.get('checkPanel').hidden,true);assert.equal(h.context.location.href,'?page=bag');
    assert.equal(h.json('pages[0].confirmed'),true);
  }
  {
    // Confirmation is its own request; any later edit puts the page back to unconfirmed.
    const h=harness(),status=h.context.document.getElementById('confirmStatus');h.gets['/api/library']={assets:[],marks:[],references:[]};
    h.run("setType('clean')");assert.equal(await h.run('confirmRegions()'),true);
    assert.equal(h.requests.length,2);assert.equal(h.requests[0].confirm,undefined);
    assert.equal(h.requests[1].confirm,true);assert.equal(h.requests[1].regions[2].role,'exclude');
    assert.equal(status.attrs['data-state'],'confirmed');assert.match(status.textContent,/已确认/);
    h.run('undoChange()');assert.equal(status.attrs['data-state'],'pending');assert.equal(status.textContent,'未确认');
    await h.tick();assert.equal(h.requests.length,3);assert.equal(h.requests[2].confirm,undefined);
    h.network(async()=>({ok:false,json:async()=>({error:'拒绝'})}));
    await h.run('confirmRegions()');
    assert.equal(status.attrs['data-state'],'pending');assert.match(text(h.nodes.get('status')),/确认失败：拒绝/);
  }
  {
    // Without any region the checklist blocks and the page refuses to confirm.
    const h=harness(),status=h.context.document.getElementById('confirmStatus');h.gets['/api/library']={assets:[],marks:[],references:[]};
    h.run("regions=[]");
    await h.run('openChecklist()');assert.equal(h.nodes.get('checkConfirm').disabled,true);
    assert.match(text(h.nodes.get('checkBody')),/必须处理（1）至少要有一个选区/);
    await h.run('confirmRegions()');assert.equal(h.requests.filter(r=>r.confirm).length,0);assert.notEqual(status.attrs['data-state'],'confirmed');
    assert.match(text(h.nodes.get('status')),/至少需要一个选区/);
  }
  {
    // A library asset is referenced from the picker; the box becomes an excluded reference.
    const h=harness();
    h.gets['/api/library']={assets:[{key:'close_button@normal',component_id:'close_button',state:'normal',origin:'shared-v1'}],marks:[],references:[]};
    await h.run('refreshShared()');await h.run("setType('ref')");
    assert.equal(h.json('draftType'),'ref');assert.equal(h.nodes.get('typeRef').attrs['aria-checked'],'true');
    assert.equal(h.json('regions[2].role'),'export');assert.equal(h.nodes.get('picker').hidden,false);
    const options=h.json('pickerButtons.map(b=>b.title)');
    assert.deepEqual(options,['close_button@normal（素材库 shared-v1）','#01 资源底板']);
    assert.equal(h.run('pickerButtons[0].children[0].children[0].src'),'/api/library/image?key=close_button%40normal');
    h.run('pickerButtons[0].onclick()');
    assert.deepEqual(h.json('regions[2]'),{...sample[2],role:'exclude',library_ref:{component_id:'close_button',state:'normal'}});
    assert.equal(h.json('draftType'),null);assert.equal(h.nodes.get('picker').hidden,true);
    assert.match(text(h.nodes.get('refCurrent')),/close_button@normal公共组件 close_button@normal，素材库 shared-v1/);
    await h.tick();assert.deepEqual(h.requests.at(-1).regions[2].library_ref,{component_id:'close_button',state:'normal'});
    // Change the target from the open picker; search narrows the options.
    await h.run('openPicker()');h.nodes.get('pickerSearch').value='资源';h.nodes.get('pickerSearch').oninput();
    assert.deepEqual(h.json('pickerButtons.map(b=>b.title)'),['#01 资源底板']);h.run('pickerButtons[0].onclick()');
    assert.deepEqual(h.json('regions[2]'),{...sample[2],role:'exclude',asset_ref:'region_001'});
    h.run("applyReference('lib:close_button@normal');setType('export')");assert.deepEqual(h.json('regions[2]'),sample[2]);
    h.run('undoChange()');assert.deepEqual(h.json('regions[2].library_ref'),{component_id:'close_button',state:'normal'});
    // The library no longer lists the asset: the page keeps the link visible, flags it and refuses to confirm.
    h.gets['/api/library']={assets:[],marks:[],references:[]};await h.run('refreshShared()');
    assert.equal(h.nodes.get('refCurrent').attrs['data-missing'],'true');assert.match(text(h.nodes.get('refCurrent')),/找不到这个公共组件/);
    assert.equal(h.nodes.get('list').children[2].children[3].attrs['data-level'],'block');
    await h.clean();await h.run('openChecklist()');assert.equal(h.nodes.get('checkConfirm').disabled,true);
    assert.match(text(h.nodes.get('checkBody')),/#03 引用的公共组件 close_button@normal 找不到了/);
    const sent=h.requests.length;await h.run('confirmRegions()');
    assert.equal(h.requests.length,sent);assert.match(text(h.nodes.get('status')),/1 个选区引用的公共组件找不到/);
  }
  {
    // One page at a time: requests carry the page, and switching waits for this page's edits to be saved.
    const h=harness('?page=shop'),menu=h.context.document.getElementById('pageMenu');
    h.gets['/api/library']={assets:[{key:'close_button',component_id:'close_button'}]};
    h.gets['/api/pages?page=shop']={current:'shop',pages:[
      {id:'home',title:'首页',confirmed:true,region_count:4},{id:'shop',title:'商店',confirmed:false,region_count:3}]};
    await h.run('loadSession()');
    assert.equal(h.json('library.length'),1);assert.equal(h.nodes.get('pageTitle').textContent,'商店');assert.equal(h.nodes.get('pageNumber').textContent,'02');
    assert.equal(h.nodes.get('progressText').textContent,'已确认 1 / 2 页');assert.equal(h.nodes.get('prevPage').disabled,false);assert.equal(h.nodes.get('nextPage').disabled,true);
    assert.deepEqual(h.nodes.get('pageDots').children.map(dot=>[dot.attrs['data-done'],dot.attrs['data-here']]),[['true','false'],['false','true']]);
    const [home,shop]=menu.children;
    assert.deepEqual([text(home),home.attrs['aria-current']],['01首页已确认，4 个选区',undefined]);
    assert.deepEqual([shop.attrs['data-confirmed'],shop.attrs['aria-current']],['false','page']);assert.equal(shop.onclick,undefined);
    h.name('切页前的修改');await h.nodes.get('prevPage').onclick();
    assert.equal(h.requests.at(-1).regions[2].name,'切页前的修改');assert.equal(h.context.location.href,'?page=home');
    h.network(async()=>({ok:false,json:async()=>({error:'disk full'})}));h.name('没存上');
    h.context.location.href='';await home.onclick();
    assert.equal(h.context.location.href,'');assert.match(text(h.nodes.get('status')),/暂时不能切换页面/);
    h.gets['/api/pages?page=shop']={current:'shop',pages:[{id:'shop',title:'商店',confirmed:false,region_count:3}]};
    await h.run('loadSession()');assert.equal(h.nodes.get('progress').hidden,true);assert.equal(h.nodes.get('pageTrigger').disabled,true);
  }
  {
    // Marking a shared component: pick the type, give it an ID; one source per component.
    const h=harness(),id=h.nodes.get('componentId'),state=h.nodes.get('componentState');
    h.gets['/api/library']={assets:[],marks:[],references:[]};
    h.run("setType('shared')");assert.equal(h.json('draftType'),'shared');assert.equal(h.nodes.get('componentHint').hidden,false);
    assert.equal(h.context.document.activeElement,id);assert.equal(h.json('regions[2].shared||null'),null);
    id.value='Close Button';await id.onchange();assert.match(text(h.nodes.get('status')),/小写字母/);assert.equal(h.json('regions[2].shared||null'),null);
    id.value='close_button';state.value='normal';await id.onchange();
    assert.deepEqual(h.json('regions[2]'),{...sample[2],component_id:'close_button',state:'normal',shared:true});
    assert.equal(h.json('draftType'),null);assert.equal(h.nodes.get('typeShared').attrs['aria-checked'],'true');
    assert.match(h.nodes.get('sharedNoteTitle').textContent,/公共组件 close_button@normal，待生成/);assert.match(text(h.nodes.get('sharedRefs')),/还没有被引用/);
    await h.tick();assert.equal(h.requests.at(-1).regions[2].shared,true);
    // An export that already has a component ID becomes shared in one click.
    h.run("selectOnly(0);regions[0].component_id='bar';redraw()");await h.run("setType('shared')");assert.equal(h.json('regions[0].shared'),true);
    await h.run('undoChange()');assert.equal(h.json('regions[0].shared||null'),null);
    // The same key cannot be marked twice on this page, on another page, or over a library asset.
    const mark=async(value,st='')=>{h.run("selectOnly(0);redraw()");await h.run(`markShared('${value}','${st}')`);};
    await mark('close_button','normal');
    assert.match(text(h.nodes.get('status')),/本页已有公共组件 close_button@normal/);assert.equal(h.json('regions[0].shared||null'),null);
    h.run("sharedMarks=[{key:'gem_icon',component_id:'gem_icon',page:'home',title:'首页',region_id:'gem',bbox:[1,2,30,40]}]");
    await mark('gem_icon');assert.match(text(h.nodes.get('status')),/已在「首页」标记/);
    h.run("library=[{key:'coin',component_id:'coin',origin:'shared-v1'}]");
    await mark('coin');assert.match(text(h.nodes.get('status')),/素材库已有 coin/);
    assert.equal(h.json('regions[0].shared||null'),null);
    // A shared mark only lives on export regions; a multiple selection cannot become one component.
    await h.run("selectOnly(2);setType('clean')");assert.equal(h.json('regions[2].shared||null'),null);
    h.run('selectOnly(0);selectRegion(2,{ctrlKey:true})');await h.run("setType('shared')");assert.match(text(h.nodes.get('status')),/一次只能设一个/);
    await h.clean();
  }
  {
    // Another page references a pending shared component: unmarking, renaming, changing type, deleting and undo are blocked.
    const h=harness(),status=h.context.document.getElementById('status');
    h.gets['/api/library']={assets:[],marks:[],references:[]};
    await h.run("markShared('close_button','')");await h.tick();const marked=h.json('regions');
    h.gets['/api/library']={assets:[],marks:[],references:[{key:'close_button',page:'shop',title:'商店',region_ids:['a','b']}]};
    await h.run("setType('export')");
    assert.deepEqual(h.json('regions'),marked);assert.match(text(status),/公共组件 close_button 还被「商店」（2 处）引用/);
    const go=status.children.find(child=>child.textContent==='去「商店」');assert.ok(go);
    h.nodes.get('componentId').value='close_icon';await h.nodes.get('componentId').onchange();assert.deepEqual(h.json('regions'),marked);
    await h.run("setType('clean')");await h.run('removeSelected()');assert.deepEqual(h.json('regions'),marked);
    const depth=h.json('undoStack.length');await h.run('undoChange()');
    assert.deepEqual(h.json('regions'),marked);assert.equal(h.json('undoStack.length'),depth);
    // The inspector shows who references it, with a link there.
    assert.match(text(h.nodes.get('sharedRefs')),/被引用 2 处：去「商店」2 处/);
    // Following the link saves this page first and selects the referencing boxes there.
    await go.onclick();assert.equal(h.context.location.href,'?page=shop&select=a%2Cb');
    // Once the batch is in the library the source may drop its mark freely.
    h.gets['/api/library']={assets:[{key:'close_button',component_id:'close_button',origin:'shared-v2'}],marks:[],references:[{key:'close_button',page:'shop',title:'商店',region_ids:['a','b']}]};
    await h.run('refreshShared()');assert.equal(h.nodes.get('sharedNote').attrs['data-stored'],'true');
    await h.run("setType('export')");assert.equal(h.json('regions[2].shared||null'),null);
    await h.clean();
  }
  {
    // The server is the last check: a stale page that drops a referenced mark is refused and told where to look.
    const h=harness(),status=h.context.document.getElementById('status');
    h.network(async()=>({ok:false,json:async()=>({error:'公共组件 x 仍被引用',blocked:[{key:'x',pages:[{page:'shop',title:'商店',region_ids:['a']}]}]})}));
    h.name('改名');await h.flush();
    assert.match(h.nodes.get('saveStatus').textContent,/保存失败/);assert.match(text(status),/保存被拦下：公共组件 x 还被「商店」（1 处）引用，先撤销/);
    assert.ok(status.children.some(child=>child.textContent==='去「商店」'));
  }
  {
    // Picker: this page's exports and every shared component carry a thumbnail; pending ones are badged and may be confirmed.
    const h=harness();
    const gem={key:'gem_icon',component_id:'gem_icon',name:'宝石',page:'home',title:'首页',region_id:'gem',bbox:[1,2,30,40],confirmed:true,in_library:false};
    h.gets['/api/library']={assets:[{key:'coin',component_id:'coin',origin:'shared-v1',sha256:'abcdef0123456789'}],
      marks:[gem,{...gem,key:'own',component_id:'own',page:'shop'}],references:[]};
    h.gets['/api/pages?page=shop']={current:'shop',pages:[{id:'shop',title:'商店',confirmed:false,region_count:3}]};
    await h.run("currentPage='shop';refreshShared()");await h.run("selectOnly(1);redraw();openPicker()");
    const titles=()=>h.json('pickerButtons.map(b=>b.title)');
    assert.deepEqual(titles(),['coin（素材库 shared-v1）','宝石，gem_icon，待生成，来自「首页」','#01 资源底板','#03 未命名']);
    assert.equal(h.run('pickerButtons[0].children[0].children[0].src'),'/api/library/image?key=coin&v=abcdef012345');
    assert.equal(h.run('pickerButtons[1].children[0].children[0].src'),'/api/crop?page=home&bbox=1,2,30,40&size=160');
    assert.equal(h.run('pickerButtons[1].children[0].children[1].textContent'),'待生成');
    assert.equal(h.run('pickerButtons[0].children[0].children.length'),1);
    assert.equal(h.run('pickerButtons[2].children[0].children[0].className'),'crop');
    // Opening the picker refreshes from the server.
    h.gets['/api/library']={...h.gets['/api/library'],assets:[...h.gets['/api/library'].assets,{key:'star',component_id:'star',origin:'shared-v2'}]};
    await h.run('openPicker()');
    assert.deepEqual(titles().slice(0,3),['coin（素材库 shared-v1）','star（素材库 shared-v2）','宝石，gem_icon，待生成，来自「首页」']);
    h.run('pickerButtons[2].onclick()');
    assert.deepEqual(h.json('regions[1].library_ref'),{component_id:'gem_icon'});
    assert.match(text(h.nodes.get('refCurrent')),/宝石公共组件 gem_icon，待生成，来自「首页」/);
    assert.equal(h.run("$('refCurrent').children[0].children[0].src"),'/api/crop?page=home&bbox=1,2,30,40&size=160');
    assert.equal(await h.run('confirmRegions()'),true);
    assert.equal(h.requests.at(-1).confirm,true);assert.equal(h.nodes.get('confirmStatus').attrs['data-state'],'confirmed');
  }
  {
    // The shared panel lists library assets, pending marks and this page's marks; a click opens one large card.
    const h=harness(),list=h.nodes.get('sharedList'),card=h.nodes.get('sharedDetail');
    h.gets['/api/library']={
      assets:[{key:'coin',component_id:'coin',origin:'shared-v1',dimensions:[48,48]}],
      marks:[{key:'gem_icon',component_id:'gem_icon',name:'宝石',page:'home',title:'首页',region_id:'gem',bbox:[1,2,30,40],confirmed:false,in_library:false}],
      references:[{key:'gem_icon',page:'shop',title:'商店',region_ids:['g1','g2']},{key:'gem_icon',page:'home',title:'首页',region_ids:['g0']}]};
    h.gets['/api/pages']={current:'shop',pages:[]};
    h.run("regions[0].component_id='bar';regions[0].shared=true;regions[1].role='exclude';regions[1].library_ref={component_id:'gem_icon'};delete regions[1].asset_ref;currentPage='shop';currentTitle='商店';");
    h.run('showTab(true)');await settle();await h.run('refreshShared()');
    assert.equal(h.nodes.get('regionPanel').hidden,true);assert.equal(h.nodes.get('sharedPanel').hidden,false);
    assert.equal(h.nodes.get('sharedInfo').textContent,'素材库 1 个，待生成 2 个');assert.equal(h.nodes.get('sharedCount').textContent,3);
    const headings=list.children.filter(node=>node.className==='group').map(node=>node.textContent);
    assert.deepEqual(headings,['素材库 shared-v1','待生成，来源页确认后排进下一批']);
    const items=list.children.filter(node=>node.className==='cards').flatMap(grid=>grid.children);
    assert.deepEqual(items.map(button=>button.children[1].textContent),['coin','宝石','资源底板']);
    // Other pages come from the server; this page counts its live regions, not the server's older copy (g1, g2).
    assert.deepEqual(items[1].children.slice(2).map(node=>node.textContent),['gem_icon','来自「首页」','引用 2 处']);
    assert.deepEqual(items[2].children.slice(2).map(node=>node.textContent),['bar','来自「商店」','还没有引用']);
    assert.equal(items[2].children[0].children[0].className,'crop');
    items[1].onclick();
    assert.equal(card.hidden,false);assert.equal(items[1].attrs['aria-expanded'],'true');
    assert.equal(h.nodes.get('sharedDetailImage').src,'/api/crop?page=home&bbox=1,2,30,40&size=480');
    assert.match(h.nodes.get('sharedDetailInfo').textContent,/尺寸：30 × 40 px，来源页原图裁片/);
    assert.match(h.nodes.get('sharedDetailInfo').textContent,/待生成，该页尚未确认/);
    const refs=h.nodes.get('sharedDetailRefs').children.filter(node=>node.tagName==='BUTTON').map(b=>b.textContent);
    assert.deepEqual(refs,['本页 1 处','「首页」 1 处','查看来源框']);
    // This page's reference selects its boxes in place.
    h.nodes.get('sharedDetailRefs').children.find(b=>b.textContent==='本页 1 处').onclick({stopPropagation(){}});
    assert.equal(card.hidden,true);assert.deepEqual(h.json('[...selectedIds]'),['region_002']);
    items[0].onclick();assert.equal(h.nodes.get('sharedDetailImage').src,'/api/library/image?key=coin');
    assert.match(h.nodes.get('sharedDetailInfo').textContent,/尺寸：48 × 48 px，最终 PNG[\s\S]*来源：素材库 shared-v1/);
    items[1].onclick();assert.equal(h.json('detailKey'),'gem_icon');items[1].onclick();assert.equal(card.hidden,true);
    items[0].onclick();card.onclick({target:card});assert.equal(card.hidden,true);
    items[0].onclick();const esc=h.key('Escape');assert.equal(card.hidden,true);assert.equal(esc.prevented,true);
    // The source link of another page's mark leaves through the saved-page path.
    items[1].onclick();await h.nodes.get('sharedDetailRefs').children.at(-1).onclick({stopPropagation(){}});
    assert.equal(h.context.location.href,'?page=home&select=gem');
    h.run('showTab(false)');assert.equal(h.nodes.get('sharedPanel').hidden,true);
    assert.equal(h.requests.length,0);
  }
  for(const choice of ['cancel','keep','delete']){
    const h=harness('?page=shop');
    h.gets['/api/library']={assets:[],marks:[{key:'close_button@normal',component_id:'close_button',state:'normal',page:'home',title:'首页',region_id:'old_source',bbox:[1,2,30,40]}],references:[]};
    h.run("regions[2].role='exclude';regions[2].library_ref={component_id:'close_button',state:'normal'};currentPage='shop'");
    await h.run('refreshShared()');h.run('redraw()');
    const button=h.nodes.get('promoteSource'),dialog=h.nodes.get('promoteDialog');
    assert.equal(button.hidden,false);await button.onclick();assert.equal(dialog.open,true);
    assert.match(h.nodes.get('promoteInfo').textContent,/所有引用将使用当前选框/);
    assert.equal(h.requests.length,0);await dialog.close(choice);
    if(choice==='cancel'){assert.equal(h.requests.length,0);assert.equal(h.context.location.href,undefined);}
    else{
      assert.deepEqual(h.requests.at(-1),{region_id:'region_003',key:'close_button@normal',old_page:'home',old_id:'old_source',delete_old:choice==='delete'});
      assert.equal(h.context.location.href,'?page=shop&select=region_003');
    }
    await h.clean();
  }
  for(const hasOldFrame of [true,false]){
    const h=harness('?page=shop'),key='close_button@normal';
    h.gets['/api/library']={assets:[{key,component_id:'close_button',state:'normal',origin:'shared_v1'}],
      marks:hasOldFrame?[{key,component_id:'close_button',state:'normal',page:'home',title:'首页',region_id:'old_source',bbox:[1,2,30,40]}]:[],references:[]};
    h.run("regions[2].role='exclude';regions[2].library_ref={component_id:'close_button',state:'normal'};currentPage='shop'");
    await h.run('refreshShared()');h.run('redraw()');
    const button=h.nodes.get('promoteSource'),dialog=h.nodes.get('promoteDialog');
    assert.equal(button.hidden,false);await button.onclick();
    assert.match(h.nodes.get('promoteInfo').textContent,/按新来源重新生成/);
    assert.equal(h.nodes.get('promoteDelete').hidden,!hasOldFrame);
    await dialog.close('keep');
    assert.deepEqual(h.requests.at(-1),{region_id:'region_003',key,delete_old:false,...hasOldFrame?{old_page:'home',old_id:'old_source'}:{}});
    assert.equal(h.context.location.href,'?page=shop&select=region_003');
    await h.clean();
  }
  {
    // Escape closes one layer at a time: the draft type, then the drawing tool, then the selection.
    const h=harness();h.gets['/api/library']={assets:[],marks:[],references:[]};
    h.run("setType('shared');setTool('draw')");
    h.key('Escape');assert.equal(h.json('draftType'),null);assert.equal(h.json('tool'),'draw');
    h.key('Escape');assert.equal(h.json('tool'),'select');assert.equal(h.json('selectedIds.size'),1);
    h.key('Escape');assert.equal(h.json('selectedIds.size'),0);
    // The help panel opens with ? and closes with Escape.
    h.key('?');assert.equal(h.nodes.get('helpPanel').hidden,false);h.key('Escape');assert.equal(h.nodes.get('helpPanel').hidden,true);
  }
  {
    // Zoom keeps the point under the cursor in place; fit centres the page.
    const h=harness();h.run('zoomTo(2,500,300)');
    assert.deepEqual(h.json('[view.s,view.ox,view.oy]'),[2,-500,-300]);assert.equal(h.nodes.get('zoomLabel').textContent,'200%');
    h.run('fitView();draw()');assert.equal(h.json('view.fit'),true);assert.ok(h.json('view.s')<1);
    h.run('selectOnly(2);zoomToSelection()');assert.ok(h.json('view.s')>2);
  }
  for(const id of ['save','imageFile','regionFile','applyName','apply','floatingPreview','sharedToggle','assetRefPanel'])assert.equal(elementIds.has(id),false);
  console.log('PASS: automatic saves, input debounce, edit undo/redo, atomic linked batches, one-step gestures, cancellation, empty state, 100-step cap, serialized/coalesced writes, undo while saving, conditional failure retry, unload guard, type control, keyboard, zoom and confirmation checklist. DOM/canvas mock; no user data accessed.');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
