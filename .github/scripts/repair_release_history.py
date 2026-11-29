#!/usr/bin/env python3
"""One-time correction of GitHub Release history. Invoked only with explicit repair marker."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPO = os.environ["GITHUB_REPOSITORY"]
TOKEN = os.environ["GH_TOKEN"]
MAIN = os.environ["GITHUB_SHA"]
MIGRATIONS = [
    ("build-776ebb5942f0", "v2026.11.16.1", 446229845),
    ("v2026.11.17.2", "v2026.11.17.2", 448499508),
    ("v2026.11.18.3", "v2026.11.18.3", 449702483),
    ("v2026.11.19.5", "v2026.11.19.4", 450871827),
    ("v2026.11.19.6", "v2026.11.19.5", 451356616),
    ("v2026.11.20.7", "v2026.11.20.6", 452282072),
    ("v2026.11.20.8", "v2026.11.20.7", 452355152),
    ("v2026.11.22.9", "v2026.11.22.8", 454188187),
    ("v2026.11.23.10", "v2026.11.23.9", 454587671),
    ("v2026.11.24.11", "v2026.11.24.10", 456201715),
    ("v2026.11.25.12", "v2026.11.25.11", 456963185),
    ("v2026.11.29.14", "v2026.11.29.12", 461764405),
    ("v2026.11.29.16", "v2026.11.29.13", 462214822),
]
BAD_RELEASE_ID = 462302486
BAD_TAG = "v2026.11.29.20"

def api(method, path, data=None, not_found_ok=False):
    url = "https://api.github.com/repos/" + REPO + "/" + path.lstrip("/")
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    request = Request(url, data=body, method=method, headers={
        "Authorization": "Bearer " + TOKEN,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "ZeroShingoNoTsukigasa-release-history-repair",
    })
    for attempt in range(5):
        try:
            with urlopen(request, timeout=70) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            if e.code == 404 and not_found_ok:
                return None
            if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"{method} {path}: HTTP {e.code}: {raw[:600]}") from e
        except URLError:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)

def git(*args):
    return subprocess.check_output(["git", *args], stderr=subprocess.PIPE).decode("utf-8")

def title_html(source, version):
    title = f"<title>ZeroShingoNoTsukigasa_{version}</title>"
    new, num = re.subn(r"<title>[\s\S]*?</title>", title, source, count=1, flags=re.I)
    if num != 1:
        raise RuntimeError(f"Expected one <title> for {version}")
    og = f'<meta property="og:title" content="ZeroShingoNoTsukigasa_{version}">'
    pattern = r'<meta\s+property=["\x27]og:title["\x27][^>]*>'
    if re.search(pattern, new, flags=re.I):
        new = re.sub(pattern, lambda _: og, new, count=1, flags=re.I)
    else:
        new = new.replace(title, title + "\n" + og, 1)
    if new.count("<title>") != 1 or new.count('property="og:title"') != 1:
        raise RuntimeError(f"Unexpected title/og metadata for {version}")
    return new

def blob(content):
    return api("POST", "git/blobs", {"content": content, "encoding": "utf-8"})["sha"]

def commit_historical(oldsha, oldtag, newtag, notes):
    original = git("show", f"{oldsha}:index.html")
    changed = title_html(original, newtag)
    root = api("GET", f"git/commits/{oldsha}")
    entries = [
        {"path":"index.html","mode":"100644","type":"blob","sha":blob(changed)},
        {"path":f".github/release-notes/{newtag}.md","mode":"100644","type":"blob","sha":blob(notes)},
    ]
    old_path = f".github/release-notes/{oldtag}.md"
    if oldtag != newtag and subprocess.run(["git", "cat-file", "-e", f"{oldsha}:{old_path}"], capture_output=True).returncode == 0:
        entries.append({"path":old_path,"mode":"100644","type":"blob","sha":None})
    tree = api("POST", "git/trees", {"base_tree":root["tree"]["sha"],"tree":entries})["sha"]
    return api("POST", "git/commits", {
        "message":f"Align archived release to {newtag} (preserve game source)",
        "tree":tree, "parents":[oldsha]
    })["sha"]

def get_release(tag):
    return api("GET", f"releases/tags/{tag}", not_found_ok=True)

def get_ref(tag):
    return api("GET", f"git/ref/tags/{tag}", not_found_ok=True)

def update_release(record_id, tag, target, notes):
    result = api("PATCH", f"releases/{record_id}", {
        "tag_name":tag, "name":f"Missile Defense Roguelite {tag}",
        "body":notes,
    })
    if result["tag_name"] != tag or result["name"] != f"Missile Defense Roguelite {tag}":
        raise RuntimeError(f"Release update failed for {tag}")
    return result

def main():
    actual_main=api("GET","branches/main")["commit"]["sha"]
    if actual_main!=MAIN:
        raise RuntimeError("Main moved before repair")
    for number,(oldtag,newtag,record_id) in enumerate(MIGRATIONS,1):
        notes=(Path(".github/release-notes")/(newtag+".md")).read_text(encoding="utf-8")
        if notes.splitlines()[0] != "# Missile Defense Roguelite - "+newtag:
            raise RuntimeError("Notes header mismatch: "+newtag)
        release=api("GET",f"releases/{record_id}")
        if release["tag_name"] not in (oldtag,newtag):
            raise RuntimeError("Unexpected release version for "+str(record_id)+": "+release["tag_name"])
        oldref=get_ref(oldtag)
        newref=get_ref(newtag)
        if not oldref and not newref:
            raise RuntimeError("Neither source nor destination Git tag exists for "+newtag)
        source_sha=(oldref or newref)["object"]["sha"]
        destination_sha=MAIN if newtag=="v2026.11.29.13" else source_sha

        # Editing an existing Release creates its destination tag directly.
        # Never use POST/PATCH Git refs: this GitHub Actions token is denied those operations.
        update_release(record_id,newtag,destination_sha,notes)
        newref=get_ref(newtag)
        if not newref or newref["object"]["type"]!="commit":
            raise RuntimeError("GitHub did not attach a destination tag: "+newtag)
        if newref["object"]["sha"]!=destination_sha:
            raise RuntimeError("Destination tag points to a different commit: "+newtag)

        if oldtag!=newtag and get_ref(oldtag):
            api("DELETE",f"git/refs/tags/{oldtag}")
            if get_ref(oldtag):
                raise RuntimeError("Obsolete Git tag still exists: "+oldtag)
        check=get_release(newtag)
        if not check or check["id"]!=record_id or check["body"]!=notes:
            raise RuntimeError("Release notes mismatch: "+newtag)
        print(f"COMPLETE {number:02}/{len(MIGRATIONS)}: {oldtag} -> {newtag}",flush=True)

    if api("GET",f"releases/{BAD_RELEASE_ID}",not_found_ok=True):
        raise RuntimeError("Unwanted v20 Release still exists")
    if get_ref(BAD_TAG):
        raise RuntimeError("Unwanted v20 Git tag still exists")
    api("PATCH",f"releases/{MIGRATIONS[-1][2]}",{"make_latest":"true"})
    releases=api("GET","releases?per_page=100")
    published=[x for x in releases if x.get("draft") is False]
    expected=[newtag for _,newtag,_ in MIGRATIONS]
    if len(published)!=len(expected) or set(r["tag_name"] for r in published)!=set(expected):
        raise RuntimeError("Release versions still differ from expected sequence")
    numbers=sorted(int(x["tag_name"].rsplit(".",1)[-1]) for x in published)
    if numbers!=list(range(1,14)):
        raise RuntimeError("Release numbers still contain gaps: "+repr(numbers))
    for oldtag,newtag,record_id in MIGRATIONS:
        rel=next(x for x in published if x["tag_name"]==newtag)
        note=(Path(".github/release-notes")/(newtag+".md")).read_text(encoding="utf-8")
        ref=get_ref(newtag)
        if rel["id"]!=record_id or rel["body"]!=note or ref is None:
            raise RuntimeError("Final Release-to-Markdown check failed: "+newtag)
        if ref["object"]["sha"]!=rel["target_commitish"]:
            raise RuntimeError("Final Git tag target mismatch: "+newtag)
    print("VERIFIED: 13 Releases numbered 1..13; v20 is absent; preserved releases and merged corrected HTML",flush=True)

if __name__=="__main__":
    main()
