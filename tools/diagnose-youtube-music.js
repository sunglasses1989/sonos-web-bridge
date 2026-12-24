// Run only on the signed-in https://play.sonos.com browser tab.
// Read-only metadata requests. No credentials, cookies, names, content IDs, URLs,
// raw responses, or personal library entries are printed or transmitted elsewhere.
(async () => {
  if (location.origin !== "https://play.sonos.com") {
    console.log("SONOS-DIAG: Bitte auf play.sonos.com ausführen.");
    return;
  }
  let stage = "households";
  const read = async path => {
    const response = await fetch(path, { credentials: "same-origin", redirect: "error", headers: { Accept: "application/json" } });
    if (!response.ok) throw { code: response.status };
    return response.json();
  };
  const items = (body, field) => Array.isArray(body) ? body : (body?.items || body?.[field] || []);
  const fields = ["integrationId", "integration-id", "name", "displayName", "serviceName", "provider"];
  const descriptor = item => {
    const values = [
      ...fields.map(key => item?.[key]),
      ...["service", "integration"].flatMap(key => [...fields, "id"].map(field => item?.[key]?.[field]))
    ];
    return values.filter(value => typeof value === "string").join(" ").toLowerCase().replace(/[^a-z0-9]/g, "");
  };
  const summarize = (object, keys) => keys.filter(key => object && Object.prototype.hasOwnProperty.call(object, key));
  const registrationFields = [...fields, "serviceId", "service-id", "accountId", "account-id", "id", "service", "account", "integration"];
  const categoryKeys = ["TRACKS", "ALBUMS", "ARTISTS", "PLAYLISTS", "tracks", "albums", "artists", "playlists", "resources", "items", "sections", "section", "results"];
  const resourceKeys = ["title", "name", "subtitle", "artists", "images", "type", "id", "objectId", "resource", "uri", "playbackUri", "playback", "mediaUri", "streamUri", "contentId"];
  const shape = value => {
    if (typeof value !== "string" || !value) return "not-string";
    const prefixes = ["srn:content:audio:track:", "librarytrack:", "song:", "video:", "track:", "album:", "artist:", "playlist:", "browseview", "libraryfolder:", "ytm:", "youtube:"];
    const prefix = prefixes.find(p => value.toLowerCase().startsWith(p));
    return prefix || (/^[A-Za-z0-9_-]{11}$/.test(value) ? "11-character-opaque" : value.includes(":") ? "other-prefixed" : "opaque");
  };
  try {
    const homes = items(await read("/api/control/households"), "households");
    const household = homes[0]?.id || homes[0]?.householdId;
    if (!household) { console.log("SONOS-DIAG: Kein Haushalt gefunden."); return; }
    stage = "registrations";
    const registrations = items(await read("/api/content/v1/households/" + encodeURIComponent(household) + "/integrations/registrations"), "registrations");
    const report = {
      registrationCount: registrations.length,
      registrations: registrations.map(item => {
        const name = descriptor(item);
        return { provider: name.includes("youtube") ? "youtube" : name.includes("apple") ? "apple" : name.includes("sonosradio") ? "sonos-radio" : "other",
          fields: summarize(item, registrationFields),
          providerHintAnywhere: JSON.stringify(item).toLowerCase().includes("youtube") };
      })
    };
    const youtube = registrations.find(item => descriptor(item).includes("youtube"));
    if (youtube) {
      const service = youtube.serviceId || youtube["service-id"] || youtube.service?.id || youtube.id;
      const account = youtube.accountId || youtube["account-id"] || youtube.account?.id;
      report.registrationComplete = Boolean(service && account);
      if (service && account) {
        stage = "search";
        const body = await read("/api/content/v1/households/" + encodeURIComponent(household) + "/services/" + encodeURIComponent(service) + "/accounts/" + encodeURIComponent(account) + "/search?query=test&count=2");
        const summarizeItem = item => {
          const resource = item?.resource;
          const id = resource?.id;
          const itemId = item?.id;
          const rawObjectId = id?.objectId || itemId?.objectId || item?.objectId || (typeof itemId === "string" ? itemId : "");
          const kind = String(resource?.type || item?.type || "").toUpperCase();
          return { fields: summarize(item, resourceKeys), resourceFields: summarize(resource, resourceKeys),
            idFields: summarize(id, ["objectId", "serviceId", "accountId", "type", "uri"]),
            type: ["TRACK", "ALBUM", "ARTIST", "PLAYLIST", "CONTAINER", "AUDIO", "VIDEO"].includes(kind) ? kind : "other",
            objectIdFormat: shape(rawObjectId) };
        };
        report.search = { categories: summarize(body, categoryKeys), shape: {} };
        for (const key of report.search.categories) {
          const list = Array.isArray(body[key]) ? body[key] : body[key]?.resources || body[key]?.items;
          report.search.shape[key] = { shape: Array.isArray(list) ? "array" : typeof list, count: Array.isArray(list) ? list.length : 0,
            sample: Array.isArray(list) && list.length ? summarizeItem(list[0]) : null };
        }
      }
    }
    console.log("SONOS-DIAG " + JSON.stringify(report, null, 2));
  } catch (error) {
    console.log("SONOS-DIAG " + JSON.stringify({ stage, httpStatus: Number.isInteger(error?.code) ? error.code : null, failed: true }));
  }
})();
