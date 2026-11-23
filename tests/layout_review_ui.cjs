/* Exercise the real composition editor with controlled canvas, DOM, and network. */
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '../scripts/layout_review.html'), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const sample = {schema_version:1, coordinate_system:'top-left', pages:[
  {id:'home', size:[1000,600], source:'page.png', nodes:[
    {id:'first',asset:'button.png',bbox:[20,20,100,50]},
    {id:'second',asset:'button.png',bbox:[300,20,100,50]},
    {id:'label',type:'text',text:'购买\n金币',bbox:[20,120,200,80],font_size:24,color:'#ffffff',text_align:'center',vertical_align:'middle'},
  ]},
  {id:'shop',size:[1000,600],nodes:[{id:'buy',asset:'button.png',bbox:[50,50,100,50]}]},
]};
const settle = () => new Promise(resolve=>setImmediate(resolve));
async function harness() {
  const nodes = new Map(), timers = new Map(), events = new Map(), requests = [];
  let sequence=0, active=0, maximum=0;
  let respond=async payload=>({ok:true,json:async()=>({revision:String(requests.length),confirmed:!!payload.confirm})});
  const painted=[];
  const paint={fillRect(){},strokeRect(){},setTransform(){},save(){},restore(){},beginPath(){},arc(){},fill(){},moveTo(){},lineTo(){},stroke(){painted.push({kind:'stroke',color:this.strokeStyle});},rect(){},clip(){},translate(){},scale(){},
    drawImage(image,...coordinates){painted.push({kind:'image',source:image.src,coordinates,alpha:this.globalAlpha??1});},
    fillText(text,x,y){painted.push({kind:'text',text,x,y,color:this.fillStyle,font:this.font,align:this.textAlign});},
    strokeText(text,x,y){painted.push({kind:'text-stroke',text,x,y,color:this.strokeStyle,width:this.lineWidth});},
    measureText(text){return {width:[...text].length*10,actualBoundingBoxAscent:18,actualBoundingBoxDescent:5};},
    createPattern(){return {};}};
  const element=tag=>({tagName:tag,children:[],style:{},dataset:{},attrs:{},captures:new Set(),value:'0',checked:false,disabled:false,scrollTop:0,
    append(...children){this.children.push(...children);},replaceChildren(){this.children=[];},setAttribute(name,value){this.attrs[name]=String(value);},
    getContext:()=>paint,getBoundingClientRect:()=>({left:0,top:0,right:1000,bottom:600,width:1000,height:600}),
    setPointerCapture(id){this.captures.add(id);},hasPointerCapture(id){return this.captures.has(id);},
    releasePointerCapture(id){this.captures.delete(id);this.onlostpointercapture?.({pointerId:id});},focus(options){context.document.activeElement=this;this.focusOptions=options;},
    closest(){return ['INPUT','SELECT','TEXTAREA'].includes(this.tagName)?this:null;},addEventListener(){},
  });
  for(const match of html.matchAll(/<([a-z]+)[^>]*\bid="([^"]+)"/g))nodes.set(match[2],element(match[1].toUpperCase()));
  nodes.get('hierarchyPanel').parentElement=element('ASIDE');
  nodes.get('reference').value=html.match(/id="reference"[^>]*value="([^"]+)"/)[1];
  const context={structuredClone,console,crypto:require('node:crypto').webcrypto,
    document:{activeElement:null,getElementById:id=>nodes.get(id),createElement:element,addEventListener:(name,fn)=>events.set(name,fn)},
    window:{devicePixelRatio:1,addEventListener:(name,fn)=>events.set('window:'+name,fn)},ResizeObserver:class{observe(){}},
    Image:class{set src(value){this.path=value;this.onload();}get src(){return this.path;}},
    setTimeout(fn){const id=++sequence;timers.set(id,fn);return id;},clearTimeout:id=>timers.delete(id),
    fetch:async(url,options)=>{
      assert.equal(url,'/api/layout');
      if(!options)return {ok:true,json:async()=>({layout:structuredClone(sample),revision:'0',confirmed:false,asset_sizes:{'button.png':[100,50],'page.png':[1000,600]}})};
      const payload=JSON.parse(options.body);requests.push(payload);active++;maximum=Math.max(maximum,active);
      try{return await respond(payload);}finally{active--;}
    },
  };
  vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(__dirname,'../scripts/layout_model.js'),'utf8'),context);vm.runInContext(script,context);await settle();
  const run=code=>vm.runInContext(code,context), json=code=>JSON.parse(run(`JSON.stringify(${code})`));
  run("selectedId='first';view.s=1;view.x=0;view.y=0;view.fit=false;render();");
  assert.equal(nodes.get('snap').attrs['aria-pressed'],'true','alignment snapping defaults on');nodes.get('snap').onclick();
  return {run,json,nodes,requests,events,painted,network:fn=>{respond=fn;},maximum:()=>maximum,
    async tick(){const batch=[...timers.values()];timers.clear();await Promise.all(batch.map(fn=>fn()));},
    pointer:(x,y)=>({button:0,clientX:x,clientY:y,pointerId:1,preventDefault(){}}),
  };
}
async function sliceHarness(){
  const h=await harness(),preview=h.nodes.get('resourcePreview');
  h.run("activePanel='resources';selectedResource().slice={type:'9-slice',margins:[10,15,5,8]};confirmed=true;render()");
  preview.getBoundingClientRect=()=>({left:40,top:60,width:200,height:100});
  return {...h,preview,point:(x,y,guide)=>({...h.pointer(x,y),target:guide?h.nodes.get(guide):preview})};
}
async function main(){
  {
    const h=await harness(),canvas=h.nodes.get('canvas'),sidebar=h.nodes.get('hierarchyPanel').parentElement;
    sidebar.getBoundingClientRect=()=>({top:100,bottom:300});
    h.run(`
      page().nodes.push(
        {id:'root',name:'Root',type:'group',parent_id:null,anchor:[0,0],bbox:[0,0,1000,600]},
        {id:'middle',name:'Middle',type:'group',parent_id:'root',anchor:[0,0],bbox:[0,0,1000,600]});
      node().parent_id='middle';collapsed=new Set(['root','middle','second']);confirmed=true;render();
      const create=document.createElement;
      document.createElement=tag=>{const element=create(tag);if(tag==='div')element.getBoundingClientRect=()=>({top:720-$('hierarchyPanel').parentElement.scrollTop,bottom:760-$('hierarchyPanel').parentElement.scrollTop});return element;};
    `);
    const before=h.json('layout');
    assert.equal(h.nodes.get('layers').children.some(row=>row.dataset.id==='first'),false);
    canvas.onpointerdown(h.pointer(35,35));canvas.onpointerup({pointerId:1});
    assert.deepEqual(h.json('[...collapsed]'),['second'],'expand every ancestor, leave unrelated branches alone');
    assert.equal(sidebar.scrollTop,540,'center a selected row below the viewport');
    assert.equal(h.run('document.activeElement===canvas'),true,'canvas selection must keep canvas keyboard focus');
    sidebar.scrollTop=500;h.run("selectNode('first')");assert.equal(sidebar.scrollTop,540,'already-visible off-center rows also move to the middle');
    h.run("selectNode('first')");assert.equal(sidebar.scrollTop,540,'a centered selection stays centered');
    sidebar.scrollTop=800;h.run("selectNode('first')");assert.equal(sidebar.scrollTop,540,'center a row above the viewport');
    h.run('selectNode(null)');assert.equal(sidebar.scrollTop,540,'clearing selection does not scroll');
    h.run("selectNode('first',true)");
    assert.equal(h.run('document.activeElement.focusOptions.preventScroll'),true,'keyboard focus must not scroll the outer page');
    assert.equal(h.nodes.get('layers').children.find(row=>row.dataset.id==='first').children[1].attrs['aria-selected'],'true');
    h.run("collapsed.add('root');render()");
    assert.equal(h.nodes.get('layers').children.some(row=>row.dataset.id==='first'),false,'ordinary render preserves manual folding');
    h.run("selectNode('middle',true)");
    h.nodes.get('layers').children.find(row=>row.dataset.id==='middle').children[1].onkeydown({key:'ArrowLeft',preventDefault(){}});
    assert.equal(h.run("collapsed.has('middle')"),true,'keyboard can still collapse the selected branch');
    assert.deepEqual(h.json('layout'),before);assert.deepEqual(h.json('[undoStack.length,redoStack.length,confirmed]'),[0,0,true]);
    await h.tick();assert.equal(h.requests.length,0,'selection and scrolling do not save or invalidate confirmation');
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas'),sidebar=h.nodes.get('hierarchyPanel').parentElement;
    h.run(`const create=document.createElement;document.createElement=tag=>{const element=create(tag);if(tag==='div')element.getBoundingClientRect=()=>({top:700-$('hierarchyPanel').parentElement.scrollTop,bottom:740-$('hierarchyPanel').parentElement.scrollTop});return element;};`);
    h.nodes.get('resourcesTab').onclick();
    sidebar.getBoundingClientRect=()=>{throw new Error('hidden hierarchy must not attempt scrolling');};
    canvas.onpointerdown(h.pointer(35,135));canvas.onpointerup({pointerId:1});
    assert.equal(h.json('selectedId'),'label');assert.equal(h.json('activePanel'),'resources');
    assert.equal(sidebar.scrollTop,0);assert.equal(h.nodes.get('hierarchyPanel').hidden,true);
    sidebar.getBoundingClientRect=()=>({top:0,bottom:600});h.nodes.get('hierarchyTab').onclick();
    assert.equal(h.json('activePanel'),'hierarchy');assert.equal(sidebar.scrollTop,420,'switching back centers the current selection');
    assert.equal(h.nodes.get('layers').children.find(row=>row.dataset.id==='label').children[1].attrs['aria-selected'],'true');
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');
    canvas.onpointerdown(h.pointer(50,40));canvas.onpointermove(h.pointer(80,60));canvas.onpointerup(h.pointer(80,60));
    assert.deepEqual(h.json('node().bbox'),[50,40,100,50]);
    assert.deepEqual(h.json('page().nodes[1].bbox'),[300,20,100,50]);
    assert.equal(h.json('undoStack.length'),1);await h.tick();
    assert.deepEqual(h.requests[0].layout.pages[0].nodes[0].bbox,[50,40,100,50]);
    canvas.onpointerdown(h.pointer(150,90));canvas.onpointermove(h.pointer(170,100));canvas.onpointerup(h.pointer(170,100));
    assert.deepEqual(h.json('node().bbox'),[50,40,120,60]);
    h.run('history()');assert.deepEqual(h.json('node().bbox'),[50,40,100,50]);
    h.run('history(true)');assert.deepEqual(h.json('node().bbox'),[50,40,120,60]);
    h.run('reorder(1)');assert.equal(h.json('page().nodes[1].id'),'first');
    assert.deepEqual(h.json("model.resizeBox([10,10,100,50],'nw',20,10,true)"),[30,20,80,40]);
    h.nodes.get('lockRatio').checked=true;h.nodes.get('width').value='240';h.nodes.get('width').onchange();
    assert.deepEqual(h.json('node().bbox'),[50,40,240,120]);
    h.nodes.get('width').value='0';h.nodes.get('width').onchange();assert.equal(h.json('node().bbox[2]'),240);
    h.nodes.get('natural').onclick();assert.deepEqual(h.json('node().bbox'),[50,40,100,50]);
    h.events.get('keydown')({key:'ArrowRight',target:canvas,shiftKey:true,preventDefault(){}});
    assert.equal(h.json('node().bbox[0]'),60);await h.tick();
    await h.run('confirmLayout()');assert.equal(h.requests.at(-1).confirm,true);assert.equal(h.json('confirmed'),true);
    h.run('setBox([61,40,100,50])');assert.equal(h.json('confirmed'),false);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');
    h.run('setBox([30,20,100,50])');
    canvas.onpointerdown(h.pointer(60,35));canvas.onpointermove(h.pointer(80,55));
    await h.tick();assert.equal(h.requests.length,0,'never save half-finished drag');
    canvas.onpointercancel();await h.tick();
    assert.deepEqual(h.requests[0].layout.pages[0].nodes[0].bbox,[30,20,100,50]);
  }
  {
    const h=await harness();let release;
    h.network(()=>new Promise(resolve=>{release=resolve;}));
    h.run('setBox([21,20,100,50])');const saving=h.run('saveNow()');
    h.run('setBox([22,20,100,50])');
    h.network(async()=>({ok:true,json:async()=>({revision:'2'})}));
    release({ok:true,json:async()=>({revision:'1'})});await saving;
    assert.equal(h.requests.length,2);assert.equal(h.requests[1].revision,'1');
    assert.equal(h.requests[1].layout.pages[0].nodes[0].bbox[0],22);assert.equal(h.maximum(),1);
  }
  {
    const h=await harness();h.run('setBox([21,20,100,50])');
    h.network(async()=>({ok:false,json:async()=>({error:'conflict'})}));
    h.nodes.get('pageSelect').value='1';await h.nodes.get('pageSelect').onchange();
    assert.equal(h.json('pageIndex'),0);assert.equal(h.json('dirty'),true);
    assert.equal(h.nodes.get('error').textContent,'conflict');
    await h.run('confirmLayout()');assert.ok(h.requests.every(request=>!request.confirm));
    h.network(async()=>({ok:true,json:async()=>({revision:'2'})}));
    h.nodes.get('pageSelect').value='1';await h.nodes.get('pageSelect').onchange();
    assert.equal(h.json('pageIndex'),1);assert.equal(h.json('dirty'),false);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas'),before=h.json('layout');
    assert.equal(h.nodes.get('reference').value,'50');
    assert.equal(h.nodes.get('layers').children.length,3,'source never appears as an editable layer');
    for(const opacity of [0,50,100]){
      h.painted.length=0;h.nodes.get('reference').value=String(opacity);h.nodes.get('reference').oninput();
      const source=h.painted.filter(item=>item.kind==='image').at(-1);
      assert.equal(source.source,'/api/image?path=page.png');
      assert.equal(source.alpha,opacity/100,'source overlays the complete composition');
    }
    assert.deepEqual(h.json('layout'),before);assert.equal(h.json('dirty'),false,'comparison must not edit the layout');
    canvas.onpointerdown(h.pointer(50,40));canvas.onpointerup(h.pointer(50,40));
    assert.equal(h.json('selectedId'),'first','100% source must not intercept image selection');
    canvas.onpointerdown(h.pointer(800,500));canvas.onpointerup(h.pointer(800,500));
    assert.equal(h.json('selectedId'),null,'source-only area cannot be selected');
    canvas.onpointerdown(h.pointer(80,150));canvas.onpointermove(h.pointer(90,160));canvas.onpointerup(h.pointer(90,160));
    assert.equal(h.json('selectedId'),'label');assert.deepEqual(h.json('node().bbox'),[30,130,200,80]);
    assert.equal(h.nodes.get('textFields').hidden,false);assert.equal(h.nodes.get('natural').disabled,true);
    h.run('history()');assert.deepEqual(h.json('node().bbox'),[20,120,200,80]);
    h.nodes.get('text').value='<b>购买</b>\n200';h.nodes.get('text').onchange();
    h.run('history()');assert.equal(h.json('node().text'),'购买\n金币');h.run('history(true)');
    for(const [key,value] of Object.entries({font_size:'30',line_height:'38',font_family:'PingFang SC',color:'#ffcc00',stroke_width:'4',stroke_color:'#000080',font_weight:'bold',text_align:'right',vertical_align:'bottom'})){
      h.nodes.get(key).value=value;h.nodes.get(key).onchange();
    }
    h.nodes.get('font_size').value='0';h.nodes.get('font_size').onchange();assert.equal(h.json('node().font_size'),30);
    h.nodes.get('font_family').value='';h.nodes.get('font_family').onchange();assert.equal(h.json('node().font_family'),'PingFang SC');
    const geometry=h.json('node().bbox');
    h.events.get('keydown')({key:'ArrowRight',target:h.nodes.get('text'),preventDefault(){}});
    assert.deepEqual(h.json('node().bbox'),geometry,'typing in textarea must not move a layer');
    h.painted.length=0;h.run('draw()');
    const text=h.painted.filter(item=>item.kind==='text');
    assert.equal(text[0].text,'<b>购买</b>');assert.equal(text[0].color,'#ffcc00');
    assert.equal(text[0].align,'right');assert.match(text[0].font,/bold 30px/);
    const stroke=h.painted.find(item=>item.kind==='text-stroke');assert.equal(stroke.color,'#000080');assert.equal(stroke.width,4);
    h.nodes.get('stroke_width').value='-1';h.nodes.get('stroke_width').onchange();assert.equal(h.json('node().stroke_width'),4);
    h.nodes.get('stroke_width').value='0';h.nodes.get('stroke_width').onchange();h.painted.length=0;h.run('draw()');assert.ok(!h.painted.some(item=>item.kind==='text-stroke'));
    assert.deepEqual(h.json("wrapText('Buy gold now',80)"),['Buy gold','now']);
    assert.deepEqual(h.json("wrapText('金币金币金币',25)"),['金币','金币','金币']);
    assert.deepEqual(h.json("wrapText('A😀B',20)"),['A😀','B']);
    await h.tick();await h.run('confirmLayout()');
    assert.equal(h.requests.at(-1).layout.pages[0].nodes[2].text,'<b>购买</b>\n200');
    h.nodes.get('text').value='购买';h.nodes.get('text').onchange();assert.equal(h.json('confirmed'),false);
    h.nodes.get('pageSelect').value='1';await h.nodes.get('pageSelect').onchange();
    assert.equal(h.nodes.get('reference').disabled,true);assert.equal(h.nodes.get('textFields').hidden,true);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');
    assert.equal(h.json('layout.schema_version'),2);assert.equal(h.json('layout.resources.length'),1);
    const original=h.json('worldBox(node())');assert.equal(h.nodes.get('anchors').children.length,9);
    for(const preset of h.nodes.get('anchors').children){preset.onclick();assert.deepEqual(h.json('worldBox(node())'),original);}
    h.nodes.get('objectName').value='PurchaseButton';h.nodes.get('objectName').onchange();assert.equal(h.json('node().name'),'PurchaseButton');
    h.nodes.get('wrapGroup').onclick();const groupId=h.json('selectedId');assert.equal(h.json('node().type'),'group');
    assert.deepEqual(h.json("worldBox(page().nodes.find(item=>item.id==='first'))"),original);
    h.nodes.get('objectName').value='PurchaseGroup';h.nodes.get('objectName').onchange();
    const textBox=h.json("worldBox(page().nodes.find(item=>item.id==='label'))");
    h.run("selectNode('label')");h.nodes.get('parentSelect').value=groupId;h.nodes.get('parentSelect').onchange();
    assert.equal(h.json('node().parent_id'),groupId);assert.deepEqual(h.json('worldBox(node())'),textBox);
    h.run(`collapsed.add(${JSON.stringify(groupId)});render()`);
    assert.equal(h.nodes.get('layers').children.flatMap(row=>row.children).filter(item=>item.tabIndex===0).length,1,'collapsed selection keeps a keyboard entry point');
    h.run('collapsed.clear();render()');
    h.run(`selectNode(${JSON.stringify(groupId)})`);const before=h.json("worldBox(page().nodes.find(item=>item.id==='label'))");
    canvas.onpointerdown(h.pointer(45,35));assert.equal(h.nodes.get('inspector').disabled,true);
    canvas.onpointermove(h.pointer(65,55));canvas.onpointerup(h.pointer(65,55));assert.equal(h.nodes.get('inspector').disabled,false);
    assert.deepEqual(h.json("worldBox(page().nodes.find(item=>item.id==='label'))"),[before[0]+20,before[1]+20,...before.slice(2)]);
    const savedBounds=h.json("worldBox(page().nodes.find(item=>item.id==='label'))");
    h.nodes.get('dissolveGroup').onclick();assert.equal(h.json(`page().nodes.some(item=>item.id===${JSON.stringify(groupId)})`),false);
    assert.deepEqual(h.json("worldBox(page().nodes.find(item=>item.id==='label'))"),savedBounds);
    h.run('history()');assert.equal(h.json(`page().nodes.some(item=>item.id===${JSON.stringify(groupId)})`),true);
    h.run("selectNode('first')");h.nodes.get('editResource').onclick();assert.equal(h.nodes.get('resourcePanel').hidden,false);
    h.nodes.get('sliceType').value='9-slice';h.nodes.get('sliceType').onchange();
    for(const [id,value] of [['sliceLeft',10],['sliceRight',15],['sliceTop',5],['sliceBottom',8]]){h.nodes.get(id).value=String(value);h.nodes.get(id).onchange();}
    assert.deepEqual(h.json('layout.resources[0].slice'),{type:'9-slice',margins:[10,15,5,8]});
    h.nodes.get('sliceLeft').value='100';h.nodes.get('sliceLeft').onchange();assert.equal(h.json('layout.resources[0].slice.margins[0]'),10);
    h.nodes.get('resourceName').value='PrimaryButton';h.nodes.get('resourceName').onchange();
    h.painted.length=0;h.run('draw()');assert.equal(h.painted.filter(item=>item.kind==='image'&&item.source.includes('button.png')&&item.coordinates.length===8).length,18,'both instances render all nine patches');
    await h.tick();h.nodes.get('pageSelect').value='1';await h.nodes.get('pageSelect').onchange();
    const count=h.json('page().nodes.length');h.nodes.get('addReference').onclick();assert.equal(h.json('page().nodes.length'),count+1);
    assert.equal(h.json('node().name'),'PrimaryButton');assert.equal(h.json('nodeResource(node()).slice.type'),'9-slice');
    await h.tick();await h.run('confirmLayout()');const saved=h.requests.at(-1).layout;
    assert.equal(saved.schema_version,2);assert.deepEqual(saved.resources[0].slice.margins,[10,15,5,8]);
    assert.ok(saved.pages[0].nodes.some(item=>item.type==='group'&&item.name==='PurchaseGroup'));
    assert.equal(saved.pages[0].nodes.find(item=>item.id==='label').parent_id,groupId);
    h.nodes.get('removeNode').onclick();assert.equal(h.json('page().nodes.length'),count);h.run('history()');assert.equal(h.json('page().nodes.length'),count+1);
  }
  {
    const h=await sliceHarness(),before=h.json('layout.pages');
    for(const [guide,start,end,expected] of [
      ['guideLeft',[66,110],[86,110],[20,15,5,8]],
      ['guideRight',[210,110],[190,110],[20,25,5,8]],
      ['guideTop',[140,70],[140,80],[20,25,10,8]],
      ['guideBottom',[140,144],[140,134],[20,25,10,13]],
    ]){
      const count=h.json('undoStack.length');h.preview.onpointerdown(h.point(...start,guide));
      assert.equal(h.nodes.get('confirm').disabled,true);assert.equal(h.nodes.get('hierarchyTab').disabled,true);
      h.preview.onpointermove(h.point(...end));
      assert.deepEqual(h.json('selectedResource().slice.margins'),expected,'map rendered distances back to source pixels without handle-offset jumps');
      assert.deepEqual(['sliceLeft','sliceRight','sliceTop','sliceBottom'].map(id=>Number(h.nodes.get(id).value)),expected);
      h.preview.onpointerup(h.point(...end));assert.equal(h.preview.hasPointerCapture(1),false);
      assert.equal(h.json('undoStack.length'),count+1,'one gesture is one undo step, including lost-capture notification');
    }
    assert.equal(h.nodes.get('guideRight').attrs['aria-valuenow'],'75');assert.equal(h.nodes.get('guideRight').attrs['aria-valuetext'],'25 px 边距');
    assert.deepEqual(h.json('layout.pages'),before,'shared slicing must not change any instance transform');
    assert.equal(h.json('confirmed'),false);h.run('history()');assert.deepEqual(h.json('selectedResource().slice.margins'),[20,25,10,8]);h.run('history(true)');
    await h.tick();assert.equal(h.requests.length,1);assert.deepEqual(h.requests[0].layout.resources[0].slice.margins,[20,25,10,13]);
    assert.equal(h.requests[0].layout.pages[1].nodes[0].resource_id,h.requests[0].layout.resources[0].id,'cross-page instances keep using the edited resource');
  }
  for(const [start,end] of [[[80,80],[200,140]],[[200,140],[80,80]],[[80,140],[200,80]],[[200,80],[80,140]]]){
    const h=await sliceHarness();h.preview.onpointerdown(h.point(...start));
    h.preview.onpointermove({...h.point(...end),pointerId:2});assert.deepEqual(h.json('selectedResource().slice.margins'),[10,15,5,8]);
    h.preview.onpointermove(h.point(...end));h.preview.onpointerup({...h.point(...end),pointerId:2});
    h.nodes.get('canvas').onpointerup(h.point(...end));assert.equal(h.json('drag.kind'),'slice','other pointers and canvas events cannot finish the slice gesture');
    h.preview.onpointerup(h.point(...end));assert.deepEqual(h.json('selectedResource().slice.margins'),[20,20,10,10]);
    assert.equal(h.nodes.get('sliceCenter').style.left,'20%');assert.equal(h.nodes.get('sliceCenter').style.bottom,'20%');
    assert.equal(h.json('undoStack.length'),1);
  }
  {
    const h=await sliceHarness();h.preview.onpointerdown(h.point(100,100));h.preview.onpointerup(h.point(-100,-100));
    assert.deepEqual(h.json('selectedResource().slice.margins'),[0,70,0,30],'box selection clamps outside the source image');
    h.preview.onpointerdown(h.point(200,140));h.preview.onpointerup(h.point(200,60));
    assert.deepEqual(h.json('selectedResource().slice.margins'),[80,19,0,10],'a thin rectangle retains a one-pixel center');
    h.preview.onpointerdown(h.point(200,100,'guideLeft'));h.preview.onpointerup(h.point(1000,100));
    assert.equal(h.json('selectedResource().slice.margins[0]'),80,'opposing lines cannot cross');
    h.preview.onpointerdown(h.point(200,100,'guideLeft'));h.preview.onpointerup(h.point(-100,100));
    assert.equal(h.json('selectedResource().slice.margins[0]'),0,'guide dragging clamps to the source edge');
  }
  for(const cancel of ['Escape','pointercancel','lostpointercapture','blur']){
    const h=await sliceHarness();h.preview.onpointerdown(h.point(60,110,'guideLeft'));h.preview.onpointermove(h.point(100,110));
    h.preview.onpointercancel({...h.point(100,110),pointerId:2});assert.equal(h.json('drag.kind'),'slice');
    if(cancel==='Escape')h.events.get('keydown')({key:'Escape',target:h.preview,preventDefault(){}});
    else if(cancel==='blur')h.events.get('window:blur')();else h.preview['on'+cancel](h.point(100,110));
    assert.deepEqual(h.json('selectedResource().slice.margins'),[10,15,5,8]);assert.equal(h.json('undoStack.length'),0);
    assert.equal(h.json('confirmed'),true);assert.equal(h.json('drag'),null);assert.equal(h.preview.hasPointerCapture(1),false);
    await h.tick();assert.equal(h.requests.length,0,'cancelled gestures never save intermediate margins');
  }
  {
    const h=await sliceHarness();h.run("edit(()=>{selectedResource().name='Renamed'})");
    h.preview.onpointerdown(h.point(60,110,'guideLeft'));h.preview.onpointermove(h.point(100,110));
    await h.tick();assert.equal(h.requests.length,0,'an older pending save must wait for the slice gesture');
    h.preview.onpointercancel(h.point(100,110));await h.tick();assert.equal(h.requests[0].layout.resources[0].name,'Renamed');
    assert.deepEqual(h.requests[0].layout.resources[0].slice.margins,[10,15,5,8]);
  }
  {
    const h=await sliceHarness(),geometry=h.json('node().bbox');
    h.preview.onpointerdown(h.point(140,110));h.preview.onpointerup(h.point(140,110));
    assert.equal(h.json('undoStack.length'),0);assert.equal(h.json('confirmed'),true,'a click is not a new tiny center rectangle');
    const key=(id,value,shiftKey=false)=>h.nodes.get(id).onkeydown({key:value,shiftKey,preventDefault(){}});
    key('guideLeft','ArrowLeft');assert.equal(h.json('selectedResource().slice.margins[0]'),9);
    key('guideLeft','ArrowRight',true);assert.equal(h.json('selectedResource().slice.margins[0]'),19);
    key('guideRight','ArrowLeft');assert.equal(h.json('selectedResource().slice.margins[1]'),16);
    key('guideTop','ArrowDown');assert.equal(h.json('selectedResource().slice.margins[2]'),6);
    key('guideBottom','ArrowUp',true);assert.equal(h.json('selectedResource().slice.margins[3]'),18);
    key('guideLeft','End');assert.equal(h.json('selectedResource().slice.margins[0]'),83);
    key('guideRight','End');assert.equal(h.json('selectedResource().slice.margins[1]'),0);
    key('guideLeft','Home');assert.equal(h.json('selectedResource().slice.margins[0]'),0);
    h.nodes.get('sliceLeft').value='12';h.nodes.get('sliceLeft').onchange();assert.equal(h.nodes.get('guideLeft').style.left,'12%');
    h.events.get('keydown')({key:'z',ctrlKey:true,target:h.nodes.get('guideLeft'),preventDefault(){}});
    assert.equal(h.json('selectedResource().slice.margins[0]'),0);assert.deepEqual(h.json('node().bbox'),geometry);
    h.nodes.get('sliceType').value='full';h.nodes.get('sliceType').onchange();const before=h.json('layout');
    assert.equal(h.nodes.get('sliceCenter').hidden,true);assert.equal(h.nodes.get('guideLeft').hidden,true);
    h.preview.onpointerdown(h.point(60,110,'guideLeft'));key('guideLeft','ArrowRight');assert.equal(h.json('drag'),null);assert.deepEqual(h.json('layout'),before);
  }
  {
    const h=await sliceHarness();h.preview.onpointerdown(h.point(140,110));h.preview.onpointermove(h.point(220,145));h.preview.onpointerup(h.point(140,110));
    assert.deepEqual(h.json('selectedResource().slice.margins'),[50,49,25,24],'returning to the start after dragging must not keep a stale rectangle');
    assert.equal(h.json('undoStack.length'),1);h.run('history()');assert.deepEqual(h.json('selectedResource().slice.margins'),[10,15,5,8]);
  }
  for(const [dx,dy,expected] of [[20,0,[10,15,120,60]],[0,-20,[10,15,120,60]],[-20,0,[30,25,80,40]],[0,20,[30,25,80,40]]]){
    const h=await harness(),canvas=h.nodes.get('canvas'),resources=h.json('layout.resources');
    h.run('view.s=2;view.x=30;view.y=40;confirmed=true;draw()');
    canvas.getBoundingClientRect=()=>({left:13,top:17,width:1000,height:600});
    const point=(x,y)=>h.pointer(13+30+x*2,17+40+y*2);
    canvas.onpointermove(point(70,45));assert.equal(canvas.style.cursor,'nesw-resize');
    canvas.onpointerdown(point(70,45));assert.equal(h.json('drag.edge'),'center');
    canvas.onpointermove({...point(70+dx,45+dy),pointerId:2});assert.deepEqual(h.json('node().bbox'),[20,20,100,50]);
    canvas.onpointermove(point(70+dx,45+dy));assert.deepEqual(h.json('node().bbox'),expected);
    assert.equal(h.nodes.get('lockRatio').checked,false,'the center always scales proportionally');
    canvas.onpointerup(point(70+dx,45+dy));assert.equal(h.json('undoStack.length'),1);
    assert.equal(h.json('confirmed'),false);assert.equal(canvas.hasPointerCapture(1),false);
    assert.deepEqual(h.json('layout.resources'),resources,'resizing an instance must not edit shared slices');
    assert.deepEqual(h.json('page().nodes[1].bbox'),[300,20,100,50]);
    await h.tick();assert.deepEqual(h.requests[0].layout.pages[0].nodes[0].bbox,expected);
    h.run('history()');assert.deepEqual(h.json('node().bbox'),[20,20,100,50]);h.run('history(true)');assert.deepEqual(h.json('node().bbox'),expected);
  }
  for(const cancel of ['Escape','pointercancel','blur']){
    const h=await harness(),canvas=h.nodes.get('canvas'),before=h.json('layout');
    h.run('confirmed=true');canvas.onpointerdown(h.pointer(74,48));canvas.onpointermove(h.pointer(94,48));
    assert.deepEqual(h.json('node().bbox'),[10,15,120,60],'grabbing off-center does not jump');
    if(cancel==='Escape')h.events.get('keydown')({key:'Escape',target:canvas,preventDefault(){}});
    else if(cancel==='blur')h.events.get('window:blur')();else canvas.onpointercancel(h.pointer(94,48));
    assert.deepEqual(h.json('layout'),before);assert.equal(h.json('undoStack.length'),0);assert.equal(h.json('confirmed'),true);
    await h.tick();assert.equal(h.requests.length,0);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');
    canvas.onpointerdown(h.pointer(70,45));canvas.onpointerup(h.pointer(70,45));assert.equal(h.json('undoStack.length'),0);
    assert.deepEqual(h.json("model.resizeBox([10,10,100,50],'center',-10000,10000)"),[59,34.5,2,1]);
    assert.deepEqual(h.json("model.resizeBox([10,10,1,1],'center',-10000,10000)"),[10,10,1,1]);
    h.run('setBox([10,10,2,1])');assert.equal(h.json('handleAt(11,10.5)'),'center','tiny nodes keep an accessible center handle');
    h.run('pan=true');canvas.onpointerdown(h.pointer(11,10.5));assert.equal(h.json('drag.kind'),'pan');canvas.onpointerup(h.pointer(11,10.5));
    assert.match(html,/id="editResource">选中公共资源<\/button>/);h.nodes.get('editResource').onclick();
    assert.equal(h.json('activePanel'),'resources');assert.equal(h.json('selectedResourceId'),h.json('node().resource_id'));
  }
  for(const type of ['image','text','group']){
    const h=await harness(),canvas=h.nodes.get('canvas');
    if(type==='text')h.run("selectNode('label')");else if(type==='group')h.nodes.get('wrapGroup').onclick();
    h.run('const target=node();model.wrapGroup(page(),target);model.setAnchor(page(),target,[1,.5]);render()');
    const before=h.json('worldBox(node())'),parent=h.json('node().parent_id'),resource=h.json('layout.resources');
    const [x,y,w,height]=before,cx=x+w/2,cy=y+height/2;
    canvas.onpointerdown(h.pointer(cx,cy));canvas.onpointermove(h.pointer(cx+Math.max(w,height)/5,cy));canvas.onpointerup(h.pointer(cx+Math.max(w,height)/5,cy));
    const after=h.json('worldBox(node())');
    assert.deepEqual(after.slice(2),[Math.round(w*1.2),Math.round(height*1.2)]);
    assert.equal(after[0]+after[2]/2,cx);assert.equal(after[1]+after[3]/2,cy);
    assert.equal(h.json('node().parent_id'),parent);assert.deepEqual(h.json('node().anchor'),[1,.5]);assert.deepEqual(h.json('layout.resources'),resource);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas'),toggle=h.nodes.get('snap'),resources=h.json('layout.resources');
    toggle.onclick();h.run('confirmed=true');canvas.onpointerdown(h.pointer(40,35));canvas.onpointermove(h.pointer(317,39));
    assert.deepEqual(h.json('node().bbox'),[300,20,100,50]);assert.equal(h.json('drag.guides.length'),2);
    assert.ok(h.painted.some(item=>item.kind==='stroke'&&item.color==='#bc6cff'),'draw visible purple alignment guides');
    await h.tick();assert.equal(h.requests.length,0,'snapping does not save an unfinished drag');
    h.events.get('keydown')({key:'Alt',target:canvas,preventDefault(){}});
    assert.deepEqual(h.json('node().bbox'),[297,24,100,50]);assert.equal(h.json('drag.guides.length'),0);
    h.events.get('keyup')({key:'Alt'});assert.deepEqual(h.json('node().bbox'),[300,20,100,50],'releasing Alt re-snaps without moving the pointer');
    toggle.onclick();assert.equal(toggle.attrs['aria-pressed'],'false');assert.deepEqual(h.json('node().bbox'),[297,24,100,50]);
    toggle.onclick();assert.equal(toggle.attrs['aria-pressed'],'true');assert.deepEqual(h.json('node().bbox'),[300,20,100,50]);
    h.painted.length=0;canvas.onpointerup(h.pointer(317,39));assert.equal(h.json('drag'),null);
    assert.ok(!h.painted.some(item=>item.kind==='stroke'&&item.color==='#bc6cff'),'release clears guide painting');
    assert.equal(h.json('undoStack.length'),1);assert.equal(h.json('confirmed'),false);
    await h.tick();assert.deepEqual(h.requests[0].layout.pages[0].nodes[0].bbox,[300,20,100,50]);
    assert.ok(!JSON.stringify(h.requests[0].layout).includes('guides'));assert.deepEqual(h.json('layout.resources'),resources);
    h.run('history()');assert.deepEqual(h.json('node().bbox'),[20,20,100,50]);h.run('history(true)');assert.deepEqual(h.json('node().bbox'),[300,20,100,50]);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');h.nodes.get('snap').onclick();
    h.run('view.s=2;view.x=30;view.y=40;draw()');canvas.getBoundingClientRect=()=>({left:13,top:17,width:1000,height:600});
    const point=(x,y)=>h.pointer(43+x*2,57+y*2);
    canvas.onpointerdown(point(40,35));canvas.onpointermove(point(315,40));
    assert.deepEqual(h.json('node().bbox'),[295,25,100,50],'ten screen pixels are outside the six-pixel threshold');
    canvas.onpointermove(point(317,38));assert.deepEqual(h.json('node().bbox'),[300,20,100,50],'six screen pixels snap at 200% zoom');
    canvas.onpointermove({...point(317,38),altKey:true});assert.deepEqual(h.json('node().bbox'),[297,23,100,50]);
    canvas.onpointercancel({pointerId:1});assert.deepEqual(h.json('node().bbox'),[20,20,100,50]);
  }
  for(const [edge,start,end,expected] of [['e',[120,45],[217,45],[20,20,200,50]],['s',[70,70],[70,117],[20,20,100,100]],['se',[120,70],[217,117],[20,20,200,100]]]){
    const h=await harness(),canvas=h.nodes.get('canvas');h.nodes.get('snap').onclick();h.run('page().nodes[1].bbox=[20,120,200,50];draw()');
    canvas.onpointerdown(h.pointer(...start));assert.equal(h.json('drag.edge'),edge);canvas.onpointermove(h.pointer(...end));
    assert.deepEqual(h.json('node().bbox'),expected,'resize against the vertically stacked reference');
    canvas.onpointerup(h.pointer(...end));assert.equal(h.json('undoStack.length'),1);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');h.nodes.get('snap').onclick();
    h.run("page().nodes.push({id:'group',name:'Group',type:'group',parent_id:null,anchor:[0,0],bbox:[100,100,500,400]});node().parent_id='group';node().anchor=[.5,.5];node().bbox=[0,0,100,50];page().nodes[1].parent_id='group';page().nodes[1].bbox=[150,100,100,50];render()");
    canvas.onpointerdown(h.pointer(315,290));canvas.onpointermove(h.pointer(268,218));
    assert.deepEqual(h.json('worldBox(node())'),[250,200,100,50]);assert.deepEqual(h.json('node().bbox'),[-50,-75,100,50]);
    canvas.onpointerup({pointerId:1});assert.deepEqual(h.json('node().anchor'),[.5,.5]);await h.tick();
    assert.deepEqual(h.requests[0].layout.pages[0].nodes[0].bbox,[-50,-75,100,50],'save snapped geometry in parent-local anchor coordinates');
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');h.nodes.get('snap').onclick();h.run('page().nodes[1].bbox=[10,150,120,50];draw()');
    canvas.onpointerdown(h.pointer(70,45));canvas.onpointermove(h.pointer(88,45));
    assert.deepEqual(h.json('node().bbox'),[10,15,120,60],'center snapping preserves both ratio and center');
    canvas.onpointerup({pointerId:1});h.run('history()');
    h.nodes.get('lockRatio').checked=true;canvas.onpointerdown(h.pointer(120,70));canvas.onpointermove(h.pointer(129,75));
    assert.deepEqual(h.json('node().bbox'),[20,20,110,55],'ratio-locked corner snapping preserves the opposite corner');
    canvas.onpointerup({pointerId:1});
  }
  for(const cancel of ['Escape','pointercancel','blur']){
    const h=await harness(),canvas=h.nodes.get('canvas'),before=h.json('layout');h.nodes.get('snap').onclick();h.run('confirmed=true');
    canvas.onpointerdown(h.pointer(40,35));canvas.onpointermove(h.pointer(317,39));assert.equal(h.json('drag.guides.length'),2);
    h.painted.length=0;
    if(cancel==='Escape')h.events.get('keydown')({key:'Escape',target:canvas,preventDefault(){}});
    else if(cancel==='blur')h.events.get('window:blur')();else canvas['on'+cancel]({pointerId:1});
    assert.deepEqual(h.json('layout'),before);assert.deepEqual(h.json('[drag,undoStack.length,confirmed]'),[null,0,true]);
    assert.ok(!h.painted.some(item=>item.kind==='stroke'&&item.color==='#bc6cff'));await h.tick();assert.equal(h.requests.length,0);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas');h.nodes.get('snap').onclick();
    canvas.onpointerdown(h.pointer(40,35));canvas.onpointermove(h.pointer(317,39));h.painted.length=0;canvas.onlostpointercapture({pointerId:1});
    assert.deepEqual(h.json('node().bbox'),[300,20,100,50]);assert.deepEqual(h.json('[drag,undoStack.length]'),[null,1],'lost capture retains the existing commit behavior');
    assert.ok(!h.painted.some(item=>item.kind==='stroke'&&item.color==='#bc6cff'));await h.tick();assert.equal(h.requests.length,1);
  }
  {
    const h=await harness(),canvas=h.nodes.get('canvas'),before=h.json('layout');h.nodes.get('snap').onclick();h.nodes.get('pan').onclick();
    canvas.onpointerdown(h.pointer(800,500));canvas.onpointermove(h.pointer(817,509));assert.deepEqual(h.json('drag.guides'),[]);
    canvas.onpointerup({pointerId:1});assert.deepEqual(h.json('layout'),before);assert.equal(h.json('undoStack.length'),0);
    h.run('ready=false;status()');assert.equal(h.nodes.get('snap').disabled,true);
  }
  {
    const h=await harness(),paint=h.nodes.get('canvas').getContext('2d');h.painted.length=0;
    paint.measureText=text=>({width:20,actualBoundingBoxAscent:text==='国Mg'?10:36,actualBoundingBoxDescent:4});
    h.run("drawText({text:'5',font_size:40,line_height:44,vertical_align:'middle'},[0,0,100,60])");
    assert.equal(h.painted.find(item=>item.kind==='text').y,46,'center actual glyph bounds so rounded numerals are not clipped');
  }
  console.log('PASS: composition editing, centered hierarchy, history, saves, text, anchors, shared nine-slice, center scaling, snapping, screen-space tolerance, Alt bypass, fixed resize edges, nested coordinates and cancellation');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
