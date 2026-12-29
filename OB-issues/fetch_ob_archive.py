#!/usr/bin/env python3
"""
ITU Operational Bulletin archive downloader.

Crawls the ITU publications catalog (per-year listings, then per-issue
pages), collects the original files (Word, PDF, or ZIP) for the
Operational Bulletin issues, and stages them under OB-issues/ with a
checksummed manifest.

Scope control (see service-publications-docs#149):
  --missing   download issues NOT in the normalized corpus (extraction targets)
  --held      download issues already normalized (distribution-only)
  --issue N   fetch one indexed issue without crawling the catalog (repeatable)
  default: --missing

Resumable: existing files are skipped; the manifest is append-only JSONL.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import time

BASE = "https://www.itu.int"
YEAR_URL = BASE + "/en/publications/ITU-T/Pages/publications.aspx?parent=T-SP-OB&version_date={year}"
ISSUE_URL = BASE + "/en/publications/ITU-T/Pages/publications.aspx?parent=T-SP-OB.{no}-{year}"
STAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)))
HAVE_FILE = "/tmp/have.txt"
DELAY = 0.8
TIMEOUT = 120

index_path = os.path.join(STAGE, "index.json")
manifest_path = os.path.join(STAGE, "manifest.jsonl")


def log(msg):
    print(msg, flush=True)


def curl(url, out=None):
    cmd = ["curl", "-s", "-L", "--fail", "--max-time", str(TIMEOUT), url]
    if out:
        cmd += ["-o", out]
    for attempt in range(3):
        r = subprocess.run(cmd, capture_output=True)
        if r.returncode == 0:
            return r.stdout if not out else True
        time.sleep(2 * (attempt + 1))
    return None if not out else False


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def issue_files(html, no, year):
    prefix = f"T-SP-OB.{no}-{year}"
    links = re.findall(r'href="(/dms_pub/[^"]+\.(?:docx?|pdf|zip))"', html, re.I)
    files = sorted({path for path in links if os.path.basename(path).startswith(prefix)})
    documents = [path for path in files if not path.lower().endswith(".zip")]
    return documents or files


def crawl_catalog():
    years = sorted({int(y) for y in re.findall(r"version_date=(\d{4})", curl(YEAR_URL.format(year=1994)).decode("utf-8", "ignore"))})
    log(f"catalog years: {years[0]}-{years[-1]} ({len(years)})")

    issues = {}  # no -> {year, url}
    for year in years:
        html = curl(YEAR_URL.format(year=year))
        if not html:
            log(f"YEAR {year}: fetch failed")
            continue
        html = html.decode("utf-8", "ignore")
        found = sorted({int(m) for m in re.findall(r"T-SP-OB\.(\d{3,4})-%s" % year, html)})
        for no in found:
            issues[no] = {"year": year, "url": ISSUE_URL.format(no=no, year=year)}
        log(f"YEAR {year}: {len(found)} issues ({found[0] if found else '-'}..{found[-1] if found else '-'})")
        time.sleep(DELAY)

    with open(index_path, "w") as f:
        json.dump({str(k): v for k, v in sorted(issues.items())}, f, indent=1)
    log(f"index written: {len(issues)} issues online")
    return issues


def select_issues(argv=None):
    parser = argparse.ArgumentParser(description="Download ITU Operational Bulletins")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--issue", type=int, action="append", help="indexed issue number (repeatable)")
    scope.add_argument("--held", action="store_true", help="download normalized issues")
    scope.add_argument("--missing", action="store_true", help="download missing issues (default)")
    args = parser.parse_args(argv)

    if args.issue:
        with open(index_path) as f:
            index = json.load(f)
        for no in args.issue:
            if str(no) not in index:
                parser.error(f"OB {no} is not in {index_path}")
        return {no: index[str(no)] for no in args.issue}

    if args.held:
        targets = set()
        if os.path.exists(HAVE_FILE):
            with open(HAVE_FILE) as f:
                targets = set(map(int, f.read().split()))
    else:
        targets = set(range(670, 955)) | {966} | set(range(1, 669))
    issues = {no: info for no, info in crawl_catalog().items() if no in targets}
    mode = "held" if args.held else "missing"
    log(f"mode={mode}: {len(issues)} target issues online")
    return issues


def download(issues, manifest):
    ok = fail = 0
    for i, (no, info) in enumerate(sorted(issues.items())):
        year = info["year"]
        html = curl(info["url"])
        if not html:
            log(f"OB {no}: issue page fetch FAILED")
            fail += 1
            continue
        html = html.decode("utf-8", "ignore")
        files = issue_files(html, no, year)
        d = os.path.join(STAGE, f"T-SP-OB.{no}-{year}")
        os.makedirs(d, exist_ok=True)
        for path in files:
            name = path.rsplit("/", 1)[-1]
            out = os.path.join(d, name)
            if os.path.exists(out) and os.path.getsize(out) > 0:
                continue
            got = curl(BASE + path, out=out)
            if got and os.path.getsize(out) > 0:
                rec = {"issue": no, "year": year, "file": name, "bytes": os.path.getsize(out),
                       "sha256": sha256(out), "url": BASE + path}
                manifest.write(json.dumps(rec) + "\n")
                manifest.flush()
                ok += 1
            else:
                log(f"OB {no}: download FAILED {name}")
                fail += 1
            time.sleep(DELAY)
        log(f"[{i + 1}/{len(issues)}] OB {no} ({year}): {len(files)} files")
    log(f"DONE ok={ok} fail={fail}")


if __name__ == "__main__":
    issues = select_issues()
    with open(manifest_path, "a") as manifest:
        download(issues, manifest)
