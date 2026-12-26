#!/usr/bin/env python3
"""One-shot read-only scheme identification; never outputs URIs or IDs."""
import getpass, http.client, ipaddress, json, re, warnings
from pathlib import Path
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

def scheme_only(uri):
    scheme = urlsplit(uri or "").scheme
    return scheme if re.fullmatch(r"x-(?:sonos|rincon)[a-z-]{0,32}", scheme) or scheme in ("http", "https") else "other"

def main():
    result = {"status": "error"}
    conn = None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            ip = ipaddress.IPv4Address(getpass.getpass("Sonos-IP (nur lokal): "))
        if not any(ip in ipaddress.ip_network(n) for n in ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")):
            raise ValueError()
        ns = "urn:schemas-upnp-org:service:AVTransport:1"
        soap = "http://schemas.xmlsoap.org/soap/envelope/"
        body = f'<s:Envelope xmlns:s="{soap}"><s:Body><u:GetPositionInfo xmlns:u="{ns}"><InstanceID>0</InstanceID></u:GetPositionInfo></s:Body></s:Envelope>'
        conn = http.client.HTTPConnection(str(ip), 1400, timeout=8)
        conn.request("POST", "/MediaRenderer/AVTransport/Control", body=body, headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{ns}#GetPositionInfo"'})
        r = conn.getresponse()
        if r.status == 200:
            raw = r.read(1048577)
            data = raw.decode("utf-8-sig")
            if len(raw) > 1048576 or "<!DOCTYPE" in data.upper() or "<!ENTITY" in data.upper():
                raise ValueError()
            uri = ET.fromstring(data).find(".//TrackURI")
            result = {"status": "ok", "scheme": scheme_only(uri.text if uri is not None else "")}
        else:
            result = {"status": "http_error", "http_status": r.status}
    except (Exception, KeyboardInterrupt):
        pass
    finally:
        if conn:
            conn.close()
    report = json.dumps(result, indent=2)
    print(report)
    for i in range(100):
        try:
            with Path(f"sonos-transport-scheme-{i}.json").open("x") as f:
                f.write(report + "\n")
            break
        except FileExistsError:
            continue
        except OSError:
            break

if __name__ == "__main__":
    main()
