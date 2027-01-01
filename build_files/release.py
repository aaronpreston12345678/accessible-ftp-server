"""Adds the EXE files to the draft release and publishes it once all files match.
The GitHub token stays in memory: it is never printed or saved."""
import hashlib, json, os, subprocess, sys, urllib.request, urllib.error, urllib.parse
USER, REPO, TAG = "aaronpreston12345678", "aaronpreston12345678/accessible-ftp-server", "v1.4.1"
OUT = sys.argv[1]; NAMES = ["AccessibleFTPServer-Setup.exe", "AccessibleFTPServer-Portable.exe", "README.txt"]
say = lambda *a: print(*a, flush=True)
env = {**os.environ, "GCM_GITHUB_AUTHMODES": "browser", "GCM_INTERACTIVE": "always"}
say("waiting for approval in the web browser")
r = subprocess.run(["git", "credential-manager", "get"], input=f"protocol=https\nhost=github.com\nusername={USER}\n\n",
                   text=True, capture_output=True, env=env)
token = dict(l.split("=", 1) for l in r.stdout.splitlines() if "=" in l).get("password")
if not token: sys.exit("no approval: " + r.stderr.strip()[-400:])
def call(method, url, body=None, kind="application/json", secs=60):
    q = urllib.request.Request(url, data=body, method=method, headers={"Authorization": "Bearer " + token,
        "Accept": "application/vnd.github+json", "User-Agent": "AccessibleFTPServer", "Content-Type": kind})
    try:
        with urllib.request.urlopen(q, timeout=secs) as a: d = a.read(); return json.loads(d) if d else None
    except urllib.error.HTTPError as e: sys.exit(f"GitHub error {e.code} for {method}: {e.read().decode(errors='replace')[:300]}")
api = f"https://api.github.com/repos/{REPO}"
who = call("GET", "https://api.github.com/user")["login"]
if who != USER: sys.exit("approved with a different account: " + who)
say("approved for", who)
found = [x for x in call("GET", api + "/releases") if x["tag_name"] == TAG]
if len(found) != 1: sys.exit(f"expected one {TAG} release, found {len(found)}")
rel = found[0]
if not rel["draft"]: sys.exit("the release is already published; nothing changed")
have = {a["name"]: a for a in rel["assets"]}
for n in NAMES:
    if n in have: say("already there:", n); continue
    say("uploading", n)
    with open(os.path.join(OUT, n), "rb") as f: data = f.read()
    call("POST", f"https://uploads.github.com/repos/{REPO}/releases/{rel['id']}/assets?name={urllib.parse.quote(n)}", data, "application/octet-stream", 1800)
rel = call("GET", f"{api}/releases/{rel['id']}"); have = {a["name"]: a for a in rel["assets"]}
if sorted(have) != sorted(NAMES): sys.exit("unexpected files, not published: " + str(sorted(have)))
for n in NAMES:
    with open(os.path.join(OUT, n), "rb") as f: data = f.read()
    a = have[n]; good = a["state"] == "uploaded" and a["size"] == len(data) and a.get("digest") in (None, "sha256:" + hashlib.sha256(data).hexdigest())
    say("same as on this computer:", n, good, "" if a.get("digest") else "(size only)")
    if not good: sys.exit("a file differs, not published")
done = call("PATCH", f"{api}/releases/{rel['id']}", json.dumps({"draft": False, "make_latest": "true"}).encode())
say("published:", done["html_url"], "| draft:", done["draft"])
