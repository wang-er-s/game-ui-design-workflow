'use strict';
const assert=require('node:assert/strict');
const model=require('../scripts/layout_model.js');
const legacy={schema_version:1,coordinate_system:'top-left',pages:[{id:'home',size:[1000,600],nodes:[
  {id:'button',name:'BuyButton',asset:'button.png',bbox:[101,75,101,51]},
  {id:'label',type:'text',text:'购买',bbox:[110,80,80,30]},
]},{id:'shop',size:[1000,600],nodes:[{id:'another',asset:'button.png',bbox:[20,30,100,50]}]}]};
const snapshot=structuredClone(legacy),layout=model.upgrade(legacy),page=layout.pages[0];
assert.deepEqual(legacy,snapshot,'upgrade must not mutate its input');
assert.equal(layout.schema_version,2);assert.equal(layout.resources.length,1);
assert.equal(page.nodes[0].resource_id,layout.pages[1].nodes[0].resource_id);
assert.equal(page.nodes[1].text,'购买');assert.equal(page.nodes[0].name,'BuyButton');
assert.ok(!('asset' in page.nodes[0]));assert.deepEqual(model.upgrade(layout),layout);
for(const node of page.nodes){
  const world=model.worldBoxes(page).get(node.id);
  for(const x of [0,.5,1])for(const y of [0,.5,1]){
    model.setAnchor(page,node,[x,y]);assert.deepEqual(model.worldBoxes(page).get(node.id),world,'anchor presets keep world bounds');
    assert.deepEqual(model.localBox(page,node,world),node.bbox);
  }
}
const button=page.nodes[0],label=page.nodes[1],buttonWorld=model.worldBoxes(page).get(button.id);
const group=model.wrapGroup(page,button);assert.equal(button.parent_id,group.id);
assert.deepEqual(model.worldBoxes(page).get(button.id),buttonWorld);
const labelWorld=model.worldBoxes(page).get(label.id);model.reparent(page,label,button.id);
assert.deepEqual(model.worldBoxes(page).get(label.id),labelWorld,'text may be a child of an image');
assert.throws(()=>model.reparent(page,group,label.id),/子节点/);
assert.throws(()=>model.reparent(page,group,'absent'),/不存在/);
assert.equal(group.parent_id,null);
const before=model.worldBoxes(page);group.bbox[0]+=25;group.bbox[1]-=10;
for(const node of [group,button,label]){
  const [x,y,w,h]=before.get(node.id);assert.deepEqual(model.worldBoxes(page).get(node.id),[x+25,y-10,w,h]);
}
model.setAnchor(page,button,[.5,.5]);const beforeResize=model.worldBoxes(page);
group.bbox[2]+=100;group.bbox[3]+=80;
assert.deepEqual(model.worldBoxes(page).get(button.id),[beforeResize.get(button.id)[0]+50,beforeResize.get(button.id)[1]+40,...button.bbox.slice(2)],'parent resize applies the fixed child anchor');
const dissolveBounds=model.worldBoxes(page);model.dissolve(page,group);
assert.ok(!page.nodes.includes(group));assert.equal(button.parent_id,null);assert.equal(label.parent_id,button.id);
assert.deepEqual(model.worldBoxes(page).get(button.id),dissolveBounds.get(button.id));
assert.deepEqual(model.worldBoxes(page).get(label.id),dissolveBounds.get(label.id));
model.reparent(page,label,null);assert.deepEqual(model.worldBoxes(page).get(label.id),dissolveBounds.get(label.id));
const empty=model.createNode(page,'group');assert.equal(model.kind(empty),'group');assert.ok(!('asset' in empty));
const text=model.createNode(page,'text',empty.id);assert.equal(text.parent_id,empty.id);assert.equal(text.text,'文字');
const reference=model.addReference(layout,page,layout.resources[0].id,empty.id,{'button.png':[100,50]});
assert.equal(reference.resource_id,button.resource_id);assert.deepEqual(reference.bbox,[20,20,100,50]);
const siblings=model.children(page,empty.id);model.reorder(page,text,1);assert.deepEqual(model.children(page,empty.id),siblings.reverse());
const first=model.children(page,null)[0];const order=page.nodes.map(node=>node.id);model.reorder(page,first,-1);assert.deepEqual(page.nodes.map(node=>node.id),order);
const fixed=model.slicePatches([100,60],[200,120],[10,20,5,15]);
assert.equal(fixed.length,9);assert.deepEqual(fixed[0],[0,0,10,5,0,0,10,5]);
assert.deepEqual(fixed[4],[10,5,70,40,10,5,170,100]);assert.deepEqual(fixed[8],[80,45,20,15,180,105,20,15]);
for(const target of [[15,8],[1,1],[100,60],[1000,600]]){
  const patches=model.slicePatches([100,60],target,[10,20,5,15]);let area=0;
  for(const [sx,sy,sw,sh,x,y,w,h] of patches){assert.ok(sx>=0&&sy>=0&&sx+sw<=100&&sy+sh<=60);assert.ok(x>=0&&y>=0&&x+w<=target[0]+1e-9&&y+h<=target[1]+1e-9);area+=w*h;}
  assert.ok(Math.abs(area-target[0]*target[1])<1e-6,'nine-slice patches cover small and large targets without gaps');
}
assert.deepEqual(model.slicePatches([100,60],[200,120],[0,0,0,0]),[[0,0,100,60,0,0,200,120]]);
{
  const scene={size:[1000,600],nodes:[
    {id:'parent',parent_id:null,anchor:[0,0],bbox:[100,100,500,400]},
    {id:'chosen',parent_id:'parent',anchor:[.5,.5],bbox:[0,0,100,50]},
    {id:'sibling',parent_id:'parent',anchor:[0,0],bbox:[20,30,40,20]},
    {id:'child',parent_id:'chosen',anchor:[0,0],bbox:[5,5,10,10]},
    {id:'other-group',parent_id:null,anchor:[0,0],bbox:[800,100,100,100]},
    {id:'other-child',parent_id:'other-group',anchor:[0,0],bbox:[1,1,20,20]},
  ]};
  assert.deepEqual(model.snapTargets(scene,scene.nodes[1]),[[120,130,40,20],[100,100,500,400],[0,0,1000,600]],'only siblings, parent and page contribute world-space alignment targets');
  assert.deepEqual(model.snapTargets(scene,scene.nodes[0]),[[800,100,100,100],[0,0,1000,600]],'moving a group never snaps to its descendants');
}
{
  const original=[100,200,100,50],box=[197,117,100,50],targets=[[100,40,200,80]],before=structuredClone([original,box,targets]);
  const result=model.snapBox(original,box,'move',targets,6);
  assert.deepEqual(result.box,[200,120,100,50]);
  assert.deepEqual(result.guides,[{axis:0,value:200,from:40,to:170},{axis:1,value:120,from:100,to:300}]);
  assert.deepEqual([original,box,targets],before,'snapping leaves input geometry untouched');
  assert.deepEqual(model.snapBox(original,[140,165,100,50],'move',targets,6),{box:[140,165,100,50],guides:[]});
  assert.deepEqual(model.snapBox(original,[191,111,100,50],'move',targets,6/.5).box,[200,120,100,50]);
  assert.deepEqual(model.snapBox(original,[191,111,100,50],'move',targets,6/2).box,[191,111,100,50],'threshold is converted from screen pixels');
}
for(const edge of ['nw','n','ne','e','se','s','sw','w']){
  const original=[200,200,100,50];let dx=0,dy=0;
  if(edge.includes('w'))dx=-23;else if(edge.includes('e'))dx=23;
  if(edge.includes('n'))dy=-13;else if(edge.includes('s'))dy=13;
  const box=model.resizeBox(original,edge,dx,dy),result=model.snapBox(original,box,edge,[[180,190,140,70]],6);
  const expected=[...original];
  if(edge.includes('w')){expected[0]=180;expected[2]=120;}else if(edge.includes('e'))expected[2]=120;
  if(edge.includes('n')){expected[1]=190;expected[3]=60;}else if(edge.includes('s'))expected[3]=60;
  assert.deepEqual(result.box,expected,edge+' preserves the opposite edges while snapping active edges');
  assert.equal(result.guides.length,edge.length===2?2:1);
  const locked=model.snapBox(original,model.resizeBox(original,edge,dx,dy,true),edge,[[180,190,140,70]],6,true).box;
  assert.ok(Math.abs(locked[2]/locked[3]-2)<1e-9,edge+' keeps the original aspect ratio');
  assert.equal(edge.includes('w')?locked[0]+locked[2]:locked[0],edge.includes('w')?300:200);
  assert.equal(edge.includes('n')?locked[1]+locked[3]:locked[1],edge.includes('n')?250:200);
}
{
  const original=[100,100,100,50],box=model.resizeBox(original,'center',18,0);
  const result=model.snapBox(original,box,'center',[[90,-200,120,10]],6);
  assert.deepEqual(result.box,[90,95,120,60]);
  assert.equal(result.box[0]+result.box[2]/2,150);assert.equal(result.box[1]+result.box[3]/2,125);
  assert.equal(result.box[2]/result.box[3],2);assert.equal(result.guides.length,1);
  const corner=model.snapBox([200,200,100,50],[200,200,117,59],'se',[[320,260,40,30]],6,true);
  assert.deepEqual(corner.box,[200,200,120,60]);assert.equal(corner.guides.length,2,'compatible proportional matches show both guides');
  const conflict=model.snapBox([200,200,100,50],[200,200,117,59],'se',[[320,258,40,30]],6,true);
  assert.deepEqual(conflict.box,[200,200,116,58],'incompatible targets use the nearest line without distortion');
  assert.equal(conflict.guides.length,1);
  const narrow=[0,0,2,1000];
  assert.deepEqual(model.snapBox(narrow,narrow,'e',[[3,2000,10,20]],6,true),{box:narrow,guides:[]},'a short edge must not cause a large proportional jump');
  assert.deepEqual(model.snapBox([0,0,10,10],[9,0,1,10],'w',[[10,50,10,10]],6),{box:[9,0,1,10],guides:[]},'snapping cannot collapse or invert a box');
}
assert.throws(
  ()=>model.upgrade({schema_version:3,screen_id:'home',canvas:{width:100,height:100},layers:[]}),
  /rebuilt_preview\.html for v3/,
  'upgrade() must fail cleanly with clear error on v3 layouts instead of crashing on data.pages'
);
console.log('PASS: layout migration, hierarchy, anchors, parenting, shared resources, nine-slice, alignment targets, move/resize snapping, fixed edges, aspect ratios and centered scaling');
