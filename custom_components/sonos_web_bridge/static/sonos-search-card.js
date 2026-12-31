/** Sonos Web Bridge dashboard card — v0.3.3-dev group control. No external dependencies. */
const PREFIX = 'media-source://sonos_web_bridge/';
const ROOT = `${PREFIX}music`;
const LIBRARY = `${ROOT}/library_search`;
const CLASSES = { track: 'Titel', album: 'Album', artist: 'Künstler', playlist: 'Playlist', directory: 'Ordner', app: 'Quelle' };
const FILTERS = [['all','Alle'], ['track','Titel'], ['album','Alben'], ['artist','Künstler'], ['playlist','Playlists']];
const ENTITY = /^media_player\.[a-z0-9_]+$/;
export const GROUP_ALL = '__all_sonos__';
const isAvailable = state => Boolean(state) && !['unavailable','unknown'].includes(state.state);
// HA exposes the coordinator first in Sonos group_members. A group with
// non-selected rooms is never silently modified or used for playback.
export function groupPlan(states, entities) {
  if (!Array.isArray(entities) || entities.length < 2 || entities.length > 32 ||
      new Set(entities).size !== entities.length || entities.some(id=>typeof id!=='string'||!ENTITY.test(id)||!isAvailable(states?.[id]))) throw new Error('group_unavailable');
  const groups=entities.map(id=>{
    const members=states[id].attributes?.group_members;
    if (!Array.isArray(members)||!members.length||!members.includes(id)||
        new Set(members).size!==members.length||members.some(member=>!entities.includes(member))) throw new Error('group_unverified');
    return members;
  });
  // Verify each reported group is internally consistent before changing topology.
  for (const members of groups) for (const id of members) {
    const other=groups[entities.indexOf(id)];
    if (members[0]!==other[0]||members.length!==other.length||members.some(m=>!other.includes(m))) throw new Error('group_unverified');
  }
  if (groups[0].length===entities.length) return {coordinator:groups[0][0],members:[],ready:true};
  // Preserve already playing content when grouping separate rooms.
  const leader=entities.find(id=>states[id].state==='playing')??entities.find(id=>states[id].state==='paused')??entities[0];
  const coordinator=groups[entities.indexOf(leader)][0];
  const members=entities.filter(id=>!groups[entities.indexOf(leader)].includes(id));
  return {coordinator,members,ready:false};
}
export async function ensureGroup(getHass, entities, wait=ms=>new Promise(resolve=>setTimeout(resolve,ms))) {
  let plan=groupPlan(getHass().states,entities);
  if (plan.ready) return plan.coordinator;
  const coordinator=plan.coordinator;
  // A join is a single HA-authorized action; never retry a write.
  await getHass().callService('media_player','join',{entity_id:coordinator,group_members:plan.members});
  for (let i=0;i<40;i++) {
    try { plan=groupPlan(getHass().states,entities); if(plan.ready && plan.coordinator===coordinator) return coordinator; }
    catch { /* HA state events may arrive individually. */ }
    await wait(250);
  }
  throw new Error('group_not_confirmed');
}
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
  return { title: typeof config.title === 'string' ? config.title : 'Sonos Suche', entities: [...new Set(entities)], queue_beta: config.queue_beta === true && config.native_verify === false, native_verify: config.native_verify === true, group_all: config.group_all !== false };
}
export function searchRequest(query, personal = false) {
  return { type: 'media_source/search_media', media_content_id: personal ? LIBRARY : ROOT, search_query: query };
}
export function requestCardAPI(hass, message, queueBeta = false, directPlay = false) {
  const optIn = queueBeta === true ? {queue_beta:'1'} : directPlay===true ? {direct_play:'1'} : {};
  if (message.type === 'media_source/search_media' && [ROOT, LIBRARY].includes(message.media_content_id)) {
    return hass.callApi('GET', 'sonos_web_bridge/card/search?' + new URLSearchParams({
      q: message.search_query, personal: message.media_content_id === LIBRARY ? '1' : '0', ...optIn
    }).toString());
  }
  if (message.type === 'media_source/browse_media' && message.media_content_id.startsWith(PREFIX)) {
    return hass.callApi('GET', 'sonos_web_bridge/card/browse?' + new URLSearchParams({
      media_id: message.media_content_id, ...optIn
    }).toString());
  }
  return Promise.reject(new Error('Unsupported dashboard request'));
}
export function requestNativeCheck(hass, player, query) {
  if (hass?.user?.is_admin!==true || typeof player!=='string' || !ENTITY.test(player) || typeof query!=='string' || !query.trim() || query.length>200) return Promise.reject(new Error('Invalid native check'));
  return hass.callApi('POST','sonos_web_bridge/native_verify',{entity_id:player,query:query.trim()});
}
const NATIVE_STATUS=new Set(['no_eligible_tracks','object_mapping_matched','ambiguous_match','no_object_match','unverified','invalid_player','player_not_playing_or_not_sonos','native_address_unavailable','native_metadata_invalid','native_track_missing','native_read_failed','session_changed','player_changed','provider_unavailable','invalid_request','admin_required','request_failed']);
export function nativeReport(value) {
  const report={status:NATIVE_STATUS.has(value?.status)?value.status:'request_failed'};
  for (const k of ['eligible_tracks','matched_tracks']) if (Number.isInteger(value?.[k]) && value[k]>=0 && value[k]<=100) report[k]=value[k];
  for (const k of ['scheme_verified','resource_uri_matches','parameter_set_verified','numeric_parameters','service_id_matches','account_id_matches','playback_verified']) if (typeof value?.[k]==='boolean') report[k]=value[k];
  if (['unverified','exact','exact_with_known_extension'].includes(value?.object_mapping)) report.object_mapping=value.object_mapping;
  if (['.mp4','.m4a','.mp3','.aac','.flac','.ogg'].includes(value?.extension)) report.extension=value.extension;
  return report;
}
export function playable(item) {
  return item?.can_play === true && typeof item.media_content_id === 'string' && item.media_content_id.startsWith(`${PREFIX}track/`);
}
export function directPlayable(item) {
  return item?.media_class==='track' && typeof item.media_content_id==='string'
    && item.media_content_id.startsWith(PREFIX+'youtube_music/track/')
    && typeof item.play_token==='string' && /^[A-Za-z0-9_-]{43}$/.test(item.play_token);
}
export function requestNativePlay(hass,item,player,members=[player]) {
  if (hass?.user?.is_admin!==true||!directPlayable(item)||typeof player!=='string'||!ENTITY.test(player)||!Array.isArray(members)||!members.includes(player)||members.some(id=>!ENTITY.test(id))) return Promise.reject(new Error('invalid_request'));
  return hass.callApi('POST','sonos_web_bridge/native_play',{track_token:item.play_token,entity_id:player,group_members:members});
}
export function queueable(item) {
  return item?.media_class === 'track' && typeof item.media_content_id === 'string' && item.media_content_id.startsWith(PREFIX+'youtube_music/track/')
    && typeof item.queue_token === 'string' && /^[A-Za-z0-9_-]{43}$/.test(item.queue_token);
}
export function prepareQueue(hass, item, path) {
  if (!queueable(item) || typeof path !== 'string' || !path || path.length > 4096) return Promise.reject(new Error('Invalid queue selection'));
  return hass.callApi('POST','sonos_web_bridge/queue_beta/prepare',{track_token:item.queue_token,queue_path:path});
}
export function commitQueue(hass, confirmation, confirmedActive) {
  if (confirmedActive !== true || typeof confirmation !== 'string' || !/^[A-Za-z0-9_-]{43}$/.test(confirmation)) return Promise.reject(new Error('Confirmation required'));
  return hass.callApi('POST','sonos_web_bridge/queue_beta/commit',{confirmation,confirmed_active:true});
}
const QUEUE_CODES = new Set(['admin_required','invalid_request','invalid_queue_path','invalid_token','expired_or_unknown','session_unavailable','session_changed','track_expired','group_read_failed','group_schema_unverified','group_not_found','queue_read_failed','queue_schema_unverified','confirmation_required','group_or_queue_changed','append_unconfirmed','request_failed']);
function queueErrorCode(error) {
  const code=error?.body?.status ?? error?.data?.status ?? error?.status;
  return QUEUE_CODES.has(code)?' ('+code+')':'';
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
.player-field .group-current,.player-field .resume-current{width:100%;margin-top:8px}.player-field .group-status{margin-top:6px}.native-panel{display:grid;gap:8px}.native-panel pre{white-space:pre-wrap;overflow-wrap:anywhere;margin:0}.queue-panel{display:grid;gap:10px;border:1px solid var(--divider-color,#8886);border-radius:12px;padding:12px}.queue-panel .queue-title{font-weight:500;overflow-wrap:anywhere}.queue-panel .queue-review{overflow-wrap:anywhere}.queue-actions{display:flex;gap:8px;flex-wrap:wrap}.queue-check{display:flex;align-items:flex-start;gap:8px;color:inherit;font-size:13px}.queue-check input{width:18px;height:18px;flex:none;margin:1px 0}.queue-panel input[type=password]{font-size:13px}
@media(max-width:420px){.content{padding:12px;gap:12px}.form .btn{padding:0 11px}.search-text{display:none}.heading h2{font-size:18px}.status{font-size:11px}.chip{padding:7px 9px}.item{gap:8px}}
`;

export class SonosWebBridgeSearchCard extends HTMLElement {
  constructor() {
    super(); this.attachShadow({mode:'open'});
    this._filter = 'all'; this._player = ''; this._playing = false;
    this._status = 'loading'; this._statusId = 0; this._actionId = 0; this._notice = '';
    this._provider = ''; this._personalLibrary = true; this._queueId=0; this._queueItem=null; this._queueConfirmation=null; this._queueBusy=false; this._nativeBusy=false; this._nativeId=0; this._nativeReport=null;
    this._session = new SearchSession(msg => requestCardAPI(this._hass, msg, this._queueOptIn(), this._hass?.user?.is_admin===true), () => this._renderResults());
  }
  static getStubConfig() { return { entities: [] }; }
  setConfig(config) {
    this._actionId++; this._playing=false; this._config = normalizeConfig(config);
    this._clearQueue(); this._clearNative();
    if (this._config.group_all && this._config.entities.length>1) this._player=GROUP_ALL;
    else if (!this._config.entities.includes(this._player)) this._player=this._config.entities[0]??'';
    this._mount(); this._updatePlayers(); this._renderStatus(); this._renderResults();
  }
  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (!this._queueOptIn() && this._queueItem) this._clearQueue();
    if (!this._nativeEnabled() && this._nativeReport) this._clearNative();
    this._updatePlayers();
    if (first && this.isConnected) this._refreshStatus();
  }
  getCardSize() { return this._session.visible.length ? 8 : 4; }
  getGridOptions() { return { columns: 12, rows: 'auto', min_columns: 6 }; }
  connectedCallback() { if (this._hass) this._refreshStatus(); }
  disconnectedCallback() { this._clearQueue(); this._clearNative(); this._statusId++; this._actionId++; this._session.reset(); this._playing = false; this._loginBusy = false; this._notice = ''; if (this._mounted) { this._input.value = ''; this._renderResults(); } }
  _mount() {
    if (this._mounted) { this._heading.textContent = this._config.title; return; }
    this._mounted = true;
    // This is a fixed template; all user/Sonos values are inserted via textContent.
    this.shadowRoot.innerHTML = `<style>${STYLE}</style><ha-card><div class="content">
      <div class="heading"><div><h2></h2><div class="source">Musik über Sonos</div></div><div class="status" role="status"><span class="dot"></span><span class="status-label"></span></div></div>
      <div class="session-actions" hidden><button class="btn secondary login" type="button">Sonos anmelden</button><button class="btn secondary retry" type="button">Verbindung prüfen</button></div>
      <div class="player-field"><label for="player">Wiedergabe auf</label><select id="player" aria-label="Sonos Lautsprecher"></select><button class="btn secondary group-current" type="button" hidden>Lautsprecher jetzt gruppieren</button><button class="btn secondary resume-current" type="button" hidden>▶ Aktuelle Sonos-Wiedergabe fortsetzen</button><div class="message group-status" role="status" hidden></div></div>
      <form class="form" role="search"><input type="search" placeholder="Titel, Künstler, Album …" aria-label="Musik suchen" maxlength="200" autocomplete="off"><button class="btn search" type="submit" aria-label="Suchen"><ha-icon icon="mdi:magnify" aria-hidden="true"></ha-icon><span class="search-text">Suchen</span></button></form>
      <div class="filters" aria-label="Suchergebnisse filtern" hidden></div>
      <div class="navigation" hidden><button class="back" type="button"><ha-icon icon="mdi:arrow-left" aria-hidden="true"></ha-icon>Zurück</button><span class="label"></span><span class="count"></span></div>
      <div class="message summary" role="status" aria-live="polite"></div><div class="message notice" role="status" hidden></div>
      <div class="native-panel" hidden>
        <button type="button" class="btn secondary native-check">Laufenden Titel abgleichen</button>
        <pre class="message native-report" hidden></pre>
        <button type="button" class="btn secondary native-copy" hidden>Bericht kopieren</button>
      </div>
      <div class="queue-panel" hidden>
        <div class="queue-title"></div><div class="message">Queue-Beta: Nur eine soeben in Sonos Web beobachtete Append-Adresse verwenden. Keine Header, Cookies oder Tokens einfügen.</div>
        <div class="queue-entry"><label for="queue-path">Aktueller Append-Request-Pfad</label><input id="queue-path" type="password" autocomplete="off" maxlength="4096" placeholder="/api/content/v1/groups/…/resources?position=-1"></div>
        <div class="message queue-review" role="status" hidden></div>
        <label class="queue-check" hidden><input type="checkbox">Ich habe in Sonos Web geprüft, dass dies die aktuell aktive Queue der angezeigten Gruppe ist.</label>
        <div class="queue-actions"><button class="btn queue-prepare" type="button">Queue prüfen</button><button class="btn queue-commit" type="button" hidden disabled>Titel am Listenende hinzufügen</button><button class="btn secondary queue-cancel" type="button">Abbrechen</button></div>
      </div>
      <div class="list" aria-label="Suchergebnisse" hidden></div>
      </div></ha-card>`;
    const $ = sel => this.shadowRoot.querySelector(sel);
    this._heading=$('h2'); this._heading.textContent=this._config.title;
    this._select=$('select'); this._groupButton=$('.group-current'); this._groupStatus=$('.group-status');
    this._groupButton.addEventListener('click',()=>this._groupCurrent()); this._resumeButton=$('.resume-current'); this._resumeButton.addEventListener('click',()=>this._groupCurrent(true)); this._playerField=$('.player-field'); this._input=$('input[type=search]'); this._summary=$('.summary'); this._list=$('.list');
    this._filters=$('.filters'); this._navigation=$('.navigation'); this._navLabel=$('.navigation .label'); this._count=$('.count');
    this._source=$('.source'); this._statusLabel=$('.status-label'); this._dot=$('.dot'); this._sessionActions=$('.session-actions'); this._login=$('.login'); this._retry=$('.retry'); this._noticeEl=$('.notice');
    this._nativePanel=$('.native-panel'); this._nativeCheck=$('.native-check'); this._nativeText=$('.native-report'); this._nativeCopy=$('.native-copy');
    this._nativeCheck.addEventListener('click',()=>this._checkNative());
    this._nativeCopy.addEventListener('click',async()=>{
      if (!this._nativeReport) return;
      try { await navigator.clipboard.writeText(JSON.stringify(this._nativeReport,null,2)); this._nativeCopy.textContent='Kopiert'; }
      catch { this._nativeCopy.textContent='Bericht bitte markieren und kopieren'; }
    });
    this._queuePanel=$('.queue-panel'); this._queueTitle=$('.queue-title'); this._queueEntry=$('.queue-entry');
    this._queuePath=$('#queue-path'); this._queueReview=$('.queue-review'); this._queueCheck=$('.queue-check');
    this._queueChecked=this._queueCheck.querySelector('input'); this._queuePrepare=$('.queue-prepare'); this._queueCommit=$('.queue-commit'); this._queueCancel=$('.queue-cancel');
    this._queuePrepare.addEventListener('click',()=>this._prepareQueue());
    this._queueCommit.addEventListener('click',()=>this._commitQueue());
    this._queueCancel.addEventListener('click',()=>this._clearQueue());
    this._queueChecked.addEventListener('change',()=>{this._queueCommit.disabled=!this._queueChecked.checked||this._queueBusy;});
    this._select.addEventListener('change', () => { this._player = this._select.value; this._clearNative(); this._notice = ''; this._updatePlayers(); this._renderResults(); });
    $('form').addEventListener('submit', e => { e.preventDefault(); this._submit(); });
    $('.back').addEventListener('click', () => { if (this._queueBusy) return; this._clearQueue(); this._notice=''; this._session.back(); });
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
    const options = this._config.entities.map(id => ({id, name: states[id]?.attributes?.friendly_name ?? id, available: isAvailable(states[id])}));
    let plan=null;
    if (options.length>1) {
      try { plan=groupPlan(states,this._config.entities); } catch {}
      options.unshift({id:GROUP_ALL,name:'Alle Lautsprecher',available:Boolean(plan)});
    }
    if (this._groupButton) {
      this._groupButton.hidden=this._player!==GROUP_ALL||!plan||plan.ready;
      this._groupButton.disabled=Boolean(this._playing);
      this._resumeButton.hidden=this._player!==GROUP_ALL||!plan||!['paused','playing'].includes(states[plan?.coordinator]?.state);
      this._resumeButton.disabled=Boolean(this._playing);
      this._groupStatus.hidden=this._player!==GROUP_ALL;
      this._groupStatus.textContent=plan?.ready?'Lautsprecher gruppiert':plan?'Werden bei Wiedergabe gruppiert.':'Gruppierung nicht verfügbar oder nicht bestätigt.';
    }
    const signature = JSON.stringify(options);
    if (signature !== this._playerSignature) {
      this._playerSignature=signature;
      this._select.replaceChildren();
      if (!options.length) { const o=node('option', '', 'Sonos-Entität in Karten-YAML konfigurieren'); o.value=''; this._select.append(o); }
      for (const option of options) { const o=node('option','',option.name + (option.available?'':' (nicht verfügbar)')); o.value=option.id; this._select.append(o); }
    }
    this._select.value=this._player;
    this._select.disabled=!options.length||this._playing;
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
    if (id===this._statusId) { this._renderStatus(); this._renderResults(); }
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
    if (this._provider!=='YouTube Music' || this._status!=='on') this._clearQueue();
  }
  _renderStatus() {
    if (!this._mounted) return;
    this._playerField.hidden=this._queueEnabled();
    this._source.textContent=this._provider?this._provider+' über Sonos':'Musik über Sonos';
    this._statusLabel.textContent=({loading:'Verbindung wird geprüft',on:'Verbunden',off:'Anmeldung nötig',error:'Bridge nicht erreichbar'})[this._status];
    this._dot.className=`dot ${this._status==='on'?'on':this._status==='off'||this._status==='error'?'off':''}`;
    this._sessionActions.hidden=!['off','error'].includes(this._status);
    this._login.hidden=this._status!=='off'; this._retry.hidden=this._status!=='error';
  }
  async _submit() {
    if (!this._hass) return;
    if (this._queueBusy) return;
    this._clearQueue(); this._clearNative(); this._filter='all'; this._notice=''; this._list.scrollTop=0;
    const running=this._session.search(this._input.value, this._personalLibrary);
    const id=this._session.searchId;
    await running;
    if (id===this._session.searchId && this.isConnected) this._refreshStatus();
  }
  async _groupCurrent(resume=false) {
    if (this._player!==GROUP_ALL||!this._playerAvailable||this._playing) return;
    this._playing=true; this._notice='Lautsprecher werden gruppiert …'; this._noticeError=false; this._updatePlayers(); this._renderResults();
    const targets=[...this._config.entities]; const id=++this._actionId;
    try {
      const coordinator=await ensureGroup(()=>this._hass,targets);
      if (id!==this._actionId || targets.join()!==this._config.entities.join()) return;
      if (resume && this._player===GROUP_ALL && ['paused','playing'].includes(this._hass.states[coordinator]?.state)) {
        await this._hass.callService('media_player','media_play',{entity_id:coordinator});
        this._notice='Aktuelle Sonos-Wiedergabe angefordert.';
      } else this._notice='Lautsprecher gruppiert. Der aktuelle Sonos-Inhalt wird geteilt.';
    } catch { this._notice='Gruppierung nicht bestätigt. Sonos-Verbindung prüfen.'; this._noticeError=true; }
    finally { if(id===this._actionId) {this._playing=false; this._updatePlayers(); this._renderResults();} }
  }
  async _play(item) {
    const native=directPlayable(item) && this._hass?.user?.is_admin===true;
    if ((!playable(item)&&!native) || !this._playerAvailable || this._playing) return;
    const id=++this._actionId; const searchId=this._session.searchId; const navId=this._session.navId; const player=this._player;
    this._playing=true; this._notice='Wiedergabe wird angefordert …'; this._noticeError=false; this._updatePlayers(); this._renderResults();
    try {
      // Standard HA path, same media-source identifier as the native media browser.
      const coordinator=player===GROUP_ALL?await ensureGroup(()=>this._hass,[...this._config.entities]):player;
      if (id!==this._actionId||player!==this._player||searchId!==this._session.searchId||navId!==this._session.navId) return;
      if (native) {
        let result; try { result=await requestNativePlay(this._hass,item,coordinator,player===GROUP_ALL?[...this._config.entities]:[player]); } finally { delete item.play_token; }
        if (id!==this._actionId||searchId!==this._session.searchId||navId!==this._session.navId||player!==this._player) return;
        if (result?.status==='native_play_confirmed'&&result.playback_verified===true) this._notice='Wiedergabe auf Sonos bestätigt.';
        else if (result?.status==='native_mapping_unverified') {
          this._notice='Native Titelübergabe noch nicht bestätigt ('+([0,1,2].includes(result.verified_samples)?result.verified_samples:0)+'/2 Referenzen). Kein Titelwechsel. Bei einem anderen laufenden Sonos-Titel neue Suche starten.';
          this._noticeError=true;
        } else { this._notice='Sonos hat die Wiedergabe nicht bestätigt. Kein automatischer Wiederholungsversuch.'; this._noticeError=true; }
      } else {
        await this._hass.callService('media_player','play_media',{entity_id:coordinator,media_content_id:item.media_content_id,media_content_type:item.media_content_type || 'audio/aac'});
        if (id===this._actionId && searchId===this._session.searchId && navId===this._session.navId && player===this._player) this._notice='Wiedergabe an Sonos übergeben.';
      }
    } catch { if (id===this._actionId && searchId===this._session.searchId && navId===this._session.navId && player===this._player) { this._notice=native?'Native Wiedergabe nicht bestätigt. Einen Titel in Sonos starten und neu suchen.':'Wiedergabe fehlgeschlagen. Sonos und Verbindung prüfen.'; this._noticeError=true; } }
    finally { if (id===this._actionId) { this._playing=false; this._updatePlayers(); this._renderResults(); } }
  }
  _nativeEnabled() { return this._config?.native_verify===true && this._hass?.user?.is_admin===true && this._provider==='YouTube Music' && this._status==='on'; }
  _clearNative() { this._nativeId++; this._nativeReport=null; this._nativeBusy=false; }
  async _checkNative() {
    if (!this._nativeEnabled() || this._nativeBusy || !this._playerAvailable || !this._session.query) return;
    const id=++this._nativeId; this._nativeBusy=true; this._nativeReport=null; this._renderResults();
    try {
      const report=await requestNativeCheck(this._hass,this._player===GROUP_ALL?groupPlan(this._hass.states,this._config.entities).coordinator:this._player,this._session.query);
      if (id===this._nativeId) this._nativeReport=nativeReport(report);
    } catch (error) {
      if (id===this._nativeId) this._nativeReport=nativeReport(error?.body??error?.data??{});
    } finally {
      if (id===this._nativeId) { this._nativeBusy=false; this._renderResults(); }
    }
  }
  _queueOptIn() { return this._config?.native_verify===false && this._config?.queue_beta===true && this._hass?.user?.is_admin===true; }
  _queueEnabled() { return this._queueOptIn() && this._provider==='YouTube Music' && this._status==='on'; }
  _clearQueue() {
    this._queueId++; this._queueItem=null; this._queueConfirmation=null; this._queueBusy=false;
    if (!this._queuePanel) return;
    this._queuePanel.hidden=true; this._queuePath.value=''; this._queueChecked.checked=false;
    this._queueReview.textContent=''; this._queueReview.hidden=true; this._queueCheck.hidden=true;
    this._queueEntry.hidden=false; this._queuePrepare.hidden=false; this._queuePrepare.disabled=false;
    this._queueCommit.hidden=true; this._queueCommit.disabled=true; this._queueCancel.disabled=false; this._queueCancel.textContent='Abbrechen';
  }
  _openQueue(item) {
    if (!this._queueEnabled() || !queueable(item) || this._queueBusy) return;
    this._clearQueue(); this._queueItem=item;
    this._queueTitle.textContent=String(item.title||'Titel'); this._queuePanel.hidden=false;
    this._queuePath.focus();
  }
  async _prepareQueue() {
    if (!this._queueEnabled() || !this._queueItem || this._queueBusy) return;
    const path=this._queuePath.value.trim(); if (!path) return;
    const id=++this._queueId; const item=this._queueItem;
    this._queuePath.value=''; this._queueBusy=true; this._queuePrepare.disabled=true; this._queueCancel.disabled=true;
    this._queueReview.hidden=false; this._queueReview.textContent='Gruppe und Queue werden gelesen …';
    try {
      const result=await prepareQueue(this._hass,item,path);
      if (id!==this._queueId) return;
      if (result?.status!=='confirm_required'||typeof result.group!=='string'||typeof result.title!=='string'||!/^[A-Za-z0-9_-]{43}$/.test(result.confirmation||'')||!Number.isFinite(result.expires_in)||result.expires_in<=0) throw new Error();
      this._queueConfirmation=result.confirmation; this._queueEntry.hidden=true; this._queuePrepare.hidden=true;
      this._queueReview.textContent='Zielgruppe: '+result.group+' · '+result.title+' · Bestätigung innerhalb '+result.expires_in+' s. Die aktive Queue ist nicht automatisch verifiziert.';
      this._queueCheck.hidden=false; this._queueCommit.hidden=false; this._queueChecked.checked=false;
    } catch (err) { if (id===this._queueId) {this._queueReview.textContent='Queue-Prüfung fehlgeschlagen'+queueErrorCode(err)+'. Keine Änderung. Bitte die aktuelle Adresse prüfen und Suche neu ausführen.'; this._queuePrepare.hidden=true; this._queueEntry.hidden=true;} }
    finally { if (id===this._queueId) { this._queueBusy=false; this._queuePrepare.disabled=false; this._queueCancel.disabled=false; } }
  }
  async _commitQueue() {
    if (!this._queueEnabled() || this._queueBusy || !this._queueConfirmation || !this._queueChecked.checked) return;
    const id=++this._queueId; const confirmation=this._queueConfirmation; this._queueConfirmation=null;
    this._queueBusy=true; this._queueCommit.disabled=true; this._queueCancel.disabled=true;
    this._queueReview.textContent='Gruppe und Queue werden erneut geprüft. Ein einzelner Append wird angefordert …';
    try {
      const result=await commitQueue(this._hass,confirmation,true);
      if (id!==this._queueId) return;
      if (result?.status!=='append_accepted') throw new Error();
      this._queueReview.textContent='Sonos hat den Append angenommen. Bitte die Warteschlange in Sonos prüfen. Wiedergabe nicht gestartet.';
    } catch (err) { if (id===this._queueId) this._queueReview.textContent='Append nicht bestätigt'+queueErrorCode(err)+'. Vor einem neuen Versuch die Sonos-Warteschlange kontrollieren, um Duplikate zu vermeiden.'; }
    finally { if (id===this._queueId) {this._queueBusy=false; this._queueCommit.hidden=true; this._queueCheck.hidden=true; this._queueCancel.disabled=false; this._queueCancel.textContent='Schliessen';} }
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
    if (this._provider==='YouTube Music' && items.length && !s.loading) summary += this._queueEnabled()?' · Queue-Beta: '+items.filter(queueable).length+' verifizierte Track-Referenzen; nur Anhängen.':' · '+items.filter(directPlayable).length+' Titel mit nativer Play-Prüfung.';
    this._summary.textContent=summary; this._summary.hidden=!summary; this._summary.className=`message summary${error?' error':''}`;
    if (this._nativePanel) {
      this._nativePanel.hidden=!(this._nativeEnabled() && s.query && !folder && !s.loading && items.length);
      this._nativeCheck.disabled=this._nativeBusy || !this._playerAvailable;
      this._nativeCheck.textContent=this._nativeBusy?'Abgleich läuft …':'Laufenden Titel abgleichen';
      this._nativeText.hidden=!this._nativeReport;
      this._nativeText.textContent=this._nativeReport?JSON.stringify(this._nativeReport,null,2):'';
      this._nativeCopy.hidden=!this._nativeReport;
      this._nativeCopy.textContent='Bericht kopieren';
    }
    this._noticeEl.textContent=this._notice; this._noticeEl.hidden=!this._notice; this._noticeEl.className=`message notice${this._noticeError?' error':''}`;
    // Preserve keyboard focus and scroll when asynchronous personal matches arrive.
    const active=this.shadowRoot.activeElement?.dataset?.itemId;
    const scroll=this._list.scrollTop;
    this._list.replaceChildren(); this._list.hidden=!items.length;
    for (const item of items) {
      const canPlay=playable(item)||(directPlayable(item)&&this._hass?.user?.is_admin===true); const canExpand=Boolean(item.can_expand); const canQueue=this._queueEnabled()&&queueable(item);
      const row=node('button','item'); row.type='button'; row.dataset.itemId=item.media_content_id;
      const title=String(item.title||'Unbekannter Titel');
      row.disabled=s.browsing||this._queueBusy||(!canExpand&&!canQueue&&(!canPlay||!this._playerAvailable||this._playing));
      row.setAttribute('aria-label',`${canQueue?'Zur Queue hinzufügen':canPlay?'Abspielen':canExpand?'Öffnen':'Nicht verfügbar'}: ${title}`);
      const art=node('span','art'); art.append(icon(({track:'mdi:music',album:'mdi:album',artist:'mdi:account-music',playlist:'mdi:playlist-music'})[item.media_class]||'mdi:folder-music'));
      const url=thumbUrl(item.thumbnail);
      if (url) { const img=node('img'); img.alt=''; img.loading='lazy'; img.referrerPolicy='no-referrer'; img.addEventListener('error',()=>img.remove(),{once:true}); img.src=url; art.append(img); }
      const meta=node('span','meta'); const name=node('span','name',title); name.title=title;
      meta.append(name,node('span','kind',CLASSES[item.media_class]||'Musik'));
      const action=node('span',`action${canPlay?' play':''}`); action.append(icon(canQueue?'mdi:playlist-plus':canPlay?'mdi:play':canExpand?'mdi:chevron-right':item.media_class==='track'?'mdi:play-lock':'mdi:minus'));
      row.append(art,meta,action);
      row.addEventListener('click',()=>{ this._notice=''; if (this._queueBusy) return; if (canExpand) { this._clearQueue(); this._list.scrollTop=0; this._session.open(item); } else if (canQueue) this._openQueue(item); else if (canPlay) this._play(item); });
      this._list.append(row);
      if (active===item.media_content_id && !row.disabled) row.focus({preventScroll:true});
    }
    this._list.scrollTop=scroll;
  }
}
if (!customElements.get('sonos-web-bridge-search-card')) customElements.define('sonos-web-bridge-search-card',SonosWebBridgeSearchCard);
window.customCards = window.customCards || [];
if (!window.customCards.some(card => card.type === 'sonos-web-bridge-search-card')) window.customCards.push({ type:'sonos-web-bridge-search-card', name:'Sonos Web Bridge – Suche', description:'Verknüpften Musikdienst direkt im Dashboard durchsuchen.', preview:false });
