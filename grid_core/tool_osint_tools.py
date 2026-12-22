"""Webcam, dork and OSINT tool implementations extracted from grid_tools.py."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from grid_core.errors import note_swallowed
from grid_core.security import extra_egress_hosts
from grid_core.tool_data import _LOCATIONS, _WMO_CODES
from grid_flight import flight_search, flight_tracker
from grid_osint import OSINT


def _tools():
    from grid_tools import Tools

    return Tools


@staticmethod
def _webcam_search(query: str) -> str:
    import re as _re
    raw_query = query.strip()
    q = raw_query.lower()
    _all_camera_urls = []  # collect all discovered IPs/URLs for copy-friendly section
    # Strip common prefixes/verbs to find the actual search target
    for prefix in ["find ", "search ", "show ", "look ", "open ", "for ",
                    "find open ", "search for ", "look for ", "show me ",
                    "me ", "all ", "public ", "online ", "free "]:
        if q.startswith(prefix):
            q = q[len(prefix):].strip()
    for suffix in [" links", " streams", " cameras", " cam", " cams",
                    " online", " public", " live", " free", " open"]:
        if q.endswith(suffix):
            q = q[:len(q)-len(suffix)].strip()
    q = q.replace("  ", " ").strip()

    # Extract country from query
    country_code = ""
    country_name = ""
    if q and q not in ("webcam", "cctv", "camera", "cam", "ip camera", "ip cam"):
        for prep in ["in ", "from ", "at ", "of ", "for "]:
            if prep in q:
                parts = q.split(prep, 1)
                candidate = parts[1].strip().split()[0] if parts[1].strip() else ""
                if candidate:
                    cc = _country_to_code(candidate)
                    if cc:
                        country_code = cc
                        country_name = candidate
                        break
        if not country_code:
            candidate = q.split()[0]
            cc = _country_to_code(candidate)
            if cc:
                country_code = cc
                country_name = candidate
            else:
                country_code = ""

    sec = "=" * 60
    lines = []
    lines.append(f"{sec}")
    lines.append(f"  WEBCAM / CCTV OSINT REPORT: {raw_query.upper()}")
    lines.append(f"{sec}")

    # ── SECTION 1: Search Engine Queries ──
    lines.append("")
    lines.append("  1. CAMERA SEARCH ENGINES (open in browser)")
    lines.append("  " + "-" * 50)
    lines.append(f"     Shodan:  https://www.shodan.io/search?query=webcam+{country_code}")
    lines.append(f"     Censys:  https://search.censys.io/search?resource=hosts&q=services.http.response.html_title%3A%22live%22+and+location.country%3A{country_code}")
    lines.append(f"     ZoomEye: https://www.zoomeye.org/searchResult?q=webcam+{country_code}")
    lines.append(f"     FOFA:    https://en.fofa.info/result?qbase64=eGlhb21pX3dlYmNhbQ==")

    # ── SECTION 2: Insecam Scrape ──
    if country_code:
        lines.append("")
        lines.append(f"  2. INSECAM — {country_name.upper()} CAMERAS")
        lines.append("  " + "-" * 50)
        insecam_url = f"http://www.insecam.org/en/bycountry/{country_code}/"
        lines.append(f"     Source: {insecam_url}")
        try:
            import requests as _req
            from bs4 import BeautifulSoup as _BS
            r = _req.get(insecam_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                soup = _BS(r.text, "html.parser")
                cam_entries = []
                for a in soup.find_all("a", href=True):
                    h = a["href"]
                    if "/en/view/" in h:
                        full = "http://www.insecam.org" + h if h.startswith("/") else h
                        img = a.find("img")
                        label = ""
                        if img:
                            label = img.get("alt", "") or img.get("title", "") or ""
                        elif a.find("span"):
                            label = a.find("span").get_text(strip=True)
                        else:
                            parent = a.find_parent("div")
                            if parent:
                                label = parent.get_text(" ", strip=True)[:60]
                        cam_entries.append((label, full))

                seen = set()
                unique = []
                for label, url in cam_entries:
                    if url not in seen:
                        seen.add(url)
                        unique.append((label, url))

                if unique:
                    lines.append(f"     Total cameras found: {len(unique)}")
                    lines.append("")
                    # Also try to extract actual camera IP from top viewer pages
                    feed_ips = set()
                    for lbl, view_url in unique[:8]:
                        try:
                            vr = _req.get(view_url, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
                            if vr.status_code == 200:
                                # Look for image src pointing to raw camera IP
                                for ip_match in _re.finditer(r'(https?://(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?::\d+)?)[^\s"\'<>]+\.(?:jpg|jpeg|mjpg|png|stream|mjpeg))', vr.text):
                                    ip_url = ip_match.group(1)
                                    if ip_url not in feed_ips:
                                        feed_ips.add(ip_url)
                                # Also look for iframe/src with IP
                                for ip_match in _re.finditer(r'https?://(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+)/', vr.text):
                                    ip_url = f"http://{ip_match.group(1)}/"
                                    if ip_url not in feed_ips:
                                        feed_ips.add(ip_url)
                        except Exception as exc:
                            note_swallowed(exc, "tool_osint_tools._webcam_search")
                    for i, (label, url) in enumerate(unique[:15], 1):
                        lbl = (label.strip()[:40] + "..") if len(label.strip()) > 42 else label.strip()
                        lines.append(f"     [{i:02d}] {lbl:40s}  {url}")
                    if feed_ips:
                        lines.append("")
                        lines.append(f"     Direct camera feeds extracted:")
                        for i, ip_url in enumerate(sorted(feed_ips)[:8], 1):
                            lines.append(f"     [{i:02d}] Feed  {ip_url}")
                            _all_camera_urls.append(ip_url)
                    if len(unique) > 15:
                        lines.append(f"     ... and {len(unique) - 15} more (use the source link above)")
                else:
                    # direct link fallback
                    found_any = False
                    for a in soup.find_all("a", href=True):
                        h = a["href"]
                        if "/en/view/" in h:
                            found_any = True
                            full = "http://www.insecam.org" + h if h.startswith("/") else h
                            lines.append(f"         {full}")
                    if not found_any:
                        lines.append(f"     (No cameras listed for {country_name} on Insecam)")
        except Exception as e:
            lines.append(f"     (Fetch error: {e})")

    # ── SECTION 3: Camera Directories ──
    lines.append("")
    lines.append("  3. PUBLIC CAMERA DIRECTORIES")
    lines.append("  " + "-" * 50)
    cam_dirs = [
        ("Insecam (all countries)", "http://www.insecam.org/en/countries/"),
        ("Opentopia", "http://www.opentopia.com/"),
        ("CamHacker", "https://camhacker.com/"),
        ("CameraFTP", "https://www.cameraftp.com/cameraftp/publish/publishedcameras.aspx"),
        ("WebcamGalore", "https://www.webcamgalore.com/"),
        ("WebcamTaxi", "https://webcamtaxi.com/"),
        ("SkylineWebcams", "https://www.skylinewebcams.com/"),
        ("EarthCam", "https://www.earthcam.com/"),
        ("LiveCam", "https://livecam.com/"),
        ("WorldCams", "https://worldcams.tv/"),
    ]
    for name, url in cam_dirs:
        lines.append(f"     {name:30s} {url}")

    # ── SECTION 4: Live Camera IPs/URLs (scraped) ──
    lines.append("")
    lines.append("  4. LIVE CAMERA IPS & STREAM URLS")
    lines.append("  " + "-" * 50)
    try:
        import requests as _req
        from bs4 import BeautifulSoup as _BS
        from urllib.parse import quote as _uq
        found_cams = []
        seen_ips = set()

        # Helper: extract IP:port from text
        def _extract_ips(text):
            ips = set()
            for m in _re.finditer(r'(?:(?:https?://)?(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?::(\d+))?/?[^\s<>\"\']*)', text):
                ip = m.group(1)
                port = m.group(2) or "80"
                full = f"http://{ip}:{port}"
                if ip not in seen_ips:
                    seen_ips.add(ip)
                    ips.add(full)
            return ips

        # ── Search A: Shodan public HTML results ──
        try:
            shodan_q = _uq(f"webcam {country_code}" if country_code else "webcam")
            r = _req.get(f"https://www.shodan.io/search?query={shodan_q}",
                         timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                # Try to extract IPs from results page
                for match in _re.finditer(r'/host/(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})', r.text):
                    ip = match.group(1)
                    if ip not in seen_ips:
                        seen_ips.add(ip)
                        found_cams.append(("Shodan", f"http://{ip}:80"))
        except Exception as exc:
            note_swallowed(exc, "tool_osint_tools._webcam_search")

        # ── Search B: DuckDuckGo targeted camera queries ──
        search_queries = []
        base_q = q or "camera"
        search_queries.append(f"{base_q} axis-cgi snapshot image.cgi live")
        search_queries.append(f"{base_q} inurl:/view.shtml intitle:\"live view\"")
        search_queries.append(f"{base_q} \"live\" \"mjpg\" \"camera\"")
        search_queries.append(f"{base_q} webcam snapshot cgi-bin")
        for sq in search_queries[:2]:  # first 2 queries
            try:
                _DDGS2 = None
                for _mod_name in ('ddgs', 'duckduckgo_search'):
                    try:
                        _mod = __import__(_mod_name, fromlist=['DDGS'])
                        _DDGS2 = getattr(_mod, 'DDGS', None)
                        if _DDGS2:
                            break
                    except ImportError:
                        continue
                if _DDGS2:
                    with _DDGS2() as ddgs:
                        for r in ddgs.text(sq, max_results=5):
                            href = r.get("href", "")
                            text = r.get("title", "")[:60]
                            ips = _extract_ips(href + " " + text)
                            for url_str in ips:
                                found_cams.append((text[:40], url_str))
            except Exception as exc:
                note_swallowed(exc, "tool_osint_tools._webcam_search")

        # ── Search C: FOFA / Censys public pages ──
        try:
            zoom_q = _uq(f"webcam {country_code}" if country_code else "webcam")
            r = _req.get(f"https://www.zoomeye.org/searchResult?q={zoom_q}",
                         timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200:
                for match in _re.finditer(r'(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}:\d+)', r.text):
                    ip = match.group(1)
                    if ip not in seen_ips:
                        seen_ips.add(ip)
                        found_cams.append(("ZoomEye", f"http://{ip}"))
        except Exception as exc:
            note_swallowed(exc, "tool_osint_tools._webcam_search")

        # ── Display Results ──
        if found_cams:
            deduped = []
            dup_urls = set()
            for src, url in found_cams:
                if url not in dup_urls:
                    dup_urls.add(url)
                    deduped.append((src, url))
            lines.append(f"     Found {len(deduped)} camera IPs/URLs (clickable)")
            lines.append("")
            for i, (src, url) in enumerate(deduped[:40], 1):
                lines.append(f"     [{i:02d}] ({src:8s}) {url}")
                _all_camera_urls.append(url)
            if len(deduped) > 40:
                lines.append(f"     ... and {len(deduped) - 40} more")
        else:
            lines.append("     (No live cameras found via web scraping)")
            lines.append("     -> Use search engines below for better results")
    except Exception as e:
        lines.append(f"     (Search error: {e})")

    # ── SECTION 5: Vendor-Specific URL Patterns ──
    lines.append("")
    lines.append("  5. COMMON CAMERA STREAM URL PATTERNS (test on any IP)")
    lines.append("  " + "-" * 50)
    patterns = [
        ("Hikvision",  "http://<IP>:80/Streaming/channels/101/picture"),
        ("Dahua",      "http://<IP>:80/cgi-bin/snapshot.cgi"),
        ("Axis",       "http://<IP>:80/axis-cgi/jpg/image.cgi"),
        ("Foscam",     "http://<IP>:80/cgi-bin/CGIProxy.fcgi?cmd=snapPicture2"),
        ("D-Link",     "http://<IP>:80/image/jpeg.cgi"),
        ("TP-Link",    "http://<IP>:80/cgi/jpg/image.cgi"),
        ("ONVIF",      "http://<IP>:80/onvif-http/snapshot"),
        ("Generic MJPEG", "http://<IP>:8080/?action=stream"),
        ("RTSP stream","rtsp://<IP>:554/live/ch1"),
    ]
    for vendor, pat in patterns:
        lines.append(f"     {vendor:15s} {pat}")

    # ── SECTION 6: Copy-friendly IP list ──
    if _all_camera_urls:
        lines.append("")
        lines.append("  6. COPY-FRIENDLY IP LIST (select & copy cleanly)")
        lines.append("  " + "-" * 50)
        # Deduplicate: extract base IP:port from each URL
        seen_base = set()
        for url in _all_camera_urls:
            m = _re.match(r'https?://(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}(?::\d+)?)', url)
            if m:
                base = m.group(1)
                if base not in seen_base:
                    seen_base.add(base)
                    lines.append(f"  http://{base}")
    else:
        lines.append("")
        lines.append("  6. COPY-FRIENDLY IP LIST")
        lines.append("  " + "-" * 50)
        lines.append("  (No IPs discovered — use search engines in section 1)")

    # ── SECTION 7: Next steps ──
    if country_code:
        lines.append("")
        lines.append("  7. RECOMMENDED NEXT STEPS")
        lines.append("  " + "-" * 50)
        lines.append(f"     -> Open Shodan link and filter by country: {country_code}")
        lines.append(f"     -> Paste camera IPs into browser with paths from section 5")
        lines.append(f"     -> Use 'ghostcam' to launch omnieye and scan IPv4 space")
        lines.append(f"     -> Try webcamtaxi.com or worldcams.tv for geotagged streams")

    lines.append("")
    lines.append(f"{sec}")
    lines.append("  REPORT END")
    lines.append(f"{sec}")
    return "\n".join(lines)

@staticmethod
def _country_to_code(name: str) -> str:
    mapping = {
        "japan": "JP", "usa": "US", "united": "US", "america": "US",
        "uk": "GB", "britain": "GB", "united kingdom": "GB", "england": "GB",
        "india": "IN", "korea": "KR", "south korea": "KR",
        "china": "CN", "russia": "RU", "france": "FR",
        "germany": "DE", "italy": "IT", "thailand": "TH",
        "brazil": "BR", "australia": "AU", "netherlands": "NL",
        "sweden": "SE", "norway": "NO", "spain": "ES",
        "mexico": "MX", "canada": "CA", "taiwan": "TW",
        "vietnam": "VN", "philippines": "PH", "indonesia": "ID",
        "malaysia": "MY", "singapore": "SG", "turkey": "TR",
        "iran": "IR", "iraq": "IQ", "israel": "IL",
        "saudi": "SA", "egypt": "EG", "south africa": "ZA",
        "argentina": "AR", "chile": "CL", "colombia": "CO",
        "poland": "PL", "ukraine": "UA", "romania": "RO",
        "czech": "CZ", "hungary": "HU", "portugal": "PT",
        "greece": "GR", "denmark": "DK", "finland": "FI",
        "belgium": "BE", "switzerland": "CH", "austria": "AT",
        "nepal": "NP", "bangladesh": "BD", "pakistan": "PK",
        "sri lanka": "LK", "myanmar": "MM", "cambodia": "KH",
        "laos": "LA", "mongolia": "MN", "bhutan": "BT",
        "maldives": "MV", "brunei": "BN", "hong kong": "HK",
        "macau": "MO", "new zealand": "NZ", "fiji": "FJ",
        "nigeria": "NG", "kenya": "KE", "ethiopia": "ET",
        "morocco": "MA", "algeria": "DZ", "tunisia": "TN",
        "ghana": "GH", "angola": "AO", "mozambique": "MZ",
        "peru": "PE", "venezuela": "VE", "cuba": "CU",
        "ireland": "IE", "iceland": "IS", "croatia": "HR",
        "serbia": "RS", "bulgaria": "BG", "slovakia": "SK",
        "slovenia": "SI", "lithuania": "LT", "latvia": "LV",
        "estonia": "EE", "georgia": "GE", "armenia": "AM",
        "azerbaijan": "AZ", "kazakhstan": "KZ", "uzbekistan": "UZ",
        "jordan": "JO", "lebanon": "LB", "kuwait": "KW",
        "qatar": "QA", "bahrain": "BH", "oman": "OM",
        "yemen": "YE", "libya": "LY", "sudan": "SD",
    }
    name_clean = name.lower().strip()
    for key, code in mapping.items():
        if key in name_clean or name_clean in key:
            return code
    return name_clean.upper()[:2] if len(name_clean) == 2 else ""

@staticmethod
def _result_relevant(title: str, href: str, query_words: list) -> bool:
    if not query_words:
        return True
    text = (title + " " + href).lower()
    matches = sum(1 for w in query_words if w in text)
    return matches >= 1

@staticmethod
def _extract_significant_words(text: str) -> list:
    stopwords = {
        "the","a","an","is","it","of","to","in","and","for","on","with",
        "at","by","from","as","be","are","was","were","has","have","had",
        "not","no","or","but","so","if","do","did","will","would","can",
        "could","should","may","might","all","each","every","its","this",
        "that","these","those","some","any","both","which","what","who",
        "how","when","where","why","about","into","than","then","also",
        "just","more","very","here","there","only","other","another",
        "search","query","results","site","filetype","inurl","intitle",
        "intext","ext","page","link","www","http","https","com","org",
    }
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9]{2,}", text.lower())
    return [w for w in words if w not in stopwords and len(w) >= 3][:8]

def _dork_search(query: str) -> str:
    q = query.strip()
    # Strip common leading words that leak from regex capture
    for pfx in ["for ", "search ", "query "]:
        if q.lower().startswith(pfx):
            q = q[len(pfx):].strip()
    if not q:
        return ("Usage: osint dork <category> — predefined dork categories:\n"
                "  cameras    webcam/CCTV streams (inurl:/view.shtml, intitle:live view)\n"
                "  admin      admin/login panels (intitle:admin, inurl:admin)\n"
                "  logs       exposed log files (filetype:log)\n"
                "  config     config files (filetype:conf, filetype:cfg)\n"
                "  db         database dumps (filetype:sql, filetype:csv)\n"
                "  docs       sensitive documents (filetype:pdf confidential)\n"
                "  cloud      cloud storage leakages (site:s3.amazonaws.com)\n"
                "  dev        dev/staging sites (intitle:staging, intitle:dev)\n"
                "  servers    server status pages (intitle:index.of, inurl:server-status)\n"
                "  or pass a custom dork query directly")

    # Predefined dork categories
    dork_map = {
        "cameras": [
            'inurl:"view.shtml" intitle:"live view"',
            'inurl:"axis-cgi/jpg"',
            'intitle:"webcam" inurl:"cgi-bin"',
            'inurl:"top.htm" inurl:"index.htm" intitle:"webcam"',
            'intitle:"live" inurl:"/view.shtml" -youtube -ebay',
        ],
        "admin": [
            'intitle:"admin" inurl:"admin" -docs -help -support',
            'intitle:"login" inurl:"/admin/" -docs -example',
            'inurl:"/wp-admin" -"wp-content"',
            'inurl:"/administrator" intitle:"administrator"',
        ],
        "logs": [
            'filetype:log intext:password',
            'filetype:log intext:error inurl:log',
            'intitle:"access log" filetype:log',
            'intitle:"error.log" filetype:log',
        ],
        "config": [
            'filetype:conf intext:password -sample -example',
            'filetype:cfg intext:password -sample',
            'inurl:"config.php" intext:"$dbpass"',
            'inurl:"wp-config.php" intext:"DB_PASSWORD"',
        ],
        "db": [
            'filetype:sql intext:insert into -sample -example',
            'filetype:sql intext:"dump" intext:password',
            'filetype:csv intext:"password" intext:"@gmail"',
            'inurl:"backup" filetype:sql',
        ],
        "docs": [
            'filetype:pdf confidential -sample -example',
            'filetype:xls intext:password -sample',
            'filetype:doc confidential -sample',
            'intitle:"not for distribution" filetype:pdf',
        ],
        "cloud": [
            'site:s3.amazonaws.com intext:password',
            'site:blob.core.windows.net intext:password',
            'site:drive.google.com intext:confidential',
            'site:docs.google.com intext:password',
        ],
        "dev": [
            'intitle:staging -demo -example',
            'intitle:dev -developer -example',
            'inurl:/dev/ -github -stackoverflow',
            'intitle:"index of" inurl:/test/',
        ],
        "servers": [
            'intitle:"index of" inurl:htdocs',
            'intitle:"index of" inurl:www',
            'inurl:"server-status" intitle:"apache"',
            'intitle:"phpinfo" intext:"PHP Version"',
        ],
    }

    # Resolve category or use as raw dork
    category = q.lower().strip()
    is_custom = category not in dork_map
    if is_custom:
        dorks = [q]  # treat as custom dork
        lines = [f"OSINT Dork Search — custom query", "=" * 55, ""]
        # Extract significant words from the query for post-filtering
        query_words = _extract_significant_words(q)
    else:
        dorks = dork_map[category]
        lines = [f"OSINT Dork Search — category: {category}", "=" * 55, ""]
        query_words = []

    _DDGS = None
    for _mod_name in ('ddgs', 'duckduckgo_search'):
        try:
            _mod = __import__(_mod_name, fromlist=['DDGS'])
            _DDGS = getattr(_mod, 'DDGS', None)
            if _DDGS:
                break
        except ImportError:
            continue

    for dork in dorks:
        lines.append(f"  Query: {dork}")
        lines.append("  " + "-" * 50)
        try:
            if _DDGS:
                with _DDGS() as ddgs:
                    count = 0
                    for r in ddgs.text(dork, max_results=5):
                        title = r.get("title", "")[:80]
                        href = r.get("href", "")
                        if is_custom and not _result_relevant(title, href, query_words):
                            continue
                        count += 1
                        lines.append(f"  [{count}] {title}")
                        lines.append(f"      {href}")
                    if count == 0:
                        lines.append("  (No relevant results)")
            else:
                lines.append("  (DuckDuckGo search library not available)")
        except Exception as e:
            lines.append(f"  (Error: {e})")
        lines.append("")

    if not is_custom:
        lines.append("  ---")
        lines.append("  Use 'osint dork <custom dork>' to run any Google dork.")
    return "\n".join(lines)

@staticmethod
def _osint(query: str) -> str:
    text = str(query or "").strip()
    tokens = text.split()
    extra = []
    if tokens:
        command = tokens[0].lower()
        target = ""
        if command in {"domain", "ip", "email", "username", "phone", "url"} and len(tokens) > 1:
            target = tokens[1]
        elif command not in {
            "help", "-h", "--help", "?", "search", "dork", "camera",
            "flight", "flight_tracker", "youtube",
        }:
            target = tokens[0]
        target = target.strip("<>").strip()
        if "@" in target and not target.startswith("http"):
            target = target.rsplit("@", 1)[-1]
        host = re.sub(r"^https?://", "", target).split("/")[0]
        host = host.split(":")[0].strip(".")
        if host and re.fullmatch(r"[A-Za-z0-9_.-]+", host):
            extra.extend([host, f"*.{host}"])
    with extra_egress_hosts(extra):
        return _osint_impl(query)

@staticmethod
def _osint_impl(query: str) -> str:
    query = query.strip()
    if not query or query.lower() in ("help", "-h", "--help", "?"):
        return (
            "  OSINT COMMAND REFERENCE\n"
            "  " + "=" * 50 + "\n\n"
            "  QUERY                              WHAT IT DOES\n"
            "  " + "-" * 70 + "\n"
            "  osint example.com                  DNS, SSL, subdomains, tech stack, whois\n"
            "  osint 8.8.8.8                      Geolocation, reverse DNS, IP info\n"
            "  osint user@domain.com              Email domain/MX analysis + dork enrichment\n"
            "  osint username                     Checks GitHub, Twitter, Reddit, Instagram, etc.\n"
            "  osint target1 | target2 | target3  Batch OSINT on multiple targets\n"
            "  osint search <query>               Web search + dork enrichment\n"
            "  osint dork <category>              Google dorking (cameras|admin|logs|config|db|docs|cloud|dev|servers)\n"
            "  osint dork <custom dork>           Run any dork string directly\n"
            "  osint camera <country>             Finds all open cameras (webcam/CCTV/IP cam/livestream) + dorks\n"
         "  osint flight <callsign|airline>    Track live flights by number, airline, or country\n"
         "  osint flight_tracker [lat lon r]   Live flights near coordinates or worldwide\n"
          "  osint youtube <url>                Fetch transcript + comments + LLM analysis\n"
          "  osint <youtube_url>                Same — auto-detects YouTube links\n"
          "                                   Add youtube_api_key to config.json for full comment text\n\n"
            "  All standard targets (domain, IP, email, phone, username) also auto-run\n"
            "  relevant dork searches and enrich the results.\n"
        )
    osint = OSINT()
    sec = "=" * 55
    report_sections = []

    # ── CAMERA QUERY ──
    if query.startswith("camera"):
        terms = query[6:].strip()
        dork_target = terms or "camera"
        cam_report = _webcam_search(terms or "camera")
        report_sections.append(cam_report)
        dork_cam = _dork_search("cameras")
        report_sections.append(f"\n{sec}\n  ENRICHED: CAMERA DORK RESULTS\n{sec}\n" + dork_cam)
        import re as _re
        for prep in ["in ", "from ", "at ", "of ", "for "]:
            if prep in dork_target.lower():
                country = dork_target.lower().split(prep, 1)[1].strip().split()[0] if dork_target.lower().split(prep, 1)[1].strip() else ""
                if country:
                    cc_dork = _dork_search(f"webcam {country}")
                    report_sections.append(f"\n  ENRICHED: DORK FOR {country.upper()}\n" + "-" * 50 + "\n" + cc_dork)
                break
        cam_lines = cam_report.split("\n")
        ip_count = sum(1 for l in cam_lines if l.strip().startswith("http://") and not l.strip().startswith("http://<"))
        report_sections.append(f"\n{sec}\n  ANALYSIS: {ip_count} camera IPs discovered. Combine with section 5 URL patterns to test access.")
        return "\n".join(report_sections)

    # ── FLIGHT QUERY ──
    if query.startswith("flight_tracker"):
        q = query[15:].strip().lstrip(":").strip()
        return flight_tracker(q)
    if query == "flight":
        return "  Usage: osint flight <callsign | airline | country>\n  Examples:\n    osint flight AI101        (by callsign)\n    osint flight India        (by country)\n    osint flight_tracker      (worldwide snapshot)\n    osint flight_tracker 27.71 85.32 100  (regional)"
    if query.startswith("flight "):
        q = query[7:].strip().lstrip(":").strip()
        return flight_search(q)

    # ── DORK QUERY ──
    if query.startswith("dork"):
        dork_q = query[4:].strip().lstrip(":").strip()
        return _dork_search(dork_q)

    # ── SEARCH ──
    if query.startswith("search "):
        terms = query[7:]
        report_sections.append(f"\n{sec}\n  OSINT WEB SEARCH: {terms}\n{sec}\n")
        result = _tools()._web_search(terms)
        report_sections.append(result[:1500])
        dork_result = _dork_search(terms)
        report_sections.append(f"\n{sec}\n  DORK ENRICHMENT\n{sec}\n" + dork_result)
        return "\n".join(report_sections)

    # ── YOUTUBE TRANSCRIPT ──
    if query.lower().startswith("youtube ") or re.search(r'(https?://)?(www\.)?(youtube\.com|youtu\.be)/', query):
        if query.lower().startswith("youtube "):
            yt_url = query[8:].strip()
        else:
            yt_url = query
        result = _tools()._youtube_transcript(yt_url)
        report_sections.append(f"\n{sec}\n  YOUTUBE TRANSCRIPT\n{sec}\n{result}")
        return "\n".join(report_sections)

    # ── STANDARD OSINT TARGETS (domain, IP, email, phone, username) ──
    target = query
    location_context = None

    # Parse username + optional location suffix
    # e.g. "arbind.shah Nepal" → username="arbind.shah", location="Nepal"
    #      "john doe" → no split (whole thing is username)
    if " " in query and " | " not in query:
        words = query.split()
        for i in range(len(words) - 1, 0, -1):
            candidate = " ".join(words[i:]).lower().replace(" ", "_")
            if candidate in _LOCATIONS or words[i].lower() in _LOCATIONS:
                location_context = " ".join(words[i:])
                target = " ".join(words[:i])
                break

    # Run standard OSINT gathering
    if " | " in query:
        targets = [t.strip() for t in query.split(" | ") if t.strip()]
        data = osint.gather_batch(targets)
        report_sections.append(osint.summary())
    else:
        data = osint.gather(target)
        report_sections.append(osint.summary())

    # Enrich with dorks for the target
    target_type = osint.results.get("type", "unknown") if hasattr(osint, 'results') and osint.results else "unknown"
    dork_categories = []
    if target_type == "email":
        domain = target.split("@")[1] if "@" in target else target
        dork_categories = [domain, target.split("@")[0], "email"]
    elif target_type == "phone":
        dork_categories = [target, "phone"]
    elif target_type == "domain":
        dork_categories = [target, "admin", "config"]
    elif target_type == "username":
        if location_context:
            dork_categories = [f"{target} {location_context}", target]
        else:
            dork_categories = [target]
    elif target_type == "ip":
        dork_categories = [target, "servers"]
    else:
        dork_categories = [target]

    for dcat in dork_categories[:3]:
        if dcat:
            try:
                dork_out = _dork_search(dcat)
                report_sections.append(f"\n{sec}\n  DORK ENRICHMENT: {dcat}\n{sec}\n{dork_out}")
            except Exception as exc:
                note_swallowed(exc, "tool_osint_tools._osint_impl")

    return "\n".join(report_sections)

@staticmethod
def _ghostcam_scan(action: str = "") -> str:
    import subprocess as _sp
    import os as _os

    action = action.strip().lower()
    if action == "stop":
        if _tools()._ghostcam_process:
            try:
                _tools()._ghostcam_process.terminate()
                _tools()._ghostcam_process.wait(timeout=5)
            except Exception:
                try:
                    _tools()._ghostcam_process.kill()
                except Exception as exc:
                    note_swallowed(exc)
            _tools()._ghostcam_process = None
            return "ghostcam-finder stopped."
        return "ghostcam-finder is not running."

    gc_path = _os.path.join(_os.getcwd(), "ghostcam-finder")
    if not _os.path.isdir(gc_path):
        return "ghostcam-finder not found. Clone it first:\n  git clone https://github.com/Hidden-Layer-Media/ghostcam-finder.git"
    pkg_json = _os.path.join(gc_path, "package.json")
    if not _os.path.isfile(pkg_json):
        return "ghostcam-finder incomplete (no package.json)."
    try:
        _tools()._ghostcam_process = _sp.Popen(
            ["npx.cmd", "vite", "--host", "0.0.0.0", "--port", "5173"],
            cwd=gc_path,
            stdout=_sp.DEVNULL, stderr=_sp.DEVNULL,
            creationflags=_sp.CREATE_NO_WINDOW,
        )
        return ("ghostcam-finder (omnieye) starting on http://localhost:5173\n"
                "Open in browser to browse unsecured webcam streams.\n"
                "Use 'ghostcam stop' to kill the process.")
    except Exception as e:
        return f"Failed to start ghostcam-finder: {e}"
