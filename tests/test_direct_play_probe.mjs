import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const sandbox={module:{exports:{}},URL,console};
vm.runInNewContext(fs.readFileSync(new URL('../tools/diagnose-direct-play.js',import.meta.url),'utf8'),sandbox);
const install=sandbox.module.exports;

function fake(origin='https://play.sonos.com'){
  const calls=[], reports=[];
  class XHR {
    open(...args){calls.push(['open',...args]);}
    send(...args){calls.push(['send',...args]);this.status=200;this.end?.();}
    addEventListener(name,cb){if(name==='loadend')this.end=cb;}
  }
  class WS {
    constructor(url){this.url=url;}
    send(raw){calls.push(['ws',raw]);}
  }
  const target={location:{origin},XMLHttpRequest:XHR,WebSocket:WS,
    fetch:async(...args)=>{calls.push(['fetch',...args]);return {status:201}},
    setTimeout:()=>1,clearTimeout:()=>{}};
  return {target,calls,reports};
}
test('one passive observer captures only sanitized known metadata, restores originals, makes no calls',async()=>{
  const {target,calls,reports}=fake();
  const before={fetch:target.fetch,open:target.XMLHttpRequest.prototype.open,send:target.XMLHttpRequest.prototype.send,wsSend:target.WebSocket.prototype.send};
  const probe=install(target,r=>reports.push(r));
  assert.equal(calls.length,0);
  await target.fetch('/api/content/v1/groups/PRIVATE_GROUP/services/PRIVATE_SERVICE/accounts/PRIVATE_ACCOUNT/queues/PRIVATE_QUEUE/resources?position=-1&token=PRIVATE_TOKEN',
    {method:'POST',body:JSON.stringify({id:{serviceId:'PRIVATE_SERVICE',objectId:'PRIVATE_TRACK',accountId:'PRIVATE_ACCOUNT'},type:'TRACK',privateAttribute:'secret',uri:'https://private.invalid/audio',playOnCompletion:true})});
  const xhr=new target.XMLHttpRequest();
  xhr.open('POST','/api/control/groups/PRIVATE_GROUP/playback/play');xhr.send('{"playNow":true,"position":0}');
  const ws=new target.WebSocket('wss://ws.sonos.com/socket?token=PRIVATE_SESSION');
  ws.send(JSON.stringify([{namespace:'playback',command:'skipToTrack',groupId:'PRIVATE_GROUP'},{itemId:'PRIVATE_ITEM',index:2}]));
  ws.send(JSON.stringify([{namespace:'auth',command:'token'},{token:'PRIVATE_TOKEN'}]));
  await target.fetch('/api/auth/session',{method:'POST',body:'PRIVATE_TOKEN'});
  await target.fetch('/api/content/v1/households/PRIVATE_HOUSE/search?q=PRIVATE_TERM');
  const report=probe.stop();
  assert.equal(report.eventCount,3);
  assert.equal(report.events[0].httpStatus,201);
  assert.equal(report.events[0].path,'/api/content/v1/groups/[ref]/services/[ref]/accounts/[ref]/queues/[ref]/resources');
  assert.equal(report.events[0].body.fields.type,'TRACK');
  assert.equal(report.events[1].httpStatus,200);
  assert.equal(report.events[2].command,'skipToTrack');
  assert.doesNotMatch(JSON.stringify(report),/PRIVATE|private\.invalid|privateAttribute|secret/);
  assert.equal(reports.length,1);
  assert.equal(probe.stop(),null);
  assert.equal(target.fetch,before.fetch);
  assert.equal(target.XMLHttpRequest.prototype.open,before.open);
  assert.equal(target.XMLHttpRequest.prototype.send,before.send);
  assert.equal(target.WebSocket.prototype.send,before.wsSend);
  assert.equal(calls.length,7);
});
test('reject other sites and ignore non-Sonos WebSockets and destinations',async()=>{
  const other=fake('https://example.invalid');
  assert.equal(install(other.target,()=>{}),null);
  const {target,reports}=fake();
  const probe=install(target,r=>reports.push(r));
  await target.fetch('https://private.invalid/api/content/play',{method:'POST',body:'{}'});
  new target.WebSocket('wss://private.invalid/socket').send('[{"namespace":"playback","command":"play"},{}]');
  probe.stop();
  assert.equal(reports[0].eventCount,0);
});

test('visible report panel starts on click, produces even zero-event report, and copies only JSON',async()=>{
  const {target,calls}=fake();
  const makeElement=()=>({
    hidden:false,value:'',textContent:'',handlers:{},
    addEventListener(key,fn){this.handlers[key]=fn;},
    remove(){this.removed=true;},focus(){},select(){this.selected=true;}
  });
  const controls=Object.fromEntries(['status','start','finish','close','report','copy','save'].map(id=>[id,makeElement()]));
  for (const id of ['finish','report','copy','save'])controls[id].hidden=true;
  const host=makeElement();
  host.attachShadow=()=>({getElementById:id=>controls[id]});
  let mounted;
  target.document={body:{append(node){mounted=node;}},getElementById:()=>null,createElement:()=>host};
  target.setInterval=()=>2;target.clearInterval=()=>{};
  const clipboard=[];
  target.navigator={clipboard:{writeText:async text=>clipboard.push(text)}};
  assert.equal(install.mount(target),host);
  assert.equal(mounted,host);
  assert.equal(target.sonosDirectPlayProbe,undefined);
  assert.equal(calls.length,0);
  controls.start.handlers.click();
  assert.ok(target.sonosDirectPlayProbe);
  assert.match(controls.status.textContent,/Läuft: 0 Ereignisse/);
  controls.finish.handlers.click();
  assert.equal(target.sonosDirectPlayProbe,undefined);
  assert.match(controls.status.textContent,/Fertig: 0/);
  assert.equal(controls.report.hidden,false);
  assert.deepEqual(JSON.parse(controls.report.value),{status:'complete',eventCount:0,truncated:false,events:[]});
  await controls.copy.handlers.click();
  assert.equal(clipboard[0],controls.report.value);
  controls.close.handlers.click();
  assert.equal(host.removed,true);
  assert.equal(calls.length,0);
});
