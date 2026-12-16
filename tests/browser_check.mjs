// Isolated actual-browser QA. No user browser profile, model or demo workspace.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {fileURLToPath,pathToFileURL} from 'node:url';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const evidence=path.join(root,'evidence');
const profile=path.join(evidence,'qa-browser-'+Date.now());
const browser=spawn('C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',[
 '--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check',
 '--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'
],{windowsHide:true,stdio:'ignore'});
let ws;const pending=new Map(),checks=[],exceptions=[],requests=[];let sequence=0;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function send(method,params={}){const id=++sequence;return new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(new Error('CDP timeout '+method)),12000);pending.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params}))})}
async function evaluate(expression){const result=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(result.exceptionDetails)throw new Error(JSON.stringify(result.exceptionDetails));return result.result.value}
async function click(x,y){await send('Input.dispatchMouseEvent',{type:'mousePressed',x,y,button:'left',clickCount:1});await send('Input.dispatchMouseEvent',{type:'mouseReleased',x,y,button:'left',clickCount:1})}
try{
 let port;
 for(let i=0;i<150;i++){try{port=fs.readFileSync(path.join(profile,'DevToolsActivePort'),'utf8').split('\n')[0];break}catch{}await sleep(100)}
 assert(port,'Headless Edge did not start');
 const targets=await(await fetch(`http://127.0.0.1:${port}/json/list`)).json();
 ws=new WebSocket(targets.find(t=>t.type==='page').webSocketDebuggerUrl);
 await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject});
 ws.onmessage=event=>{const m=JSON.parse(event.data);if(pending.has(m.id)){const p=pending.get(m.id);pending.delete(m.id);clearTimeout(p.timer);m.error?p.reject(new Error(JSON.stringify(m.error))):p.resolve(m.result)}else if(m.method==='Runtime.exceptionThrown')exceptions.push(m.params);else if(m.method==='Network.requestWillBeSent')requests.push(m.params.request.url)};
 await send('Page.enable');await send('Runtime.enable');await send('Network.enable');
 await send('Emulation.setDeviceMetricsOverride',{width:1600,height:1000,deviceScaleFactor:1,mobile:false});
 const examples=[['library-example-verified','Library example',18,23],['shopflow-zip-verified','ShopFlow original ZIP',615,930],['baseline-database-verified','ShopFlow baseline archived demo graph',615,930]];
 for(const [folder,name,nodes,edges] of examples){
  await send('Page.navigate',{url:pathToFileURL(path.join(root,'snapshots',folder,'index.html')).href});
  for(let i=0;i<100;i++){if(await evaluate("typeof window.viewerStatus==='function'"))break;await sleep(50)}
  const state=await evaluate('window.viewerStatus()');assert.equal(state.totalNodes,nodes);assert.equal(state.totalEdges,edges);assert(state.nodes>0&&state.nodes<=80);
  assert.equal(await evaluate("document.getElementById('repository').textContent"),name);
  assert.equal(await evaluate("document.querySelectorAll('#nodes .node').length"),state.nodes);
  assert.equal(await evaluate("document.querySelectorAll('#edges .edge').length"),state.edges);
  assert.equal(await evaluate("document.getElementById('pricing')"),null);
  checks.push(folder+': dynamic repository identity, exact inventory, bounded render, no ShopFlow presets');
  await evaluate("document.getElementById('search').value='';document.getElementById('overview').click()");
  assert.equal((await evaluate('window.viewerStatus()')).mode,'overview');
  await evaluate("document.getElementById('architecture').click()");
  assert(await evaluate("[...document.querySelectorAll('#nodes .node')].every(n=>['Component','Connector','Repository'].includes(byId.get(n.dataset.id).type))"));
  await evaluate("document.getElementById('entry').click()");
  assert((await evaluate('window.viewerStatus()')).nodes>0);checks.push(folder+': overview, architecture and entry focus');
 }
 // Actual pointer interaction on a real VGAR DB export.
 await evaluate("document.getElementById('search').value='quote_order';document.getElementById('search').dispatchEvent(new Event('input'));document.querySelector('#results button').click()");
 assert.equal(await evaluate("document.querySelector('#selection h3').textContent"),'quote_order');checks.push('Search and focus actual function');
 const point=await evaluate(`(()=>{const r=document.getElementById('graph').getBoundingClientRect();for(const n of document.querySelectorAll('.node')){const p=n.querySelector('circle').getBoundingClientRect();if(!n.classList.contains('selected')&&p.left>r.left+15&&p.right<r.right-15&&p.top>r.top+15&&p.bottom<r.bottom-15)return{id:n.dataset.id,x:p.left+p.width/2,y:p.top+p.height/2}}return null})()`);
 assert(point);await click(point.x,point.y);assert.equal(await evaluate("document.querySelector('.node.selected').dataset.id"),point.id);checks.push('Pointer click opens node properties');
 const position=await evaluate(`({...positions.get(${JSON.stringify(point.id)})})`);
 await send('Input.dispatchMouseEvent',{type:'mousePressed',x:point.x,y:point.y,button:'left',clickCount:1});
 await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:point.x+25,y:point.y+20,button:'left',buttons:1});
 await send('Input.dispatchMouseEvent',{type:'mouseReleased',x:point.x+25,y:point.y+20,button:'left',clickCount:1});
 assert.notDeepEqual(await evaluate(`({...positions.get(${JSON.stringify(point.id)})})`),position);checks.push('Pointer drag repositions node');
 const edge=await evaluate(`(()=>{const r=document.getElementById('graph').getBoundingClientRect();for(const e of document.querySelectorAll('.edge'))for(const f of [.3,.5,.7]){const p=e.getPointAtLength(e.getTotalLength()*f),s=new DOMPoint(p.x,p.y).matrixTransform(e.getScreenCTM());if(s.x>r.left+20&&s.x<r.right-20&&s.y>r.top+20&&s.y<r.bottom-20&&document.elementFromPoint(s.x,s.y)?.closest('.edge'))return{x:s.x,y:s.y}}return null})()`);
 assert(edge);await click(edge.x,edge.y);assert((await evaluate("document.querySelector('#selection .kind').textContent")).startsWith('EDGE /'));checks.push('Pointer click opens edge direction/confidence/provenance');
 const transform=await evaluate("document.getElementById('viewport').getAttribute('transform')");
 await evaluate("document.getElementById('zoomIn').click()");assert.notEqual(await evaluate("document.getElementById('viewport').getAttribute('transform')"),transform);checks.push('Zoom');
 await evaluate("document.getElementById('labels').checked=true;document.getElementById('labels').dispatchEvent(new Event('change'))");assert.notEqual(await evaluate("document.getElementById('edgeLabels').style.display"),'none');checks.push('Edge labels');
 await evaluate("document.querySelectorAll('input[data-kind=node]').forEach(c=>{c.checked=false;c.dispatchEvent(new Event('change'))})");
 assert.equal((await evaluate('window.viewerStatus()')).nodes,0);assert.equal(await evaluate("document.getElementById('empty').hidden"),false);checks.push('Empty filter state');
 await evaluate("document.getElementById('allNodes').click();document.getElementById('allEdges').click();document.getElementById('overview').click();document.getElementById('limit').value='40';document.getElementById('limit').dispatchEvent(new Event('change'))");assert((await evaluate('window.viewerStatus()')).nodes<=40);checks.push('Node cap honored');
 await evaluate("document.querySelectorAll('input[data-kind=edge]').forEach(c=>{c.checked=false;c.dispatchEvent(new Event('change'))})");assert.equal((await evaluate('window.viewerStatus()')).edges,0);checks.push('Edge filters');
 await evaluate("document.getElementById('allEdges').click();document.getElementById('search').value='quote_order';document.getElementById('search').dispatchEvent(new Event('input'));document.querySelector('#results button').click();document.getElementById('fit').click()");
 const screenshot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(evidence,'database-viewer.png'),Buffer.from(screenshot.data,'base64'));
 assert.equal(exceptions.length,0,JSON.stringify(exceptions));assert(requests.every(u=>u.startsWith('file:')||u.startsWith('data:')),JSON.stringify(requests));checks.push('No page network requests or JS exceptions');
 fs.writeFileSync(path.join(evidence,'browser-check.json'),JSON.stringify({status:'PASS',checks,requests,exceptions},null,2));console.log(JSON.stringify({status:'PASS',checks:checks.length}));
}catch(error){fs.writeFileSync(path.join(evidence,'browser-failure.json'),JSON.stringify({error:error.message,checks,exceptions,requests},null,2));throw error}
finally{if(ws?.readyState===1){try{await send('Browser.close')}catch{}ws.close()}else browser.kill();}
