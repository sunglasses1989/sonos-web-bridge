/** Sonos Web Bridge dashboard card — v0.3.2. No external dependencies. */
const PREFIX = 'media-source://sonos_web_bridge/';
const ROOT = `${PREFIX}music`;
const LIBRARY = `${ROOT}/library_search`;
const CLASSES = { track: 'Titel', album: 'Album', artist: 'Künstler', playlist: 'Playlist', directory: 'Ordner', app: 'Quelle' };
const FILTERS = [['all','Alle'], ['track','Titel'], ['album','Alben'], ['artist','Künstler'], ['playlist','Playlists']];
const ENTITY = /^media_player\.[a-z0-9_]+$/;
const safeItems = items => Array.isArray(items) ? items.filter(item => item && typeof item.media_content_id === 'string' && item.media_content_id.startsWith(PREFIX)) : [];
export function mergeItems(first, second) {
  const seen = new Set();
  return [...safeItems(first), ...safeItems(second)].filter(item => {
    if (seen.has(item.media_content_id)) return false;
    seen.add(item.media_content_id);
    return true;
  });
}
export function normalizeConfig(config) {
  const entities = config.entities ?? (config.entity ? [config.entity] : []);
  if (!Array.isArray(entities) || entities.some(entity => typeof entity !== 'string' || !ENTITY.test(entity))) {
    throw new Error('entity oder entities muss gültige media_player-Entitäten enthalten.');
  }
  return { title: typeof config.title === 'string' ? config.title : 'Sonos Suche', entities: [...new Set(entities)] };
}
export function searchRequest(query, personal = false) {
  return { type: 'media_source/search_media', media_content_id: personal ? LIBRARY : ROOT, search_query: query };
}
export function requestCardAPI(hass, message) {
  if (message.type === 'media_source/search_media' && [ROOT, LIBRARY].includes(message.media_content_id)) {
    return hass.callApi('GET', 'sonos_web_bridge/card/search?' + new URLSearchParams({
      q: message.search_query, personal: message.media_content_id === LIBRARY ? '1' : '0'
    }).toString());
  }
  if (message.type === 'media_source/browse_media' && message.media_content_id.startsWith(PREFIX)) {
    return hass.callApi('GET', 'sonos_web_bridge/card/browse?' + new URLSearchParams({
      media_id: message.media_content_id
    }).toString());
  }
  return Promise.reject(new Error('Unsupported dashboard request'));
}
export function playable(item) {
  return item?.can_play === true && typeof item.media_content_id === 'string' && item.media_content_id.startsWith(`${PREFIX}track/`);
}
function thumbUrl(path) {
  if (typeof path !== 'string') return '';
  if (/^\/api\/sonos_web_bridge\//.test(path)) return path;
  try { const url = new URL(path); return url.protocol === 'https:' && !url.username && !url.password ? url.href : ''; } catch { return ''; }
}
function node(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}
function icon(name) { const el = node('ha-icon'); el.setAttribute('icon', name); el.setAttribute('aria-hidden', 'true'); return el; }

/** Independent request and navigation state; no account or media data is persisted. */
export class SearchSession {
  constructor(request, change) {
    this.request = request;
    this.change = change;
    this.searchId = 0;
    this.navId = 0;
    this.reset();
  }
  reset() {
    this.searchId++; this.navId++;
    this.query = ''; this.results = []; this.stack = [];
    this.loading = false; this.following = false; this.browsing = false;
    this.error = ''; this.partial = false; this.browseError = '';
  }
  async search(raw, personal = true) {
    const query = raw.trim();
    this.reset();
    this.query = query;
    if (!query) { this.change(); return; }
    const id = this.searchId;
    this.loading = true; this.change();
    try {
      const first = await this.request(searchRequest(query));
      if (id !== this.searchId) return;
      if (!Array.isArray(first?.result)) throw new Error('Invalid search response');
      this.results = mergeItems([], first.result);
      this.loading = false; this.following = personal; this.change();
      if (!personal) return;
    } catch {
      if (id !== this.searchId) return;
      this.loading = false; this.error = 'Suche fehlgeschlagen. Bitte erneut versuchen.';
      this.change(); return;
    }
    try {
      const second = await this.request(searchRequest(query, true));
      if (id !== this.searchId) return;
      if (!Array.isArray(second?.result)) throw new Error('Invalid library response');
      this.results = mergeItems(this.results, second.result);
    } catch {
      if (id !== this.searchId) return;
      this.partial = true;
    } finally {
      if (id === this.searchId) { this.following = false; this.change(); }
    }
  }
  async open(item) {
    if (!item?.can_expand || !safeItems([item]).length || this.browsing) return;
    const id = ++this.navId;
    this.browsing = true; this.browseError = ''; this.change();
    try {
      const result = await this.request({ type: 'media_source/browse_media', media_content_id: item.media_content_id });
      if (id !== this.navId) return;
      if (!Array.isArray(result?.children)) throw new Error('Invalid browse response');
      this.stack.push({ title: String(result.title || item.title || 'Ordner'), results: mergeItems([], result.children) });
    } catch {
      if (id === this.navId) this.browseError = 'Ordner konnte nicht geladen werden. Bitte erneut versuchen.';
    } finally {
      if (id === this.navId) { this.browsing = false; this.change(); }
    }
  }
  back() {
    this.navId++;
    if (!this.browsing) this.stack.pop();
    this.browsing = false; this.browseError = ''; this.change();
  }
  get visible() { return this.stack.at(-1)?.results ?? this.results; }
  get folder() { return this.stack.at(-1)?.title ?? ''; }
}

const STYLE = `
:host{display:block;color:var(--primary-text-color);font:inherit} *{box-sizing:border-box} [hidden]{display:none!important} ha-card{overflow:hidden}
.content{padding:16px;display:grid;gap:14px}.heading{display:flex;align-items:center;justify-content:space-between;gap:12px}.heading h2{font-size:20px;line-height:1.25;font-weight:500;margin:0}.source{font-size:12px;color:var(--secondary-text-color);margin-top:3px}.status{font-size:12px;color:var(--secondary-text-color);display:flex;gap:6px;align-items:center;text-align:right}.dot{width:8px;height:8px;border-radius:50%;background:var(--secondary-text-color);flex:none}.dot.on{background:var(--success-color,#42a660)}.dot.off{background:var(--warning-color,#e99a2d)}
label{font-size:12px;color:var(--secondary-text-color);display:block;margin-bottom:5px} button,input,select{font:inherit;color:inherit} button{cursor:pointer} button:disabled{cursor:default;opacity:.45} input,select{width:100%;min-width:0;border:1px solid var(--divider-color,#8886);border-radius:10px;background:var(--card-background-color);padding:11px;outline:none} button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--primary-color);outline-offset:2px} .form{display:flex;gap:8px;align-items:stretch}.form input{flex:1;min-width:0}.btn{border:0;border-radius:10px;background:var(--primary-color,#03a9f4);color:var(--text-primary-color,#fff);padding:0 14px;display:inline-flex;align-items:center;justify-content:center;gap:7px;min-height:44px;font-weight:500}.btn.secondary{background:var(--secondary-background-color,#8882);color:var(--primary-text-color)}.btn ha-icon{--mdc-icon-size:19px}.session-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.session-actions[hidden],.filters[hidden],.navigation[hidden],.list[hidden],.message[hidden]{display:none}
.filters{display:flex;gap:6px;flex-wrap:wrap}.chip{border:1px solid var(--divider-color,#8886);border-radius:20px;background:transparent;padding:7px 12px;font-size:13px;min-height:34px;white-space:nowrap}.chip[aria-pressed=true]{background:var(--primary-color,#03a9f4);border-color:transparent;color:var(--text-primary-color,#fff);font-weight:500}.navigation{display:flex;align-items:center;gap:8px;min-width:0}.navigation .label{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:500}.back{background:none;border:0;border-radius:8px;padding:7px;display:flex;align-items:center;gap:5px;font-size:13px}.back:hover,.item:hover:not(:disabled){background:var(--secondary-background-color,#8881)}
.message{color:var(--secondary-text-color);font-size:13px;line-height:1.5}.message.error{color:var(--error-color,#b3261e)}.message.success{color:var(--success-color,#268344)}.list{max-height:420px;overflow:auto;overscroll-behavior:contain;display:flex;flex-direction:column;gap:2px;scrollbar-width:thin}.item{display:flex;align-items:center;gap:11px;width:100%;text-align:left;border:0;background:transparent;padding:8px 5px;border-bottom:1px solid var(--divider-color,#8883);min-height:60px;border-radius:6px}.item:last-child{border-bottom:0}.art{display:grid;place-items:center;width:44px;height:44px;flex:0 0 44px;border-radius:8px;background:var(--secondary-background-color,#8882);position:relative;overflow:hidden;color:var(--secondary-text-color)}.art img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}.meta{flex:1;min-width:0;display:grid;gap:4px}.name,.kind{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.name{font-size:14px;font-weight:500}.kind{font-size:12px;color:var(--secondary-text-color)}.action{display:grid;place-items:center;width:36px;height:36px;flex:none;border-radius:50%;background:var(--secondary-background-color,#8882);color:var(--primary-text-color)}.action.play{color:var(--primary-color,#03a9f4)}.action ha-icon{--mdc-icon-size:20px}.count{font-size:12px;color:var(--secondary-text-color);margin-left:auto;flex:none}
@media(max-width:420px){.content{padding:12px;gap:12px}.form .btn{padding:0 11px}.search-text{display:none}.heading h2{font-size:18px}.status{font-size:11px}.chip{padding:7px 9px}.item{gap:8px}}
`;

export class SonosWebBridgeSearchCard extends HTMLElement {
  constructor() {
    super(); this.attachShadow({mode:'open'});
    this._filter = 'all'; this._player = ''; this._playing = false;
    this._status = 'loading'; this._statusId = 0; this._actionId = 0; this._notice = '';
    this._provider = ''; this._personalLibrary = true;
    this._session = new SearchSession(msg => requestCardAPI(this._hass, msg), () => this._renderResults());
  }
  static getStubConfig() { return { entities: [] }; }
  setConfig(config) {
    this._config = normalizeConfig(config);
    if (!this._config.entities.includes(this._player)) this._player = this._config.entities[0] ?? '';
    this._mount(); this._updatePlayers(); this._renderStatus(); this._renderResults();
  }
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    this._updatePlayers();
    if (first && this.isConnected) this._refreshStatus();
  }
  getCardSize() { return this._session.visible.length ? 8 : 4; }
  getGridOptions() { return { columns: 12, rows: 'auto', min_columns: 6 }; }
  connectedCallback() { if (this._hass) this._refreshStatus(); }
  disconnectedCallback() { this._statusId++; this._actionId++; this._session.reset(); this._playing = false; this._loginBusy = false; this._notice = ''; if (this._mounted) { this._input.value = ''; this._renderResults(); } }
  _mount() {
    if (this._mounted) { this._heading.textContent = this._config.title; return; }
    this._mounted = true;
    // This is a fixed template; all user/Sonos values are inserted via textContent.
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div class="content">
      <div class="heading"><div><h2></h2><div class="source">Musik über Sonos</div></div><div class="status" role="status"><span class="dot"></span><span class="status-label"></span></div></div>
      <div class="session-actions" hidden><button class="btn secondary login" type="button">Sonos anmelden</button><button class="btn secondary retry" type="button">Verbindung prüfen</button></div>
      <div><label for="player">Wiedergabe auf</label><select id="player" aria-label="Sonos Lautsprecher"></select></div>
      <form class="form" role="search"><input type="search" placeholder="Titel, Künstler, Album …" aria-label="Musik suchen" maxlength="200" autocomplete="off"><button class="btn search" type="submit" aria-label="Suchen"><ha-icon icon="mdi:magnify" aria-hidden="true"></ha-icon><span class="search-text">Suchen</span></button></form>
      <div class="filters" aria-label="Suchergebnisse filtern" hidden></div>
      <div class="navigation" hidden><button class="back" type="button"><ha-icon icon="mdi:arrow-left" aria-hidden="true"></ha-icon>Zurück</button><span class="label"></span><span class="count"></span></div>
      <div class="message summary" role="status" aria-live="polite"></div><div class="message notice" role="status" hidden></div>
      <div class="list" aria-label="Suchergebnisse" hidden></div>
      </div></ha-card>`;
    const $ = sel => this.shadowRoot.querySelector(sel);
    this._heading=$('h2'); this._heading.textContent=this._config.title;
    this._select=$('select'); this._input=$('input'); this._summary=$('.summary'); this._list=$('.list');
    this._filters=$('.filters'); this._navigation=$('.navigation'); this._navLabel=$('.navigation .label'); this._count=$('.count');
    this._source=$('.source'); this._statusLabel=$('.status-label'); this._dot=$('.dot'); this._sessionActions=$('.session-actions'); this._login=$('.login'); this._retry=$('.retry'); this._noticeEl=$('.notice');
    this._select.addEventListener('change', () => { this._player = this._select.value; this._notice = ''; this._updatePlayers(); this._renderResults(); });
    $('form').addEventListener('submit', e => { e.preventDefault(); this._submit(); });
    $('.back').addEventListener('click', () => { this._notice=''; this._session.back(); });
    this._login.addEventListener('click', () => this._manualLogin());
    this._retry.addEventListener('click', () => this._refreshStatus());
    FILTERS.forEach(([key,label]) => {
      const b = node('button','chip',label); b.type='button'; b.dataset.filter=key;
      b.addEventListener('click', () => { this._filter=key; this._list.scrollTop=0; this._renderResults(); });
      this._filters.append(b);
    });
  }
  _updatePlayers() {
    if (!this._mounted || !this._config) return;
    const states = this._hass?.states ?? {};
    const options = this._config.entities.map(id => ({id, name: states[id]?.attributes?.friendly_name ?? id, available: Boolean(states[id]) && !['unavailable','unknown'].includes(states[id].state)}));
    const signature = JSON.stringify(options);
    if (signature !== this._playerSignature) {
      this._playerSignature=signature;
      this._select.replaceChildren();
      if (!options.length) { const o=node('option', '', 'Sonos-Entität in Karten-YAML konfigurieren'); o.value=''; this._select.append(o); }
      for (const option of options) { const o=node('option','',option.name + (option.available?'':' (nicht verfügbar)')); o.value=option.id; this._select.append(o); }
    }
    this._select.value=this._player;
    this._select.disabled=!options.length;
    const available=options.some(o=>o.id===this._player && o.available);
    if (available !== this._playerAvailable) { this._playerAvailable=available; this._renderResults(); }
  }
  async _refreshStatus() {
    if (!this._hass?.callApi || this._loginBusy) return;
    const id=++this._statusId;
    this._status='loading'; this._renderStatus();
    try {
      const result=await this._hass.callApi('GET','sonos_web_bridge/status');
      if (id===this._statusId) this._applyStatus(result);
    } catch { if (id===this._statusId) this._status='error'; }
    if (id===this._statusId) this._renderStatus();
  }
  async _manualLogin() {
    if (this._status!=='off' || this._loginBusy) return;
    const id=++this._statusId;
    this._loginBusy=true; this._status='loading'; this._notice=''; this._renderStatus(); this._renderResults();
    try {
      // Only stored integration credentials are used. No credential fields or browser storage.
      const result=await this._hass.callApi('POST','sonos_web_bridge/login',{});
      if (id===this._statusId) { this._applyStatus(result); if (this._status==='off') throw new Error(); }
    } catch { if (id===this._statusId) { this._status='off'; this._notice='Anmeldung fehlgeschlagen. Sonos-Zugangsdaten in der Integration prüfen.'; this._noticeError=true; } }
    finally { if (id===this._statusId) { this._loginBusy=false; this._renderStatus(); this._renderResults(); } }
  }
  _applyStatus(result) {
    this._status=result?.authenticated?'on':'off';
    this._provider=result?.provider==='youtube_music'?'YouTube Music':result?.provider==='apple_music'||result?.apple_music?.serviceId?'Apple Music':'';
    this._personalLibrary=result?.personal_library!==false;
  }
  _renderStatus() {
    if (!this._mounted) return;
    this._source.textContent=this._provider?this._provider+' über Sonos':'Musik über Sonos';
    this._statusLabel.textContent=({loading:'Verbindung wird geprüft',on:'Verbunden',off:'Anmeldung nötig',error:'Bridge nicht erreichbar'})[this._status];
    this._dot.className=`dot ${this._status==='on'?'on':this._status==='off'||this._status==='error'?'off':''}`;
    this._sessionActions.hidden=!['off','error'].includes(this._status);
    this._login.hidden=this._status!=='off'; this._retry.hidden=this._status!=='error';
  }
  async _submit() {
    if (!this._hass) return;
    this._filter='all'; this._notice=''; this._list.scrollTop=0;
    const running=this._session.search(this._input.value, this._personalLibrary);
    const id=this._session.searchId;
    await running;
    if (id===this._session.searchId && this.isConnected) this._refreshStatus();
  }
  async _play(item) {
    if (!playable(item) || !this._playerAvailable || this._playing) return;
    const id=++this._actionId; const searchId=this._session.searchId; const navId=this._session.navId; const player=this._player;
    this._playing=true; this._notice='Wiedergabe wird angefordert …'; this._noticeError=false; this._renderResults();
    try {
      // Standard HA path, same media-source identifier as the native media browser.
      await this._hass.callService('media_player','play_media',{entity_id:player,media_content_id:item.media_content_id,media_content_type:item.media_content_type || 'audio/aac'});
      if (id===this._actionId && searchId===this._session.searchId && navId===this._session.navId && player===this._player) this._notice='Wiedergabe an Sonos übergeben.';
    } catch { if (id===this._actionId && searchId===this._session.searchId && navId===this._session.navId && player===this._player) { this._notice='Wiedergabe fehlgeschlagen. Sonos und Verbindung prüfen.'; this._noticeError=true; } }
    finally { if (id===this._actionId) { this._playing=false; this._renderResults(); } }
  }
  _renderResults() {
    if (!this._mounted) return;
    const s=this._session; const folder=s.stack.length>0;
    this._filters.hidden=!s.query||folder;
    for (const c of this._filters.children) c.setAttribute('aria-pressed',String(c.dataset.filter===this._filter));
    this._navigation.hidden=!folder&&!s.browsing;
    this._navLabel.textContent=s.folder || 'Ordner wird geöffnet';
    const items=s.visible.filter(item=>folder||this._filter==='all'||item.media_class===this._filter);
    this._count.textContent=String(items.length);
    let summary=''; let error=false;
    if (s.browseError) { summary=s.browseError; error=true; }
    else if (s.browsing) summary='Ordner wird geladen …';
    else if (folder) summary=items.length?'': 'Keine Einträge vorhanden.';
    else if (!s.query) summary=this._provider==='YouTube Music'?'Suchbegriff eingeben, um YouTube Music zu durchsuchen.':'Suchbegriff eingeben, um deinen Musikdienst zu durchsuchen.';
    else if (s.loading) summary='Suche läuft …';
    else if (s.error) { summary=s.error; error=true; }
    else if (s.following) summary=`${items.length} Treffer für „${s.query}“ · Mediathek wird ergänzt …`;
    else if (s.partial) summary=`${items.length} Treffer für „${s.query}“ · Mediathek konnte nicht vollständig geladen werden.`;
    else if (!items.length) summary=`Keine Treffer für „${s.query}“.`;
    else summary=`${items.length} Treffer für „${s.query}“`;
    if (this._provider==='YouTube Music' && items.length && !s.loading) summary += ' · Wiedergabe wird noch geprüft.';
    this._summary.textContent=summary; this._summary.hidden=!summary; this._summary.className=`message summary${error?' error':''}`;
    this._noticeEl.textContent=this._notice; this._noticeEl.hidden=!this._notice; this._noticeEl.className=`message notice${this._noticeError?' error':''}`;
    // Preserve keyboard focus and scroll when asynchronous personal matches arrive.
    const active=this.shadowRoot.activeElement?.dataset?.itemId;
    const scroll=this._list.scrollTop;
    this._list.replaceChildren(); this._list.hidden=!items.length;
    for (const item of items) {
      const canPlay=playable(item); const canExpand=Boolean(item.can_expand);
      const row=node('button','item'); row.type='button'; row.dataset.itemId=item.media_content_id;
      const title=String(item.title||'Unbekannter Titel');
      row.disabled=s.browsing||(!canExpand&&(!canPlay||!this._playerAvailable||this._playing));
      row.setAttribute('aria-label',`${canPlay?'Abspielen':canExpand?'Öffnen':'Nicht verfügbar'}: ${title}`);
      const art=node('span','art'); art.append(icon(({track:'mdi:music',album:'mdi:album',artist:'mdi:account-music',playlist:'mdi:playlist-music'})[item.media_class]||'mdi:folder-music'));
      const url=thumbUrl(item.thumbnail);
      if (url) { const img=node('img'); img.alt=''; img.loading='lazy'; img.referrerPolicy='no-referrer'; img.addEventListener('error',()=>img.remove(),{once:true}); img.src=url; art.append(img); }
      const meta=node('span','meta'); const name=node('span','name',title); name.title=title;
      meta.append(name,node('span','kind',CLASSES[item.media_class]||'Musik'));
      const action=node('span',`action${canPlay?' play':''}`); action.append(icon(canPlay?'mdi:play':canExpand?'mdi:chevron-right':'mdi:minus'));
      row.append(art,meta,action);
      row.addEventListener('click',()=>{ this._notice=''; if (canExpand) { this._list.scrollTop=0; this._session.open(item); } else if (canPlay) this._play(item); });
      this._list.append(row);
      if (active===item.media_content_id && !row.disabled) row.focus({preventScroll:true});
    }
    this._list.scrollTop=scroll;
  }
}
if (!customElements.get('sonos-web-bridge-search-card')) customElements.define('sonos-web-bridge-search-card',SonosWebBridgeSearchCard);
window.customCards = window.customCards || [];
if (!window.customCards.some(card => card.type === 'sonos-web-bridge-search-card')) window.customCards.push({ type:'sonos-web-bridge-search-card', name:'Sonos Web Bridge – Suche', description:'Verknüpften Musikdienst direkt im Dashboard durchsuchen.', preview:false });
