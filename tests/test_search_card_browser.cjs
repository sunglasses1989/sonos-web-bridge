/* Optional Chromium integration test, using only fictitious media data. */
const test=require('node:test');
const assert=require('node:assert/strict');
const http=require('node:http');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const js=fs.readFileSync(path.join(__dirname,'../custom_components/sonos_web_bridge/static/sonos-search-card.js'));
const html=`<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{font:14px system-ui;margin:20px;background:#f3f4f5;color:#202124;--primary-color:#176b65;--text-primary-color:white;--primary-text-color:#202124;--secondary-text-color:#636768;--divider-color:#dde1e2;--secondary-background-color:#edf1f1;--card-background-color:white}ha-card{display:block;max-width:620px;margin:auto;background:white;box-shadow:0 1px 5px #0002;border-radius:14px;}ha-icon{display:inline-block;font-size:16px;width:20px;height:20px}ha-icon:after{content:'·'}</style><sonos-web-bridge-search-card></sonos-web-bridge-search-card><script type="module">
import '/card.js';
const prefix='media-source://sonos_web_bridge/';
const track=(id,title)=>({media_content_id:prefix+'track/'+id,media_content_type:'audio/aac',media_class:'track',title,can_play:true,can_expand:false});
const album={media_content_id:prefix+'apple_music/library/resource/album',media_content_type:'music',media_class:'album',title:'Beispielalbum',can_play:false,can_expand:true};
const artist={media_content_id:prefix+'apple_music/library/resource/artist',media_class:'artist',title:'Beispielkünstler',can_expand:true};
const playlist={media_content_id:prefix+'apple_music/library/resource/playlist',media_class:'playlist',title:'Beispielplaylist',can_expand:true};
window.calls=[];window.connected=false;window.finishLibrary=null;
const card=document.querySelector('sonos-web-bridge-search-card');
card.setConfig({entities:['media_player.room_a','media_player.room_b']});
card.hass={states:{'media_player.room_a':{state:'idle',attributes:{friendly_name:'Wohnzimmer',group_members:['media_player.room_a']}},'media_player.room_b':{state:'idle',attributes:{friendly_name:'Büro',group_members:['media_player.room_b']}}},
callApi:async(method,url,body)=>{window.calls.push({method,url,body});if(method==='POST'){window.connected=true;return {authenticated:true,provider:'apple_music'};}if(url==='sonos_web_bridge/status')return {authenticated:window.connected,provider:'apple_music'};const u=new URL(url,'https://example.invalid/api/');if(u.pathname.endsWith('/card/browse'))return {title:'Beispielalbum',children:[track('nested','Albumtitel')]};if(u.searchParams.get('personal')==='1')return new Promise(resolve=>{window.finishLibrary=()=>resolve({result:[track('1','Beispieltitel'),track('2','Mediathektitel')]});});return {result:[track('1','Beispieltitel'),album,artist,playlist]};},
callWS:async()=>{throw Error('unknown_command');},
callService:async(domain,service,data)=>{window.calls.push({domain,service,data});if(service==='join'){const members=[data.entity_id,...data.group_members];const hass=card._hass;for(const id of members)hass.states[id].attributes.group_members=members;card.hass=hass;}}};
window.cardReady=true;
</script></html>`;
test('card works inline in Chromium: login, search, incremental results, filter, browse, play',async()=>{
  const server=http.createServer((req,res)=>{if(req.url==='/card.js'){res.writeHead(200,{'Content-Type':'application/javascript'});res.end(js);}else{res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});res.end(html);}});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  let browser;
  try {
    browser=await chromium.launch({headless:true,...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),args:['--no-sandbox']});
    const page=await browser.newPage({viewport:{width:780,height:880}});const errors=[];page.on('pageerror',err=>errors.push(err.message));
    await page.goto(`http://127.0.0.1:${server.address().port}`);await page.waitForFunction(()=>window.cardReady);
    const card=page.locator('sonos-web-bridge-search-card');
    await card.getByRole('button',{name:'Sonos anmelden'}).click();await card.getByText('Verbunden',{exact:true}).waitFor();
    assert.equal(await card.getByRole('combobox').inputValue(),'__all_sonos__');
    await card.getByRole('button',{name:'Lautsprecher jetzt gruppieren'}).click();
    await card.getByText('Lautsprecher gruppiert',{exact:true}).waitFor();
    const join=await page.evaluate(()=>window.calls.find(c=>c.service==='join'));
    assert.deepEqual(join,{domain:'media_player',service:'join',data:{entity_id:'media_player.room_a',group_members:['media_player.room_b']}});
    const input=card.getByRole('searchbox');await input.fill('Beispiel');await input.press('Enter');
    await card.getByRole('button',{name:'Abspielen: Beispieltitel'}).waitFor();
    assert.equal(await card.locator('.item').count(),4);
    await page.waitForFunction(()=>typeof window.finishLibrary==='function');await page.evaluate(()=>window.finishLibrary());
    await card.getByRole('button',{name:'Abspielen: Mediathektitel'}).waitFor();assert.equal(await card.locator('.item').count(),5);
    await card.getByRole('button',{name:'Alben',exact:true}).click();assert.equal(await card.locator('.item').count(),1);
    await card.getByRole('button',{name:'Öffnen: Beispielalbum'}).click();await card.getByRole('button',{name:'Abspielen: Albumtitel'}).waitFor();
    await card.getByRole('button',{name:'Abspielen: Albumtitel'}).click();
    await card.getByText('Wiedergabe an Sonos übergeben.').waitFor();
    const call=await page.evaluate(()=>window.calls.find(c=>c.service==='play_media'));
    assert.deepEqual(call,{domain:'media_player',service:'play_media',data:{entity_id:'media_player.room_a',media_content_id:'media-source://sonos_web_bridge/track/nested',media_content_type:'audio/aac'}});
    await card.getByRole('button',{name:'Zurück'}).click();await card.getByRole('button',{name:'Alle',exact:true}).click();assert.equal(await card.locator('.item').count(),5);
    assert.equal(page.context().pages().length,1);assert.equal(await page.locator('iframe').count(),0);
    assert.deepEqual(errors,[]);
    if(process.env.CARD_SCREENSHOT)await page.screenshot({path:process.env.CARD_SCREENSHOT});
    await page.setViewportSize({width:375,height:800});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),true);
    const size=await card.getByRole('searchbox').boundingBox();assert.ok(size.width>100);
    if(process.env.CARD_MOBILE_SCREENSHOT)await page.screenshot({path:process.env.CARD_MOBILE_SCREENSHOT});
  }finally{await browser?.close();await new Promise(resolve=>server.close(resolve));}
});
