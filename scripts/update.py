"""Build a TVBox type-1 subscription. All media checks use bounded samples."""
import concurrent.futures
import datetime as dt
import gzip
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import urllib.parse as url

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
SECTIONS = ["漫剧", "AI真人剧", "AI漫剧", "短剧"]
FFMPEG = os.getenv("FFMPEG", "ffmpeg")
SAMPLES = 3
KEEP_HOURS = 72


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else default


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    tmp.replace(path)


def target(address):
    # Pin every connection, including redirects, to a validated public IPv4 address.
    p = url.urlsplit(address)
    if (p.scheme != "https" or p.port not in (443, None) or not p.hostname
            or p.username is not None or p.password is not None
            or not re.fullmatch(r"[a-z0-9.-]+", p.hostname)
            or "\\" in address or any(ord(c) <= 32 for c in address)):
        raise ValueError("URL")
    addr = socket.gethostbyname(p.hostname)
    ip = ipaddress.ip_address(addr)
    # Optional support for a local DNS proxy using the benchmark range.
    local = (not os.getenv("CI") and os.getenv("LOCAL_FAKE_DNS") == "1"
             and ip in ipaddress.ip_network("198.18.0.0/15"))
    if not local and (not ip.is_global or ip.is_multicast):
        raise ValueError("IP")
    return f"{p.hostname}:443:{addr}"


def fetch(address, segment=False):
    limit = 4 * 1024 * 1024
    for _ in range(4):
        pin = target(address)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "body"
            cmd = ["curl", "-q", "-gsS", "--noproxy", "*", "--proto", "=https",
                   "--resolve", pin, "--connect-timeout", "5", "--max-time", "14",
                   "--max-filesize", str(limit), "--output", str(path),
                   "--write-out", "%{http_code}\n%{redirect_url}"]
            if segment:
                cmd += ["--range", "0-1048575"]
            result = subprocess.run(cmd + ["--", address], capture_output=True, timeout=18)
            status, _, location = result.stdout.decode().partition("\n")
            if result.returncode:
                raise ValueError("curl_" + str(result.returncode))
            if status in {"301", "302", "303", "307", "308"} and location:
                address = location
                continue
            if status not in {"200", "206"}:
                raise ValueError("HTTP_" + status)
            data = path.read_bytes()
            if data.startswith(b"\x1f\x8b") and not segment:
                with gzip.open(path, "rb") as stream:
                    data = stream.read(limit + 1)
            if len(data) > limit:
                raise ValueError("size")
            return address, data
    raise ValueError("redirects")


def query(api, **params):
    if params:
        api += ("&" if "?" in api else "?") + url.urlencode(params)
    return json.loads(fetch(api)[1].decode("utf-8-sig"))


def site_for(source, tid=None):
    kw = source.get("keyword")
    api = source["api"]
    if kw:
        api += "?" + url.urlencode({"wd": kw})
    elif tid is not None:
        api += "?" + url.urlencode({"t": tid})
    searchable = int(not kw and source.get("search", True))
    return dict(key=source["key"], name=source["name"], type=1, api=api,
                categories=[source["category"]], searchable=searchable,
                quickSearch=searchable, filterable=0)


def playlist(entry):
    for _ in range(3):
        base, data = fetch(entry)
        lines = [s.strip() for s in data.decode("utf-8-sig").splitlines() if s.strip()]
        if not lines or lines[0] != "#EXTM3U":
            raise ValueError("m3u8")
        links = [s for s in lines if not s.startswith("#")]
        if not links:
            raise ValueError("empty")
        if any(s.startswith("#EXT-X-STREAM-INF:") for s in lines):
            entry = url.urljoin(base, links[0])
            continue
        if not any(s.startswith("#EXTINF:") for s in lines):
            raise ValueError("EXTINF")
        if any(s.startswith("#EXT-X-KEY:") and "METHOD=NONE" not in s for s in lines):
            raise ValueError("encrypted")
        return url.urljoin(base, links[len(links) // 3])
    raise ValueError("depth")


def decode(data):
    # Only pass MPEG-TS payload bytes to FFmpeg. No remote URLs or file access.
    offset = next((i for i in range(min(len(data), 512))
                   if data[i:i+188*8:188] == b"G" * 8), None)
    if offset is None:
        raise ValueError("TS")
    cmd = [FFMPEG, "-v", "error", "-nostdin", "-protocol_whitelist", "pipe",
           "-threads", "1", "-f", "mpegts", "-i", "pipe:0", "-map", "0:v:0",
           "-frames:v", "1", "-vf", "scale=16:16", "-pix_fmt", "gray",
           "-threads", "1", "-f", "rawvideo", "pipe:1"]
    p = subprocess.run(cmd, input=data[offset:], capture_output=True, timeout=12)
    if p.returncode or len(p.stdout) != 256:
        raise ValueError(f"decode_rc{p.returncode}_n{len(p.stdout)}")


def attempt(stage, action, *args, **kwargs):
    try:
        return action(*args, **kwargs)
    except Exception as error:
        raise ValueError(stage + "_" + reason(error)) from error


def sample(api, row):
    vid = str(row["vod_id"])
    detail = attempt("detail", query, api, ac="detail", ids=vid)["list"][0]
    if str(detail["vod_id"]) != vid:
        raise ValueError("id")
    first = detail["vod_play_url"].split("$$$")[0].split("#")[0].split("$")[-1]
    if not url.urlsplit(first).path.endswith(".m3u8"):
        raise ValueError("HLS")
    segment = attempt("playlist", playlist, first)
    decode(attempt("segment", fetch, segment, segment=True)[1])


def reason(exc):
    if type(exc) == ValueError and re.fullmatch("[a-zA-Z0-9_-]{1,32}", str(exc)):
        return str(exc)
    return type(exc).__name__


def check(source):
    site = site_for(source)
    result = dict(key=site["key"], section=source["section"], name=site["name"],
                  passed=0, tested=0, errors=[])
    try:
        api = site["api"]
        category = source["category"]
        classes = query(api, ac="list")["class"]
        tid = next(c["type_id"] for c in classes if c["type_name"] == category)
        if not str(tid).isdigit():
            raise ValueError("invalid_category")
        result["tid"] = str(tid)
        api = site_for(source, tid)["api"]
        home = query(api)
        if not any(c["type_name"] == category for c in home["class"]):
            raise ValueError("home_class")
        if not any(v["type_name"] == category for v in home["list"]):
            raise ValueError("home_items")
        rows = query(api, ac="detail", t=tid, pg=1)["list"]
        rows = [r for r in rows if r.get("type_name") == category]
        if source.get("keyword"):
            pattern = (r"AI真人|真人AI|仿真人" if source["section"] == "AI真人剧"
                       else re.escape(source["keyword"]))
            rows = [r for r in rows if re.search(pattern, r["vod_name"], re.I)]
        rows = list({r["vod_id"]: r for r in rows}.values())
        if not rows:
            raise ValueError("no_matches")
        # Rotate the sample across the first page over successive days.
        offset = dt.datetime.now(dt.timezone.utc).date().toordinal() % len(rows)
        for row in (rows[offset:] + rows[:offset])[:SAMPLES]:
            result["tested"] += 1
            try:
                sample(api, row)
                result["passed"] += 1
            except Exception as exc:
                result["errors"].append(reason(exc))
    except Exception as exc:
        result["errors"].append(reason(exc))
    print(site["key"], result["passed"], result["tested"], result["errors"], flush=True)
    return result


def build(sources, results, previous, now):
    old = {r["key"]: r for r in previous.get("checks", [])}
    current, fallback = [], []
    for source, r in zip(sources, results, strict=True):
        last = old.get(r["key"], {})
        if "tid" not in r and "tid" in last:
            r["tid"] = last["tid"]
        site = site_for(source, r.get("tid"))
        r["state"] = "offline"
        if r["passed"] >= 2:
            r.update(state="ok", last_ok=now.isoformat(), checked_api=site["api"],
                     checked_category=source["category"])
            current.append(site)
        elif (last.get("last_ok") and last.get("checked_api") == site["api"]
              and last.get("checked_category") == source["category"]
              and dt.timedelta(0) <= now - dt.datetime.fromisoformat(last["last_ok"])
              < dt.timedelta(hours=KEEP_HOURS)):
            r.update(state="cached", last_ok=last["last_ok"], checked_api=site["api"],
                     checked_category=source["category"])
            site["name"] += "（待复检）"
            fallback.append(site)
    status = dict(updated_at=now.isoformat(), verified=len(current), cached=len(fallback),
                  coverage=[k for k in SECTIONS if any(r["section"] == k and
                            r["state"] == "ok" for r in results)], checks=results)
    return {"sites": current + fallback}, status


def main():
    if not shutil.which(FFMPEG):
        raise RuntimeError("FFmpeg required")
    sources = read(ROOT / "config/sources.json")
    if not sources or len({s["key"] for s in sources}) != len(sources):
        raise ValueError("empty or duplicate sources")
    OUT.mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        checks = list(pool.map(check, sources))
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).replace(microsecond=0)
    previous = read(OUT / "status.json", {})
    data, status = build(sources, checks, previous, now)
    cloud = os.getenv("GITHUB_ACTIONS") == "true"
    status["origin"] = "github" if cloud else "local"
    status["preserved_previous"] = not bool(data["sites"])
    if cloud:
        # Regional CDN restrictions must not erase a more complete local check.
        recent_local = (previous.get("origin") == "local"
                        and previous.get("verified", 0) > status["verified"]
                        and now - dt.datetime.fromisoformat(previous["updated_at"])
                        < dt.timedelta(hours=24))
        if (recent_local or len(status["coverage"]) < len(SECTIONS)) and (OUT / "tvbox.json").exists():
            status["preserved_previous"] = True
        save(OUT / "cloud.json", status)
        if status["preserved_previous"]:
            print("Cloud coverage incomplete. Preserving the previous subscription.")
            return
    if data["sites"]:
        save(OUT / "tvbox.json", data)
    save(OUT / "status.json", status)
    print("Verified sections", status["coverage"])


if __name__ == "__main__":
    main()
