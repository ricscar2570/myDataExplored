'use strict';
const $=id=>document.getElementById(id);
const fmt=n=>n.toLocaleString('en-US',{maximumFractionDigits:2});
const node=(tag,text,cls='')=>{
  const e=document.createElement(tag); e.textContent=text; e.className=cls; return e;
};
const snapshot=window.MDE;
let catalog=[], current, last, epoch=0;
function offline(route,p){
  if(route==='catalog') return snapshot.catalog;
  const item=snapshot.products[p.name];
  if(route==='detail') return item;
  const groups=new Map();
  for(const [category,day,n,sum] of item.data){
    if(p.category && category!==p.category) continue;
    const label=p.dimension==='day'?day:category;
    const [a,b]=groups.get(label)||[0,0]; groups.set(label,[a+n,b+sum]);
  }
  const rows=[...groups].map(([label,[n,sum]])=>[label,p.metric==='records'?n:p.metric==='total'?sum:Math.round(sum/n*100)/100]);
  rows.sort(([a,x],[b,y])=>(p.dimension==='day'?0:y-x)||(a<b?-1:a>b?1:0));
  return {active:current.active,rows:rows.slice(0,100),truncated:rows.length>100};
}
async function api(route,p={}){
  if(snapshot) return offline(route,p);
  const response=await fetch('/'+route,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});
  if(!response.ok) throw Error((await response.json()).error||'Request rejected. Check the file size and format.');
  return await response.json();
}
function failure(e){$('status').textContent=e.message}
function list(){
  $('products').replaceChildren();
  for(const item of catalog.filter(p=>p.name.includes($('search').value.toLowerCase()))){
    const button=node('button',item.name);
    button.prepend(node('i','',item.status==='blocked'?'dot bad':'dot'));
    button.setAttribute('aria-pressed',String(item===current));
    button.onclick=()=>select(item).catch(failure);
    $('products').append(button);
  }
  if(!$('products').children.length) $('products').textContent='No matches';
}
function saved(views){
  $('views').replaceChildren();
  if(!views.length) $('views').textContent='No saved views';
  for(const v of views){
    const b=node('button',v.title);
    b.onclick=()=>{$('dim').value=v.dimension;$('measure').value=v.metric;$('filter').value=v.category;run().catch(failure)};
    $('views').append(b);
  }
}
function invalidate(){
  last=null; $('csv').disabled=true;$('save').disabled=true;
  $('chart').replaceChildren();$('caption').textContent='Run to refresh results.';
}
async function run(){
  const token=++epoch;
  invalidate();
  const params={name:current.name,dimension:$('dim').value,metric:$('measure').value,category:$('filter').value};
  const data=await api('query',params);
  if(token!==epoch) return;
  if(data.active!==current.active) return refresh(current.name);
  last={params,rows:data.rows};$('csv').disabled=!data.rows.length;$('save').disabled=false;
  $('caption').textContent='Version '+data.active+' · '+data.rows.length+' groups'+(data.truncated?' · first 100 shown':'');
  if(!data.rows.length) $('chart').textContent='No matching records';
  const max=Math.max(1,...data.rows.map(row=>row[1]));
  for(const [label,value] of data.rows){
    const bar=node('div','','bar'),meter=node('meter','');
    meter.max=max;meter.value=value;meter.setAttribute('aria-label',label);
    bar.append(node('span',label),meter,node('b',fmt(value)));$('chart').append(bar);
  }
}
async function select(item){
  current=item;epoch++;list();invalidate();
  $('dim').value='category';$('measure').value='total';
  $('filter').value='';$('workspace').hidden=false;
  $('meta').textContent=item.contract+' / '+item.owner;
  $('name').textContent=item.name;
  $('info').textContent='Active version '+item.active+' · Last valid check '+item.checked;
  $('warning').hidden=true;$('runs').replaceChildren();saved([]);
  const p=item.profile;
  $('stats').replaceChildren(...[['Rows',fmt(p.rows)],['Categories',fmt(p.categories)],['Total value',fmt(p.total)],['Lag at check',fmt(p.lag_s/3600)+' h']].map(([k,v])=>{
    const d=node('div','');d.append(node('span',k,'cap'),node('b',v));return d;
  }));
  const detail=await api('detail',{name:item.name});
  if(current!==item) return;
  if(item.status==='blocked'){
    $('warning').hidden=false;
    $('warning').textContent='Refresh blocked · '+detail.runs[0].profile.failures.join(', ')+' · Showing last valid version.';
  }
  saved(detail.views);
  for(const r of detail.runs){
    const d=node('details','');
    d.append(node('summary','#'+r.id+' · '+r.state+' · '+r.checked+' · '+fmt(r.duration_ms)+' ms'),
             node('pre','Source SHA-256 '+r.source+'\nPrevious version '+(r.parent||'none')+'\n'+JSON.stringify(r.profile,null,2)));
    $('runs').append(d);
  }
  await run();
}
async function refresh(name){
  catalog=await api('catalog');$('empty').hidden=!!catalog.length;
  if(catalog.length) await select(catalog.find(p=>p.name===name)||catalog[0]);
}
$('builder').oninput=()=>{epoch++;invalidate()};
$('builder').onsubmit=e=>{e.preventDefault();run().catch(failure)};
$('search').oninput=list;
$('csv').onclick=()=>{
  const text=[[last.params.dimension,last.params.metric],...last.rows].map(row=>row.join(',')).join('\r\n');
  const a=node('a','');a.href=URL.createObjectURL(new Blob([text],{type:'text/csv'}));
  a.download=current.name+'-v'+current.active+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
$('save').onclick=async()=>{
  const title=prompt('View name (2–40 letters, numbers, spaces, _ or -)');
  if(!title) return;
  const item=current;
  try{const items=await api('save',{...last.params,title});if(item===current)saved(items)}catch(e){failure(e)}
};
$('open').onclick=()=>{$('feedback').textContent='';$('publish').showModal()};
$('cancel').onclick=()=>$('publish').close();
$('upload').onsubmit=async e=>{
  e.preventDefault();const button=e.submitter;button.disabled=true;
  try{
    const file=$('file').files[0];
    if(file.size>1000000) throw Error('Maximum CSV size is 1 MB.');
    const name=$('product').value;
    const result=await api('publish',{name,owner:$('owner').value,as_of:$('asof').value,expected:Number($('expected').value),csv:await file.text()});
    const message='Run '+result.run+' · '+result.state+' '+result.profile.failures.join(', ');
    $('status').textContent=message;
    if(result.state==='blocked') $('feedback').textContent=message;
    else $('publish').close();
    $('search').value='';await refresh(name);
  }catch(err){$('feedback').textContent=err.message}finally{button.disabled=false}
};
if(snapshot){$('open').hidden=true;$('save').hidden=true;$('mode').textContent='OFFLINE DEMO · SYNTHETIC'}
refresh().catch(failure);
