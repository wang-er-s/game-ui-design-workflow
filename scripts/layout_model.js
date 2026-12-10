/* Shared geometry and editing operations for the composition editor. */
'use strict';
const LayoutModel=(()=>{
  const kind=node=>node.type||'image';
  const children=(page,parent=null)=>page.nodes.filter(node=>(node.parent_id??null)===parent);
  const resource=(layout,node)=>layout.resources.find(item=>item.id===node.resource_id);
  function upgrade(input){
    const data=structuredClone(input);delete data.confirmation;
    if(data.schema_version===3)throw new Error('layout_model.js only supports interactive schema_version 1/2 editing; use rebuilt_preview.html for v3');
    if(data.schema_version===2)return data;
    data.schema_version=2;data.resources=[];
    const assets=new Map();
    for(const page of data.pages)for(const node of page.nodes){
      node.type=kind(node);node.name=node.name||node.id;node.parent_id=null;node.anchor=[0,0];
      if(node.type==='image'){
        if(!assets.has(node.asset)){
          const id='resource-'+(assets.size+1);assets.set(node.asset,id);
          data.resources.push({id,name:node.asset.split('/').pop().replace(/\.png$/i,''),asset:node.asset,slice:{type:'full',margins:[0,0,0,0]}});
        }
        node.resource_id=assets.get(node.asset);delete node.asset;
      }
    }
    return data;
  }
  function tree(page,reverse=false){
    const output=[];
    function visit(parent,depth){
      const siblings=children(page,parent);if(reverse)siblings.reverse();
      for(const node of siblings){output.push({node,depth});visit(node.id,depth+1);}
    }
    visit(null,0);return output;
  }
  function descendants(page,id){
    const ids=new Set([id]),queue=[id];
    while(queue.length)for(const child of children(page,queue.pop())){if(!ids.has(child.id)){ids.add(child.id);queue.push(child.id);}}
    return ids;
  }
  function worldBoxes(page){
    const boxes=new Map();
    for(const {node} of tree(page)){
      const parent=node.parent_id?boxes.get(node.parent_id):[0,0,...page.size];
      const [x,y,w,h]=node.bbox,[ax,ay]=node.anchor;
      boxes.set(node.id,[parent[0]+parent[2]*ax+x-w*ax,parent[1]+parent[3]*ay+y-h*ay,w,h]);
    }
    return boxes;
  }
  function localBox(page,node,world){
    const parent=node.parent_id?worldBoxes(page).get(node.parent_id):[0,0,...page.size];
    const [x,y,w,h]=world,[ax,ay]=node.anchor;
    return [x-parent[0]-parent[2]*ax+w*ax,y-parent[1]-parent[3]*ay+h*ay,w,h];
  }
  function setAnchor(page,node,anchor){
    const world=worldBoxes(page).get(node.id);node.anchor=[...anchor];node.bbox=localBox(page,node,world);
  }
  function reparent(page,node,parentId){
    if(parentId!==null&&!page.nodes.some(item=>item.id===parentId))throw new Error('父节点不存在。');
    if(descendants(page,node.id).has(parentId))throw new Error('不能把节点放入自身或子节点。');
    const world=worldBoxes(page).get(node.id);node.parent_id=parentId;node.bbox=localBox(page,node,world);
  }
  function newId(page){
    let id;do{id='node-'+globalThis.crypto.randomUUID();}while(page.nodes.some(node=>node.id===id));return id;
  }
  function createNode(page,type,parentId=null){
    const node={id:newId(page),name:type==='group'?'EmptyGroup':'Text',type,parent_id:parentId,anchor:[0,0],bbox:[20,20,300,150]};
    if(type==='text')Object.assign(node,{text:'文字',font_family:'sans-serif',font_size:24,line_height:29,color:'#ffffff',font_weight:'normal',text_align:'left',vertical_align:'top',bbox:[20,20,200,60]});
    page.nodes.push(node);return node;
  }
  function wrapGroup(page,node){
    const world=worldBoxes(page).get(node.id),index=page.nodes.indexOf(node);
    const group=createNode(page,'group',node.parent_id);group.name=node.name+'Group';
    group.bbox=localBox(page,group,world);page.nodes.pop();page.nodes.splice(index,0,group);reparent(page,node,group.id);return group;
  }
  function dissolve(page,node){
    if(node.type!=='group')throw new Error('只能解散空分组。');
    const childrenToMove=children(page,node.id),boxes=worldBoxes(page);
    const order=tree(page).map(entry=>entry.node),index=order.indexOf(node);
    for(const child of childrenToMove){child.parent_id=node.parent_id;child.bbox=localBox(page,child,boxes.get(child.id));}
    const moving=new Set();for(const child of childrenToMove)for(const id of descendants(page,child.id))moving.add(id);
    const branches=order.filter(item=>moving.has(item.id));
    const remainder=order.filter(item=>item!==node&&!moving.has(item.id));
    remainder.splice(Math.min(index,remainder.length),0,...branches);page.nodes=remainder;
  }
  function reorder(page,node,direction){
    const siblings=children(page,node.parent_id),index=siblings.indexOf(node),other=siblings[index+direction];
    if(!other)return;const a=page.nodes.indexOf(node),b=page.nodes.indexOf(other);[page.nodes[a],page.nodes[b]]=[other,node];
  }
  function addReference(layout,page,resourceId,parentId=null,sizes={}){
    const asset=layout.resources.find(item=>item.id===resourceId);if(!asset)throw new Error('公共资源不存在。');
    const node={id:newId(page),name:asset.name,type:'image',parent_id:parentId,anchor:[0,0],bbox:[20,20,...sizes[asset.asset]],resource_id:resourceId};
    page.nodes.push(node);return node;
  }
  function resizeBox(box,edge,dx,dy,ratio=false){
    const [x,y,w,h]=box;
    if(edge==='center'){
      const scale=Math.max(1/w,1/h,1+(dx-dy)/Math.max(w,h)),nw=Math.round(w*scale),nh=Math.round(h*scale);
      return [x+(w-nw)/2,y+(h-nh)/2,nw,nh];
    }
    let nw=w,nh=h;
    if(edge.includes('e'))nw+=dx;else if(edge.includes('w'))nw-=dx;
    if(edge.includes('s'))nh+=dy;else if(edge.includes('n'))nh-=dy;
    nw=Math.max(1,nw);nh=Math.max(1,nh);
    if(ratio){if(edge==='n'||edge==='s')nw=nh*w/h;else nh=nw*h/w;}
    nw=Math.max(1,Math.round(nw));nh=Math.max(1,Math.round(nh));
    return [edge.includes('w')?x+w-nw:x,edge.includes('n')?y+h-nh:y,nw,nh];
  }
  function snapTargets(page,node){
    const boxes=worldBoxes(page),targets=children(page,node.parent_id).filter(item=>item.id!==node.id).map(item=>boxes.get(item.id));
    if(node.parent_id)targets.push(boxes.get(node.parent_id));
    targets.push([0,0,...page.size]);return targets;
  }
  function alignedBox(original,box,edge,{axis,fraction,value},proportional){
    let next=[...box];const delta=value-box[axis]-box[axis+2]*fraction;
    if(proportional){
      const pivot=[0,0];
      if(edge==='center')pivot.fill(.5);
      else{if(edge.includes('w'))pivot[0]=1;if(edge.includes('n'))pivot[1]=1;}
      if(fraction===pivot[axis])return null;
      const dimensions=original.slice(2);
      dimensions[axis]=(value-original[axis]-original[axis+2]*pivot[axis])/(fraction-pivot[axis]);
      dimensions[1-axis]=dimensions[axis]*original[3-axis]/original[axis+2];
      next=[original[0]+(original[2]-dimensions[0])*pivot[0],original[1]+(original[3]-dimensions[1])*pivot[1],...dimensions];
    }else if(edge==='move')next[axis]+=delta;
    else if(fraction===0){next[axis]+=delta;next[axis+2]-=delta;}
    else next[axis+2]+=delta;
    if(!next.every(Number.isFinite)||next[2]<1||next[3]<1)return null;
    return next;
  }
  function snapBox(original,box,edge,targets,tolerance,ratio=false){
    const proportional=edge==='center'||(edge!=='move'&&ratio),candidates=[];
    for(const axis of [0,1]){
      let fractions=[0,.5,1];
      if(edge!=='move'){
        fractions=[];
        if(proportional)fractions=[0,1];
        else{if(edge.includes(['w','n'][axis]))fractions.push(0);if(edge.includes(['e','s'][axis]))fractions.push(1);}
      }
      const lines=targets.flatMap(reference=>[0,.5,1].map(fraction=>({reference,value:reference[axis]+reference[axis+2]*fraction})));
      for(const fraction of fractions)for(const {reference,value} of lines){
        const distance=Math.abs(value-box[axis]-box[axis+2]*fraction);
        if(distance>tolerance)continue;
        const match={axis,fraction,value,reference,distance},next=alignedBox(original,box,edge,match,proportional);
        if(!next)continue;
        // Keep a short edge from pulling a long edge far away from the pointer.
        if(proportional&&Math.max(...[0,1].flatMap(i=>[Math.abs(next[i]-box[i]),Math.abs(next[i]+next[i+2]-box[i]-box[i+2])]))>tolerance)continue;
        candidates.push({...match,box:next});
      }
    }
    candidates.sort((a,b)=>a.distance-b.distance);let result=[...box];
    if(proportional)result=candidates[0]?.box||result;
    else for(const axis of [0,1]){const nearest=candidates.find(item=>item.axis===axis);if(nearest){result[axis]=nearest.box[axis];result[axis+2]=nearest.box[axis+2];}}
    const guides=[];
    for(const axis of [0,1]){
      const match=candidates.find(item=>item.axis===axis&&Math.abs(result[axis]+result[axis+2]*item.fraction-item.value)<1e-7);
      if(match){const other=1-axis;guides.push({axis,value:match.value,from:Math.min(result[other],match.reference[other]),to:Math.max(result[other]+result[other+2],match.reference[other]+match.reference[other+2])});}
    }
    return {box:result,guides};
  }
  function slicePatches(size,target,margins){
    const [sw,sh]=size,[w,h]=target,[left,right,top,bottom]=margins;
    const sx=[0,left,sw-right,sw],sy=[0,top,sh-bottom,sh];
    const rx=Math.min(1,w/(left+right||1)),ry=Math.min(1,h/(top+bottom||1));
    const dx=[0,left*rx,w-right*rx,w],dy=[0,top*ry,h-bottom*ry,h],patches=[];
    for(let y=0;y<3;y++)for(let x=0;x<3;x++){
      const source=[sx[x],sy[y],sx[x+1]-sx[x],sy[y+1]-sy[y]],destination=[dx[x],dy[y],dx[x+1]-dx[x],dy[y+1]-dy[y]];
      if(source[2]>0&&source[3]>0&&destination[2]>0&&destination[3]>0)patches.push([...source,...destination]);
    }
    return patches;
  }
  return {kind,children,resource,upgrade,tree,descendants,worldBoxes,localBox,setAnchor,reparent,createNode,wrapGroup,dissolve,reorder,addReference,resizeBox,snapTargets,snapBox,slicePatches};
})();
if(typeof module!=='undefined')module.exports=LayoutModel;
