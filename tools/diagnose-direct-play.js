/* Passive, temporary observer for ONE normal, user-initiated Sonos Web play action.
 * No requests are made by this tool; no response bodies, headers, cookies,
 * tokens, media/audio, raw URLs or IDs are collected or printed.
 */
(() => {
  'use strict';
  const install = (target, onReport, limitMs = 45000) => {
    if (target.location.origin !== 'https://play.sonos.com') return null;
    const original = {fetch:target.fetch,open:target.XMLHttpRequest.prototype.open,
      send:target.XMLHttpRequest.prototype.send,wsSend:target.WebSocket.prototype.send};
    const events = [], xhrData = new WeakMap();
    let stopped=false, truncated=false, timer;
    const pathWords = new Set(['api','content','control','v1','v2','households','groups','players',
      'services','accounts','integrations','registrations','catalog','containers','resources','queues',
      'queue','play','playNow','playback','playbackExtended','playbackMetadata','playbackSessions',
      'playbackSession','load','loadQueue','loadCloudQueue','loadStreamUrl','replaceQueue','setQueue',
      'createQueue','addToQueue','playItem','playTrack','skipToTrack','skipToNextTrack','nowPlaying',
      'nowplaying','search','browse','tracks','track','favorites','playlists','metadata']);
    const commands = new Set(['play','playNow','pause','skipToTrack','skipToNextTrack','skipToPreviousTrack',
      'setPlayMode','load','loadQueue','loadCloudQueue','loadStreamUrl','playItem','playTrack','addToQueue',
      'replaceQueue','createQueue','setQueue','call','subscribe','unsubscribe','getPlaybackStatus','getMetadata',
      'getGroups','getExtendedPlaybackStatus','seek','stop','clearQueue']);
    const namespaces = new Set(['playback','playbackExtended','playbackMetadata','playbackSession','groups',
      'upnpContentDirectory','queue','content','playbackQueue','groupVolume']);
    const fields = new Set(['id','type','objectId','serviceId','accountId','groupId','playerId','queueId','queueVersion',
      'itemId','itemIds','trackId','containerId','resource','resources','items','tracks','track','metadata','container',
      'position','index','count','offset','playOnCompletion','playMode','playbackState','action','source','startIndex',
      'playback','currentItem','nextItem','startItem','replace','enqueue','autoPlay','playNow','queue','command',
      'namespace','objectType','_objectType','uri','mediaUri','streamUri','playbackUri','url','callbackPath',
      'sessionId','contentId','contentType','musicServiceId','musicServiceAccountId','startPaused','shuffle',
      'repeat','songId','context','value','params','body','payload','arguments','actionName']);
    const enums = new Set(['TRACK','ALBUM','PLAYLIST','CONTAINER','ARTIST','PLAY','PLAY_NOW','APPEND','REPLACE','NEXT',
      'track','album','playlist','container','play','playNow','append','replace','next']);
    const queryNames = new Set(['position','index','count','offset','playOnCompletion','shuffle','replace','autoplay']);
    const record = event => {
      if (stopped) return null;
      if (events.length>=80) {truncated=true;return null;}
      events.push(event);return event;
    };
    const shape = (value, depth=0) => {
      if (depth>4) return 'depth_limit';
      if (value===null) return 'null';
      if (Array.isArray(value)) return {kind:'array',count:Math.min(value.length,1000),
        sample:value.length?shape(value[0],depth+1):null};
      if (typeof value==='object') {
        const keys=Object.keys(value);
        const known={};
        for (const key of keys) {
          if (!fields.has(key)) continue;
          const val=value[key];
          // Only fixed documented enum-like cases and booleans. No IDs, names or URLs.
          if (['type','action','source','playbackState'].includes(key)&&typeof val==='string'&&enums.has(val)) known[key]=val;
          else if (['playOnCompletion','replace','enqueue','autoPlay','playNow','startPaused','shuffle','repeat'].includes(key)&&typeof val==='boolean') known[key]=val;
          else if (['position','index','startIndex'].includes(key)&&Number.isSafeInteger(val)&&val>=-1&&val<=10000) known[key]=val;
          else known[key]=shape(val,depth+1);
        }
        return {kind:'object',fields:known,otherFieldCount:keys.filter(key=>!fields.has(key)).length};
      }
      return typeof value;
    };
    const describeBody = raw => {
      if (typeof raw!=='string'||raw.length>65536) return raw===undefined||raw===null?'not_observed':'not_inspected';
      try {return shape(JSON.parse(raw));} catch {return 'not_json';}
    };
    const request = (input, method, body) => {
      if (!['POST','PUT','PATCH','DELETE'].includes(method)) return null;
      const url = new URL(typeof input==='string'||input instanceof URL?String(input):input?.url,target.location.origin);
      if (url.origin!=='https://play.sonos.com'||!/^\/api\/(?:content|control)(?:\/|$)/.test(url.pathname)) return null;
      const path=url.pathname.split('/').map(x=>pathWords.has(x)?x:x?'[ref]':'').join('/');
      const query={};
      for (const key of queryNames) {
        if (!url.searchParams.has(key)) continue;
        const value=url.searchParams.get(key);
        query[key]=/^-?\d{1,5}$/.test(value)?Number(value):['true','false'].includes(value)?value==='true':'present';
      }
      return record({transport:'http',method,path,query,body:describeBody(body),httpStatus:null});
    };
    function fetchWrap(input,init) {
      let entry=null;
      try {entry=request(input,String(init?.method||input?.method||'GET').toUpperCase(),init?.body);}catch{}
      const result=original.fetch.apply(this,arguments);
      if(entry) result.then(response=>{if(!stopped&&Number.isInteger(response.status))entry.httpStatus=response.status;},()=>{});
      return result;
    }
    function openWrap(method,url) {
      try {xhrData.set(this,{method:String(method).toUpperCase(),url});}catch{}
      return original.open.apply(this,arguments);
    }
    function sendWrap(body) {
      try {
        const data=xhrData.get(this);
        const entry=data?request(data.url,data.method,body):null;
        xhrData.delete(this);
        if(entry) this.addEventListener('loadend',()=>{if(!stopped&&Number.isInteger(this.status))entry.httpStatus=this.status;},{once:true});
      }catch{}
      return original.send.apply(this,arguments);
    }
    function wsWrap(raw) {
      try {
        const url=new URL(this.url);
        if(url.protocol==='wss:'&&(url.hostname==='sonos.com'||url.hostname.endsWith('.sonos.com'))&&typeof raw==='string'&&raw.length<=65536) {
          const message=JSON.parse(raw);
          if(Array.isArray(message)&&message.length===2&&message[0]&&typeof message[0]==='object') {
            const header=message[0];
            if(namespaces.has(header.namespace)&&commands.has(header.command)&&header.command!=='subscribe'&&header.command!=='unsubscribe') {
              record({transport:'websocket',namespace:header.namespace,command:header.command,
                groupIdPresent:typeof header.groupId==='string',playerIdPresent:typeof header.playerId==='string',
                body:shape(message[1])});
            }
          }
        }
      }catch{}
      return original.wsSend.apply(this,arguments);
    }
    const stop=()=>{
      if(stopped)return null;
      stopped=true;target.clearTimeout(timer);
      if(target.fetch===fetchWrap)target.fetch=original.fetch;
      if(target.XMLHttpRequest.prototype.open===openWrap)target.XMLHttpRequest.prototype.open=original.open;
      if(target.XMLHttpRequest.prototype.send===sendWrap)target.XMLHttpRequest.prototype.send=original.send;
      if(target.WebSocket.prototype.send===wsWrap)target.WebSocket.prototype.send=original.wsSend;
      const report={status:'complete',eventCount:events.length,truncated,events};
      onReport(report);return report;
    };
    try {
      target.fetch=fetchWrap;
      target.XMLHttpRequest.prototype.open=openWrap;
      target.XMLHttpRequest.prototype.send=sendWrap;
      target.WebSocket.prototype.send=wsWrap;
      timer=target.setTimeout(stop,limitMs);
    }catch{stop();return null;}
    return {stop, count:()=>events.length};
  };
  // Self-contained UI; the diagnostic is not started until the operator clicks Start.
  function mount(target) {
    const doc=target.document;
    if(target.location.origin!=='https://play.sonos.com'||!doc?.body) return null;
    target.sonosDirectPlayProbe?.stop?.();
    doc.getElementById('sonos-direct-probe-panel')?.remove();
    const host=doc.createElement('div');
    host.id='sonos-direct-probe-panel';
    const root=host.attachShadow({mode:'open'});
    root.innerHTML=`<style>
      :host{position:fixed;right:12px;top:12px;z-index:2147483647;width:min(350px,calc(100vw - 24px));font:14px system-ui;color:#f5f5f5}section{background:#212121;border:1px solid #646464;border-radius:12px;padding:14px;box-shadow:0 8px 24px #0008}h2{margin:0;font-size:16px}p{margin:8px 0;line-height:1.4}button{border:0;border-radius:7px;background:#007e99;color:white;padding:9px 12px;font:inherit;cursor:pointer}button.secondary{background:#444}button:disabled{opacity:.5;cursor:default}.actions{display:flex;gap:7px;flex-wrap:wrap}textarea{width:100%;box-sizing:border-box;min-height:140px;max-height:40vh;margin:8px 0;background:#151515;border:1px solid #555;color:white;border-radius:6px;padding:8px;font:11px monospace} [hidden]{display:none!important}
    </style><section aria-label="Sonos Direktwiedergabe Diagnose">
      <h2>Sonos Direktwiedergabe – Diagnose</h2>
      <p id="status" role="status">Bereit. Wähle zuerst einen neuen Suchtreffer in Sonos Web.</p>
      <div class="actions"><button id="start">Beobachtung starten</button><button id="finish" hidden>Bericht anzeigen</button><button id="close" class="secondary">Schliessen</button></div>
      <textarea id="report" readonly hidden aria-label="Anonymisierter JSON-Bericht"></textarea>
      <div class="actions"><button id="copy" hidden>Bericht kopieren</button><button id="save" class="secondary" hidden>JSON speichern</button></div>
    </section>`;
    doc.body.append(host);
    const $=id=>root.getElementById(id);
    const status=$('status'), start=$('start'), finish=$('finish'), close=$('close'), report=$('report'), copy=$('copy'), save=$('save');
    let observer=null, ticker=null, finished=false;
    const show=result=>{
      finished=true;
      if(ticker!==null) target.clearInterval(ticker);
      ticker=null;
      if(target.sonosDirectPlayProbe===observer) delete target.sonosDirectPlayProbe;
      report.value=JSON.stringify(result,null,2);
      report.hidden=false;finish.hidden=true;copy.hidden=false;save.hidden=false;start.hidden=false;
      start.textContent='Neue Beobachtung';
      status.textContent='Fertig: '+result.eventCount+' anonymisierte Ereignisse. Auch 0 Ereignisse sind ein gültiges Diagnoseergebnis.';
      console.log('SONOS-DIRECT-REPORT '+report.value);
    };
    start.addEventListener('click',()=>{
      if(observer&&!finished)return;
      finished=false;report.value='';report.hidden=true;copy.hidden=true;save.hidden=true;start.hidden=true;finish.hidden=false;
      const started=Date.now();
      observer=install(target,show,120000);
      if(!observer){status.textContent='Diagnose konnte nicht gestartet werden.';start.hidden=false;finish.hidden=true;return;}
      target.sonosDirectPlayProbe=observer;
      const update=()=>{
        const left=Math.max(0,Math.ceil((120000-(Date.now()-started))/1000));
        status.textContent='Läuft: '+observer.count()+' Ereignisse, '+left+' s. Jetzt den neuen Suchtreffer direkt abspielen. Danach «Bericht anzeigen».';
      };
      update();ticker=target.setInterval(update,1000);
    });
    finish.addEventListener('click',()=>observer?.stop());
    close.addEventListener('click',()=>{
      if(observer&&!finished)observer.stop();
      if(ticker!==null)target.clearInterval(ticker);
      host.remove();
    });
    copy.addEventListener('click',async()=>{
      if(!report.value)return;
      try{await target.navigator.clipboard.writeText(report.value);status.textContent='Anonymisierter Bericht kopiert.';}
      catch{report.focus();report.select();status.textContent='Text markiert. Bitte Ctrl+C drücken.';}
    });
    save.addEventListener('click',()=>{
      if(!report.value)return;
      const blob=new target.Blob([report.value],{type:'application/json'});
      const url=target.URL.createObjectURL(blob);
      const a=doc.createElement('a');
      a.href=url;a.download='sonos-direct-play-anonymisiert.json';
      doc.body.append(a);a.click();a.remove();
      target.setTimeout(()=>target.URL.revokeObjectURL(url),1000);
    });
    return host;
  }
  if(typeof module==='object'&&module.exports){module.exports=install;module.exports.mount=mount;return;}
  if(typeof window!=='object'||window.location.origin!=='https://play.sonos.com') {
    console.log('SONOS-DIRECT: Bitte nur im eigenen angemeldeten play.sonos.com-Tab starten.');return;
  }
  mount(window);
})();
