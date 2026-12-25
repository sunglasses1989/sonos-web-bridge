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
    return {stop};
  };
  if(typeof module==='object'&&module.exports){module.exports=install;return;}
  // Browser-only entry. No loading of any external code.
  if(typeof window!=='object'||window.location.origin!=='https://play.sonos.com') {
    console.log('SONOS-DIRECT: Bitte nur im eigenen angemeldeten play.sonos.com-Tab starten.');return;
  }
  if(window.sonosDirectPlayProbe?.stop){window.sonosDirectPlayProbe.stop();}
  const observer=install(window, report=>{
    delete window.sonosDirectPlayProbe;
    console.log('SONOS-DIRECT-REPORT '+JSON.stringify(report,null,2));
  });
  if(observer){
    window.sonosDirectPlayProbe=observer;
    console.log('SONOS-DIRECT: Jetzt EINEN bisher nicht ausgewählten Suchtreffer normal direkt abspielen. Danach sonosDirectPlayProbe.stop() eingeben. Beobachtung endet nach 45 Sekunden automatisch.');
  }
})();
