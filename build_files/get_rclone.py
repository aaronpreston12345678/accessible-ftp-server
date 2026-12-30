"""Puts the right rclone for this computer into src/rclone, and checks that it is genuine."""
import hashlib, io, os, platform, sys, urllib.request, zipfile
VERSION = "v1.76.1"
FILES = {  # from https://downloads.rclone.org/v1.76.1/SHA256SUMS
    ("linux", "x86_64"): ("linux-amd64", "76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31"),
    ("linux", "aarch64"): ("linux-arm64", "3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698"),
    ("darwin", "x86_64"): ("osx-amd64", "e87e6578a46f1f4fc6c47f06cc998b738c6ef4499ead8409f1a85fef63386213"),
    ("darwin", "arm64"): ("osx-arm64", "f8a11796fca19cf93e8f2ea9975c63ce976b48975af3f3ccf734441479eac292"),
}
kind, digest = FILES[sys.platform, platform.machine()]
url = f"https://downloads.rclone.org/{VERSION}/rclone-{VERSION}-{kind}.zip"
# The site refuses Python's standard name with error 403.
request = urllib.request.Request(url, headers={"User-Agent": "build-script"})
data = urllib.request.urlopen(request, timeout=120).read()
if hashlib.sha256(data).hexdigest() != digest:
    sys.exit("rclone is not the expected file")
target = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "rclone", "rclone")
with zipfile.ZipFile(io.BytesIO(data)) as z, open(target, "wb") as f:
    f.write(z.read(f"rclone-{VERSION}-{kind}/rclone"))
os.chmod(target, 0o755)
print("rclone", VERSION, kind)
