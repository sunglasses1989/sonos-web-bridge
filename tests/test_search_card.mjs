import test from 'node:test';
import assert from 'node:assert/strict';
globalThis.HTMLElement=class {};
globalThis.customElements={get:()=>undefined,define:()=>{}};
globalThis.window={};
const {SearchSession, mergeItems, normalizeConfig, playable, searchRequest, requestCardAPI}=await import('../custom_components/sonos_web_bridge/static/sonos-search-card.js');
const source='media-source://sonos_web_bridge/';
const track=id=>({media_content_id:source+'track/'+id,media_class:'track',can_play:true,title:id});
const album=id=>({media_content_id:source+'apple_music/library/resource/'+id,media_class:'album',can_expand:true,title:id});
const deferred=()=>{let resolve,reject;const promise=new Promise((ok,no)=>{resolve=ok;reject=no;});return {promise,resolve,reject};};
const flush=()=>new Promise(resolve=>setImmediate(resolve));

test('config validates player IDs and deduplicates',()=>{
  assert.deepEqual(normalizeConfig({entity:'media_player.test'}).entities,['media_player.test']);
  assert.deepEqual(normalizeConfig({entities:['media_player.room','media_player.room']}).entities,['media_player.room']);
  assert.throws(()=>normalizeConfig({entities:['light.test']}));
  assert.throws(()=>normalizeConfig({entities:'media_player.test'}));
});
test('only bridge results and playable track identifiers are accepted',()=>{
  const foreign={media_content_id:'media-source://other/track/1',can_play:true};
  assert.deepEqual(mergeItems([track('a'),foreign],[track('a'),track('b')]),[track('a'),track('b')]);
  assert.equal(playable(track('a')),true); assert.equal(playable(foreign),false); assert.equal(playable(album('a')),false);
  assert.deepEqual(mergeItems(null,undefined),[]);
});
test('search displays catalog first, adds unique personal results in order',async()=>{
  const personal=deferred();const msgs=[];let updates=0;
  const s=new SearchSession(msg=>{msgs.push(msg);return msgs.length===1?Promise.resolve({result:[track('a')]}):personal.promise;},()=>updates++);
  const running=s.search('  Zürich & Musik  ');await flush();
  assert.deepEqual(msgs,[searchRequest('Zürich & Musik'),searchRequest('Zürich & Musik',true)]);
  assert.deepEqual(s.results,[track('a')]); assert.equal(s.following,true);
  personal.resolve({result:[track('a'),track('b')]});await running;
  assert.deepEqual(s.results,[track('a'),track('b')]);assert.equal(s.following,false);assert.ok(updates>=3);
});
test('new searches discard stale catalog and library responses',async()=>{
  const late=deferred();const library=deferred();
  const s=new SearchSession(msg=>msg.search_query==='old'?late.promise:msg.search_query==='first'&&msg.media_content_id.endsWith('library_search')?library.promise:Promise.resolve({result:[track(msg.search_query)]}),()=>{});
  const old=s.search('old');await s.search('new');late.resolve({result:[track('stale')]});await old;
  assert.deepEqual(s.results,[track('new')]);
  const first=s.search('first');await flush();await s.search('second');library.resolve({result:[track('stale')]});await first;
  assert.deepEqual(s.results,[track('second')]);
});
test('folder navigation retains personal matches and supports back',async()=>{
  const personal=deferred();const folder=album('album');
  const s=new SearchSession(msg=>msg.type==='media_source/browse_media'?Promise.resolve({title:'Album',children:[track('nested')]}):msg.media_content_id.endsWith('library_search')?personal.promise:Promise.resolve({result:[folder]}),()=>{});
  const search=s.search('album');await flush();await s.open(folder);assert.equal(s.folder,'Album');assert.deepEqual(s.visible,[track('nested')]);
  personal.resolve({result:[track('library')]});await search;assert.deepEqual(s.visible,[track('nested')]);s.back();assert.deepEqual(s.visible,[folder,track('library')]);
});
test('stale browse response is discarded on new query and on back',async()=>{
  const browse=deferred();const s=new SearchSession(msg=>msg.type==='media_source/browse_media'?browse.promise:Promise.resolve({result:[track('new')]}),()=>{});
  const opening=s.open(album('old'));s.back();browse.resolve({title:'Old',children:[track('old')]});await opening;
  assert.equal(s.stack.length,0);await s.search('new');assert.deepEqual(s.visible,[track('new')]);
});
test('errors keep catalog hits and clear busy flags without leaking error details',async()=>{
  const s=new SearchSession(msg=>msg.media_content_id.endsWith('library_search')||msg.type==='media_source/browse_media'?Promise.reject(new Error('secret')):Promise.resolve({result:[track('a')]}),()=>{});
  await s.search('a');assert.equal(s.partial,true);assert.equal(s.following,false);assert.deepEqual(s.results,[track('a')]);
  await s.open(album('b'));assert.equal(s.browsing,false);assert.doesNotMatch(s.browseError,/secret/);
  const broken=new SearchSession(()=>Promise.reject(new Error('secret')),()=>{});await broken.search('a');assert.equal(broken.loading,false);assert.doesNotMatch(broken.error,/secret/);
});
test('blank search resets and does not call server',async()=>{
  let calls=0;const s=new SearchSession(()=>{calls++;return Promise.resolve({result:[]});},()=>{});
  await s.search(' ');assert.equal(calls,0);assert.equal(s.query,'');assert.deepEqual(s.results,[]);
});

test('catalog-only search skips Apple-specific personal library request', async()=>{
  const messages=[];
  const session=new SearchSession(msg=>{messages.push(msg);return Promise.resolve({result:[track('a')]});},()=>{});
  await session.search('test',false);
  assert.deepEqual(messages,[searchRequest('test')]);
  assert.equal(session.following,false);
  assert.deepEqual(session.results,[track('a')]);
});

test('REST search and browse use HA authentication transport instead of WebSocket',async()=>{
  const calls=[];
  const hass={callApi:async(method,url)=>{calls.push([method,url]);return {result:[]};},callWS:()=>{throw Error('unknown_command');}};
  await requestCardAPI(hass,searchRequest('Zürich & Musik'));
  await requestCardAPI(hass,searchRequest('Zürich & Musik',true));
  const mediaId=source+'youtube_music/catalog/album%3Aexample?label=X%26Y';
  await requestCardAPI(hass,{type:'media_source/browse_media',media_content_id:mediaId});
  assert.deepEqual(calls.map(c=>c[0]),['GET','GET','GET']);
  const urls=calls.map(c=>new URL(c[1],'https://example.invalid/api/'));
  assert.equal(urls[0].pathname,'/api/sonos_web_bridge/card/search');
  assert.equal(urls[0].searchParams.get('q'),'Zürich & Musik');
  assert.equal(urls[0].searchParams.get('personal'),'0');
  assert.equal(urls[1].searchParams.get('personal'),'1');
  assert.equal(urls[2].pathname,'/api/sonos_web_bridge/card/browse');
  assert.equal(urls[2].searchParams.get('media_id'),mediaId);
  await assert.rejects(requestCardAPI(hass,{type:'media_source/browse_media',media_content_id:'media-source://other/album'}));
  assert.equal(calls.length,3);
});

test('queue beta opt-in is explicit, and only opaque server tokens allow a prepare', async()=>{
  const {queueable,prepareQueue,commitQueue}=await import('../custom_components/sonos_web_bridge/static/sonos-search-card.js');
  const calls=[];const hass={callApi:async(...args)=>{calls.push(args);return {}}};
  const item={media_content_id:source+'youtube_music/track/synthetic',media_class:'track',queue_token:'a'.repeat(43),can_play:false};
  assert.equal(normalizeConfig({}).queue_beta,false);
  assert.equal(normalizeConfig({queue_beta:true}).queue_beta,false);
  assert.equal(normalizeConfig({queue_beta:true,native_verify:false}).queue_beta,true);
  assert.equal(queueable(item),true);
  assert.equal(playable(item),false);
  assert.equal(queueable({...item,queue_token:'fake'}),false);
  assert.equal(queueable({...item,media_content_id:source+'track/synthetic'}),false);
  await requestCardAPI(hass,searchRequest('synthetic'),true);
  assert.match(calls[0][1],/queue_beta=1/);
  await prepareQueue(hass,item,'/synthetic/path');
  assert.deepEqual(calls[1],['POST','sonos_web_bridge/queue_beta/prepare',{track_token:'a'.repeat(43),queue_path:'/synthetic/path'}]);
  await assert.rejects(commitQueue(hass,'b'.repeat(43),false));
  assert.equal(calls.length,2);
  await commitQueue(hass,'b'.repeat(43),true);
  assert.deepEqual(calls[2],['POST','sonos_web_bridge/queue_beta/commit',{confirmation:'b'.repeat(43),confirmed_active:true}]);
});

test('queue dialog clears private input, requires active-queue checkbox and dispatches once', async()=>{
  const {SonosWebBridgeSearchCard}=await import('../custom_components/sonos_web_bridge/static/sonos-search-card.js');
  const card=Object.create(SonosWebBridgeSearchCard.prototype);
  const calls=[];const pending=deferred();
  Object.assign(card,{
    _queueEnabled:()=>true,_queueId:0,_queueBusy:false,
    _queueItem:{media_content_id:source+'youtube_music/track/synthetic',media_class:'track',queue_token:'a'.repeat(43)},
    _queuePath:{value:'/private/queue-path'},_queuePrepare:{},_queueCancel:{},_queueReview:{},_queueEntry:{},
    _queueCommit:{},_queueCheck:{},_queueChecked:{checked:false},
    _hass:{callApi:async(...args)=>{calls.push(args);if(args[1].endsWith('prepare')) return {status:'confirm_required',group:'Synthetic group',title:'Synthetic title',confirmation:'b'.repeat(43),expires_in:60};return pending.promise;}}
  });
  const preparing=card._prepareQueue();
  assert.equal(card._queuePath.value,'');
  await preparing;
  assert.equal(card._queueConfirmation,'b'.repeat(43));
  assert.match(card._queueReview.textContent,/Synthetic group/);
  assert.doesNotMatch(card._queueReview.textContent,/private\/queue-path/);
  await card._commitQueue();
  assert.equal(calls.length,1);
  card._queueChecked.checked=true;
  const committing=card._commitQueue();await card._commitQueue();
  assert.equal(calls.length,2);
  assert.equal(card._queueConfirmation,null);
  pending.resolve({status:'append_accepted'});await committing;
  assert.match(card._queueReview.textContent,/Wiedergabe nicht gestartet/);
});

test('native check uses selected player and query, and filters report fields', async()=>{
  const {requestNativeCheck,nativeReport,normalizeConfig}=await import('../custom_components/sonos_web_bridge/static/sonos-search-card.js');
  const calls=[];const hass={user:{is_admin:true},callApi:async(...args)=>{calls.push(args);return {}}};
  await requestNativeCheck(hass,'media_player.test',' Sample ');
  assert.deepEqual(calls,[['POST','sonos_web_bridge/native_verify',{entity_id:'media_player.test',query:'Sample'}]]);
  await assert.rejects(requestNativeCheck({...hass,user:{is_admin:false}},'media_player.test','Sample'));
  await assert.rejects(requestNativeCheck(hass,'light.test','Sample'));
  assert.equal(calls.length,1);
  assert.deepEqual(nativeReport({status:'object_mapping_matched',matched_tracks:1,playback_verified:false,uri:'PRIVATE',object_mapping:'exact'}),{status:'object_mapping_matched',matched_tracks:1,playback_verified:false,object_mapping:'exact'});
  assert.deepEqual(nativeReport({status:'PRIVATE',extension:'PRIVATE'}),{status:'request_failed'});
  assert.equal(normalizeConfig({queue_beta:true}).native_verify,false);
  assert.equal(normalizeConfig({native_verify:true}).native_verify,true);
  assert.equal(normalizeConfig({native_verify:false}).native_verify,false);
});

const {groupPlan, ensureGroup, GROUP_ALL, SonosWebBridgeSearchCard}=await import('../custom_components/sonos_web_bridge/static/sonos-search-card.js');
const A='media_player.room_a',B='media_player.room_b',C='media_player.room_c';
const player=(state,members)=>({state,attributes:{group_members:members}});
test('default group mode is enabled; manual queue and diagnostic UI are opt-in',()=>{
  const c=normalizeConfig({entities:[A,B]});
  assert.equal(c.group_all,true);assert.equal(c.native_verify,false);assert.equal(c.queue_beta,false);
  assert.equal(normalizeConfig({entities:[A,B],group_all:false}).group_all,false);
});
test('already grouped players use real coordinator and do not issue a join',async()=>{
  const states={[A]:player('playing',[B,A]),[B]:player('playing',[B,A])};
  assert.deepEqual(groupPlan(states,[A,B]),{coordinator:B,members:[],ready:true});
  const hass={states,callService:()=>assert.fail('unexpected join')};
  assert.equal(await ensureGroup(()=>hass,[A,B]),B);
});
test('group joins once, uses playing leader and waits for confirmation',async()=>{
  const calls=[];const hass={states:{[A]:player('idle',[A]),[B]:player('playing',[B])},callService:async(...args)=>calls.push(args)};
  let waits=0;
  const result=await ensureGroup(()=>hass,[A,B],async()=>{waits++;hass.states={[A]:player('playing',[B,A]),[B]:player('playing',[B,A])};});
  assert.equal(result,B);assert.equal(waits,1);
  assert.deepEqual(calls,[['media_player','join',{entity_id:B,group_members:[A]}]]);
});
test('group rejects unavailable, absent, contradictory and outsider members',()=>{
  for(const states of [
    {[A]:player('idle',[A]),[B]:player('unavailable',[B])},
    {[A]:player('idle',[A]),[B]:{state:'idle',attributes:{}}},
    {[A]:player('idle',[A,B]),[B]:player('idle',[B])},
    {[A]:player('idle',[A,C]),[B]:player('idle',[B])}
  ]) assert.throws(()=>groupPlan(states,[A,B]));
});
test('join not confirmed never triggers a retry or playback',async()=>{
  const calls=[];const hass={states:{[A]:player('idle',[A]),[B]:player('idle',[B])},callService:async(...args)=>calls.push(args)};
  await assert.rejects(ensureGroup(()=>hass,[A,B],async()=>{}),/group_not_confirmed/);
  assert.equal(calls.length,1);assert.equal(calls[0][1],'join');
});
test('existing playable result dispatched once to actual group coordinator',async()=>{
  const calls=[];const card=Object.create(SonosWebBridgeSearchCard.prototype);
  Object.assign(card,{_config:{entities:[A,B]},_hass:{states:{[A]:player('playing',[B,A]),[B]:player('playing',[B,A])},callService:async(...args)=>calls.push(args)},_player:GROUP_ALL,_playerAvailable:true,_playing:false,_actionId:0,_session:{searchId:1,navId:1},_renderResults:()=>{},_updatePlayers:()=>{}});
  await card._play(track('synthetic'));
  assert.deepEqual(calls,[['media_player','play_media',{entity_id:B,media_content_id:source+'track/synthetic',media_content_type:'audio/aac'}]]);
  await card._play({media_content_id:source+'youtube_music/track/synthetic',can_play:false});
  assert.equal(calls.length,1);
  await card._groupCurrent(true);
  assert.deepEqual(calls[1],['media_player','media_play',{entity_id:B}]);
});

test('native Play uses a separate opaque token and exact requested group, never a queue path',async()=>{
  const {requestNativePlay,directPlayable}=await import('../custom_components/sonos_web_bridge/static/sonos-search-card.js');
  const item={media_content_id:source+'youtube_music/track/synthetic',media_class:'track',play_token:'a'.repeat(43),can_play:false};
  const calls=[];
  const hass={user:{is_admin:true},callApi:async(...args)=>{calls.push(args);return {status:'native_mapping_unverified',verified_samples:1};}};
  assert.equal(directPlayable(item),true);
  assert.equal(directPlayable({...item,play_token:'wrong'}),false);
  await requestCardAPI(hass,searchRequest('synthetic'),false,true);
  assert.match(calls[0][1],/direct_play=1/);
  assert.doesNotMatch(calls[0][1],/queue_beta/);
  await requestNativePlay(hass,item,B,[A,B]);
  assert.deepEqual(calls[1],['POST','sonos_web_bridge/native_play',{track_token:'a'.repeat(43),entity_id:B,group_members:[A,B]}]);
  await assert.rejects(requestNativePlay({...hass,user:{is_admin:false}},item,B,[A,B]));
  assert.equal(calls.length,2);
});

test('native card Play refuses fallback or automatic retry when mapping is not verified',async()=>{
  const calls=[];
  const item={media_content_id:source+'youtube_music/track/synthetic',media_class:'track',play_token:'b'.repeat(43),can_play:false};
  const card=Object.create(SonosWebBridgeSearchCard.prototype);
  Object.assign(card,{_config:{entities:[A,B]},_hass:{user:{is_admin:true},states:{[A]:player('playing',[B,A]),[B]:player('playing',[B,A])},callApi:async(...args)=>{calls.push(args);return {status:'native_mapping_unverified',verified_samples:1};},callService:()=>assert.fail('unexpected playback service')},_player:GROUP_ALL,_playerAvailable:true,_playing:false,_actionId:0,_session:{searchId:1,navId:1},_renderResults:()=>{},_updatePlayers:()=>{}});
  await card._play(item);
  assert.match(card._notice,/1\/2/);
  assert.equal(card._noticeError,true);
  assert.equal(item.play_token,undefined);
  await card._play(item);
  assert.equal(calls.length,1);
});
