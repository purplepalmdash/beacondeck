#!/usr/bin/env python3
"""Sync release artifacts from GitHub Actions to a Gitee release.

Environment:
    GITEE_TOKEN   required personal access token for gitee.com
    GITEE_OWNER   default dash1218
    GITEE_REPO    default beacondeck
    GITEE_USER    git username for tag push (default = GITEE_OWNER)

Behaviour:
  1. Push the release tag to Gitee over HTTPS (optional, --push-tag).
  2. Create or update the Gitee release for that tag.
  3. Upload the artifact files as release attachments.
  4. If any upload fails, update the release body so the page tells the
     user to download from the GitHub Release instead.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import release_notes  # noqa: E402

API = "https://gitee.com/api/v5"


def log(msg: str) -> None:
    print(msg, flush=True)


def api(method: str, path: str, params=None, form=None, files=None, token=None, timeout=120):
    params = dict(params or {})
    if token:
        params["access_token"] = token
    url = API + path
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = None
    headers = {"User-Agent": "beacondeck-release-sync"}
    if files:
        boundary = "----beacondeck" + uuid.uuid4().hex
        parts = []
        for k, v in (form or {}).items():
            parts.append(
                ('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                 % (boundary, k, v)).encode("utf-8"))
        for field, filepath in files.items():
            fn = os.path.basename(filepath)
            ctype = mimetypes.guess_type(fn)[0] or "application/octet-stream"
            parts.append(
                ('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n'
                 'Content-Type: %s\r\n\r\n' % (boundary, field, fn, ctype)).encode("utf-8"))
            with open(filepath, "rb") as fh:
                parts.append(fh.read())
            parts.append(b"\r\n")
        parts.append(("--%s--\r\n" % boundary).encode("ascii"))
        data = b"".join(parts)
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
    elif form is not None:
        data = urllib.parse.urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            body = json.loads(raw.decode("utf-8")) if raw else None
            return resp.status, body
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = raw.decode("utf-8", "replace")
        return exc.code, body
    except Exception as exc:  # network error etc.
        return 0, str(exc)


def sanitize(text: str, token: str) -> str:
    if token:
        text = text.replace(token, "***")
    return text


def push_tag(tag: str, owner: str, repo: str, user: str, token: str) -> bool:
    url = "https://%s:%s@gitee.com/%s/%s.git" % (
        urllib.parse.quote(user, safe=""), urllib.parse.quote(token, safe=""), owner, repo)
    try:
        proc = subprocess.run(
            ["git", "push", "--force", url,
             "refs/tags/%s:refs/tags/%s" % (tag, tag)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    except Exception as exc:  # noqa: BLE001
        log("tag push failed: %s" % sanitize(str(exc), token))
        return False
    out = sanitize(proc.stdout or "", token).strip()
    if proc.returncode == 0:
        log("tag %s pushed to gitee %s/%s" % (tag, owner, repo))
        return True
    log("tag push to gitee failed (rc=%d): %s" % (proc.returncode, out[-500:]))
    return False


def find_release(owner: str, repo: str, tag: str, token: str):
    code, body = api("GET", "/repos/%s/%s/releases" % (owner, repo),
                     params={"per_page": 100, "page": 1}, token=token)
    if code == 200 and isinstance(body, list):
        for rel in body:
            if rel.get("tag_name") == tag:
                return rel
    return None


def get_release(owner: str, repo: str, release_id, token: str):
    code, body = api("GET", "/repos/%s/%s/releases/%s" % (owner, repo, release_id), token=token)
    if code == 200 and isinstance(body, dict):
        return body
    return None


def set_release_body(owner: str, repo: str, release_id, name: str, body: str, token: str):
    code, resp = api("PATCH", "/repos/%s/%s/releases/%s" % (owner, repo, release_id),
                     form={"name": name, "body": body, "prerelease": "false"}, token=token)
    if code not in (200, 201):
        log("warning: update release body returned %s: %s" % (code, sanitize(str(resp)[:300], token)))
    return code in (200, 201)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--version", required=True)
    ap.add_argument("--tag")
    ap.add_argument("--github-url")
    ap.add_argument("--files", nargs="*", default=[])
    ap.add_argument("--push-tag", action="store_true")
    ap.add_argument("--note-only", action="store_true",
                    help="only create/update the release page with a note pointing to GitHub (no attachments)")
    args = ap.parse_args(argv)

    token = os.environ.get("GITEE_TOKEN", "").strip()
    owner = os.environ.get("GITEE_OWNER", "dash1218")
    repo = os.environ.get("GITEE_REPO", "beacondeck")
    user = os.environ.get("GITEE_USER", owner)
    tag = args.tag or ("v" + args.version)
    github_url = args.github_url or (
        "https://github.com/%s/releases/tag/%s" % (release_notes.GITHUB_REPO, tag))

    if not token:
        log("ERROR: GITEE_TOKEN secret is not set; cannot sync the Gitee release.")
        log("Add a Gitee personal access token as the repository secret GITEE_TOKEN "
            "and re-run the workflow.")
        return 1

    if not args.note_only:
        for path in args.files:
            if not os.path.isfile(path):
                log("ERROR: missing release file: %s" % path)
                return 1

    if args.push_tag:
        push_tag(tag, owner, repo, user, token)  # best effort; release API may create the tag

    body = release_notes.render(args.version, tag=tag, github_url=github_url)
    if args.note_only:
        body = ("> 📦 **本页仅提供版本说明，不提供安装包附件。**\n"
                ">\n"
                "> 请前往 GitHub Release 下载本版本的全部安装包（`.deb` / 便携包 / `SHA256SUMS.txt`）：%s\n\n"
                % github_url) + body
    title = "v%s · 锋火台 BeaconDeck" % args.version

    rel = find_release(owner, repo, tag, token)
    if rel:
        rid = rel.get("id")
        code, resp = api("PATCH", "/repos/%s/%s/releases/%s" % (owner, repo, rid),
                         form={"tag_name": tag, "name": title, "body": body,
                               "prerelease": "false"}, token=token)
        if code not in (200, 201):
            log("ERROR: update Gitee release failed: %s %s" % (code, sanitize(str(resp)[:400], token)))
            return 2
        log("updated existing Gitee release id=%s (%s)" % (rid, rel.get("html_url", "")))
    else:
        code, resp = api("POST", "/repos/%s/%s/releases" % (owner, repo),
                         form={"tag_name": tag, "name": title, "body": body,
                               "prerelease": "false", "target_commitish": "main"}, token=token)
        if code not in (200, 201) or not isinstance(resp, dict):
            log("ERROR: create Gitee release failed: %s %s" % (code, sanitize(str(resp)[:400], token)))
            return 2
        rel = resp
        rid = rel.get("id")
        log("created Gitee release id=%s (%s)" % (rid, rel.get("html_url", "")))

    if args.note_only:
        log("Gitee release note page synced (no attachments): %s" % rel.get("html_url", ""))
        return 0

    # refresh release details (assets) before uploading
    detail = get_release(owner, repo, rid, token) or rel
    assets = detail.get("assets") or []
    wanted = {os.path.basename(p) for p in args.files}
    for asset in assets:
        name = asset.get("name")
        aid = asset.get("id")
        if name in wanted and aid is not None:
            code, _ = api("DELETE", "/repos/%s/%s/releases/%s/attach_files/%s"
                          % (owner, repo, rid, aid), token=token)
            log("removed old attachment %s (http %s)" % (name, code))

    uploaded = 0
    errors = []
    for path in args.files:
        name = os.path.basename(path)
        code, resp = api("POST", "/repos/%s/%s/releases/%s/attach_files" % (owner, repo, rid),
                         files={"file": path}, token=token, timeout=300)
        ok = code in (200, 201) and not (isinstance(resp, dict) and resp.get("error"))
        if ok:
            uploaded += 1
            log("uploaded %s (%s bytes, http %s)" % (name, os.path.getsize(path), code))
        else:
            msg = sanitize(str(resp)[:300], token)
            errors.append("%s: http %s %s" % (name, code, msg))
            log("FAILED to upload %s: http %s %s" % (name, code, msg))

    if errors:
        note = ("> ⚠️ **Gitee 附件同步失败/不完整**：%s\n"
                ">\n"
                "> 请前往 GitHub Release 下载本版本的全部附件：%s\n\n"
                % ("；".join(errors)[:500], github_url))
        set_release_body(owner, repo, rid, title, note + body, token)
        log("Gitee attachment sync incomplete (%d/%d uploaded); release page updated to point to GitHub: %s"
            % (uploaded, len(args.files), github_url))
        return 3

    # ensure the body is the clean one after a successful (re)sync
    set_release_body(owner, repo, rid, title, body, token)
    log("Gitee release synced: %d/%d attachments" % (uploaded, len(args.files)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())