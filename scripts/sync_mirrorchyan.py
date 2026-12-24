"""Sync verified public community releases. Uses only Python stdlib and GitHub CLI."""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
import urllib.parse

REPO = "Chuanye-0v0/MaaUma-Base"
RID = "MaaUma-Base"
API = "/api/resources/" + RID + "/versions"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def plan(tag, prerelease):
    require(re.fullmatch(r"v\d+\.\d+\.\d+(?:-beta\.\d+)?", tag), "Invalid release tag")
    beta = "-beta." in tag
    require(beta is prerelease, "Release type and tag do not agree")
    return ("beta" if beta else "stable"), f"maauma-community-{tag[1:]}-windows-x64.zip"


def prepare(folder):
    tag = os.environ["TAG"]
    require(re.fullmatch(r"v[0-9a-z.\-]{5,40}", tag), "Invalid tag")
    release = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/releases/tags/{tag}"]))
    require(not release["draft"] and release["published_at"] and release["tag_name"] == tag,
            "Release must already be public")
    channel, name = plan(tag, release["prerelease"])
    notes_only = os.environ.get("NOTES_ONLY", "").lower() == "true"
    if not notes_only:
        matches = [a for a in release["assets"] if a["name"] == name and a["state"] == "uploaded"]
        require(len(matches) == 1, "Expected one matching Windows x64 ZIP")
        subprocess.run(["gh", "release", "download", tag, "-R", REPO, "-p", name,
                        "-p", "SHA256SUMS.txt", "-D", str(folder)], check=True)
        path = folder / name
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        lines = (folder / "SHA256SUMS.txt").read_text("utf-8-sig").splitlines()
        require([s.split() for s in lines if s.endswith(" " + name)] == [[digest, name]]
                and matches[0]["digest"] == "sha256:" + digest
                and path.stat().st_size == matches[0]["size"], "Release digest mismatch")
    (folder / "release.json").write_text(json.dumps(dict(
        tag=tag, name=name, channel=channel, notes=release.get("body") or "", notes_only=notes_only)))
    print("Verified", tag, channel, name, flush=True)


def api(method, path, data=None, *, json_body=False):
    token = os.environ["MIRROR_TOKEN"].strip()
    require(token, "Missing MirrorChyanUploadToken")
    headers = {"Authorization": token, "User-Agent": "MaaUma-Release/1"}
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json" if json_body else "application/x-www-form-urlencoded"
        body = json.dumps(data).encode() if json_body else urllib.parse.urlencode(data).encode()
    with closing(http.client.HTTPSConnection("mirrorchyan.com", timeout=60)) as conn:
        conn.request(method, path, body, headers)
        response = conn.getresponse()
        require(response.status == 200, f"Mirror API HTTP {response.status}")
        result = json.loads(response.read(1048576))
        require(result.get("code", 0) == 0, "Mirror API rejected operation")
        return result.get("data") or {}


def send_file(ticket, path, name):
    url = urllib.parse.urlsplit(ticket["host"])
    require(url.scheme == "https" and url.hostname and not url.username and not url.password
            and url.port in (None, 443), "Invalid upload URL")
    fields = {"success_action_status": "200", "name": ticket["name"], "signature": ticket["signature"],
              "key": ticket["key"], "policy": ticket["policy"], "OSSAccessKeyId": ticket["access_key"],
              "Content-Disposition": f'attachment; filename="{name}"'}
    boundary = secrets.token_hex(24)
    header = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                     for k, v in fields.items())
    prefix = (header + f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"'
              '\r\nContent-Type: application/zip\r\n\r\n').encode()
    suffix = f"\r\n--{boundary}--\r\n".encode()
    # Storage receives only its signed upload form, never the API token.
    with closing(http.client.HTTPSConnection(url.hostname, timeout=300)) as conn:
        conn.putrequest("POST", (url.path or "/") + ("?" + url.query if url.query else ""))
        conn.putheader("Content-Type", "multipart/form-data; boundary=" + boundary)
        conn.putheader("Content-Length", str(len(prefix) + path.stat().st_size + len(suffix)))
        conn.endheaders()
        conn.send(prefix)
        with path.open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                conn.send(chunk)
        conn.send(suffix)
        response = conn.getresponse()
        require(response.status == 200, f"Storage HTTP {response.status}")


def sync(folder):
    info = json.loads((folder / "release.json").read_text())
    tag, channel = info["tag"], info["channel"]
    if not info["notes_only"]:
        filename = f"{RID}-{tag}-win-x64.zip"
        form = dict(name=tag, os="win", arch="x64", channel=channel, filename=filename)
        ticket = api("POST", API, form)
        send_file(ticket, folder / info["name"], filename)
        print("Uploaded ZIP, confirming", flush=True)
        key = api("POST", API+"/callback", dict(form, key=ticket["key"])).get("status_key")
        if key:
            for _ in range(60):
                time.sleep(5)
                status = api("GET", API+"/status?"+urllib.parse.urlencode({"key": key}))["status"]
                if status == 2:
                    break
                require(status == 1, "Mirror processing failed")
            else:
                raise TimeoutError("Mirror processing timed out")
    api("PUT", API+"/release-note", dict(version_name=tag, channel=channel, content=info["notes"]),
        json_body=True)
    print("Mirror sync complete", tag, channel)


if __name__ == "__main__":
    try:
        directory = Path(os.environ["RUNNER_TEMP"]) / "maauma-release"
        directory.mkdir(exist_ok=True)
        {"prepare": prepare, "sync": sync}[sys.argv[1]](directory)
    except Exception as error:
        # Never log signed URLs, API bodies or secrets.
        sys.exit(str(error) if type(error) is ValueError and str(error).startswith(
            ("Mirror API HTTP ", "Storage HTTP ", "Missing MirrorChyanUploadToken")) else
            "Mirror sync failed: " + type(error).__name__)
