#!/usr/bin/env python3
"""Check and publish App Store submissions for Cinder OS.

    review.py check     validate the submission in the current issue event
    review.py publish   validate again, then add the app to apps/ and the catalogs
    review.py catalog   rebuild catalog.json and catalog.txt from apps/

The issue event is read from $GITHUB_EVENT_PATH. Nothing from the issue is
ever passed to a shell, and the submitted package is only read, never run.
Results are written to review-comment.md for the workflow to post.
"""

import hashlib
import io
import json
import os
import re
import struct
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APPS = ROOT / "apps"
OWNER_REPO = os.environ.get("GITHUB_REPOSITORY", "Sirmrcow/cinder-apps")
RAW_BASE = f"https://raw.githubusercontent.com/{OWNER_REPO}/main"

# Package layout, from the Cinder SDK (sdk/bip_limits.h and tools/bip_pack.py).
HEADER = struct.Struct("<8sHHIIIII")
HEADER_SIZE = 32
IMAGE_MAX = 64 * 1024 * 1024
META_OFFSET = 512
META = struct.Struct("<8sHHI32s192s")
META_INFO = struct.Struct("<8s32s64s")
MACHINE = 0x8664

ZIP_MAX = 32 * 1024 * 1024
PACKAGE_MAX = 48 * 1024 * 1024
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,8}$")
ATTACHMENT_RE = re.compile(
    r"https://github\.com/(?:user-attachments/files/\d+/[^\s)\]]+?\.zip"
    r"|[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/files/\d+/[^\s)\]]+?\.zip"
    # A zip published on a GitHub release, so a package can be sent without the web form.
    r"|[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/releases/download/[^\s/)\]]+/[^\s/)\]]+?\.zip)"
)
URL_RE = re.compile(r"^https?://[^\s<>\"]+$")


class Rejected(Exception):
    """A problem the submitter has to fix."""


# ---------- Reading the issue ----------

def issue_event():
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        raise SystemExit("GITHUB_EVENT_PATH is not set")
    return json.loads(Path(path).read_text(encoding="utf-8"))


def form_fields(body):
    """Splits an issue form body into {heading: answer}."""
    fields, current, lines = {}, None, []
    for line in (body or "").replace("\r\n", "\n").split("\n"):
        heading = re.match(r"^### (.+)$", line)
        if heading:
            if current:
                fields[current] = "\n".join(lines).strip()
            current, lines = heading.group(1).strip(), []
        else:
            lines.append(line)
    if current:
        fields[current] = "\n".join(lines).strip()
    return {k: ("" if v == "_No response_" else v) for k, v in fields.items()}


def ascii_text(value, field, limit, required=True):
    value = (value or "").strip()
    if not value:
        if required:
            raise Rejected(f"The package has no {field}. Set it in bip.xml and build again.")
        return ""
    if len(value) > limit or any(not (32 <= ord(c) < 127) for c in value):
        raise Rejected(f"The {field} must be up to {limit} printable ASCII characters.")
    return value


# ---------- Reading the package ----------

def cstring(raw):
    return raw.split(b"\0", 1)[0].decode("ascii", "replace").strip()


def read_package(data):
    """Validates a .bip the same way Cinder's loader does and returns its metadata."""
    if len(data) < HEADER_SIZE:
        raise Rejected("The file is too small to be a .bip package.")
    magic, version, machine, header_size, image_size, entry, relocations, reserved = HEADER.unpack_from(data)
    if magic != b"CINDERBP" or version != 1 or machine != MACHINE or header_size != HEADER_SIZE or reserved:
        raise Rejected("This isn't a Cinder .bip package: the header is wrong. Build it with BIP Maker or bip_pack.py.")
    if (image_size < 4096 or image_size > IMAGE_MAX or entry >= image_size or relocations > image_size // 8
            or HEADER_SIZE + image_size + relocations * 4 != len(data)):
        raise Rejected("The package's sizes don't add up, so Cinder would refuse to load it. Build it again.")
    fixups = HEADER_SIZE + image_size
    next_offset = 0
    for index in range(relocations):
        (offset,) = struct.unpack_from("<I", data, fixups + index * 4)
        if offset < next_offset or offset > image_size - 8:
            raise Rejected("The package's relocation table is damaged. Build it again.")
        (target,) = struct.unpack_from("<Q", data, HEADER_SIZE + offset)
        if target > image_size:
            raise Rejected("The package's relocation table is damaged. Build it again.")
        next_offset = offset + 8

    meta = {"width": 0, "height": 0, "name": "", "description": "", "version": "", "developer": ""}
    base = HEADER_SIZE + META_OFFSET
    if image_size >= META_OFFSET + META.size and data[base:base + 8] == b"BIPMETA1":
        tag, width, height, flags, name, description = META.unpack_from(data, base)
        meta.update(width=width, height=height, name=cstring(name), description=cstring(description))
        info = base + META.size
        if data[info:info + 8] == b"BIPINFO1":
            _, version_raw, developer = META_INFO.unpack_from(data, info)
            meta.update(version=cstring(version_raw), developer=cstring(developer))
    return image_size, relocations, meta


def download_zip(url):
    request = urllib.request.Request(url, headers={"User-Agent": "cinder-apps-review"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(ZIP_MAX + 1)
    if len(data) > ZIP_MAX:
        raise Rejected("The zip is larger than 32 MB.")
    return data


def package_from_zip(data, app_id):
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Rejected("The attachment isn't a valid zip file.")
    entries = [i for i in archive.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
    bips = [i for i in entries if i.filename.lower().endswith(".bip")]
    if len(bips) != 1:
        raise Rejected("The zip must hold exactly one .bip file.")
    entry = bips[0]
    if entry.file_size > PACKAGE_MAX:
        raise Rejected("The .bip is larger than 48 MB.")
    expected = f"{app_id}.BIP".upper()
    if Path(entry.filename).name.upper() != expected:
        raise Rejected(f"The file in the zip must be named {expected}, to match the App ID.")
    with archive.open(entry) as handle:
        package = handle.read(PACKAGE_MAX + 1)
    if len(package) > PACKAGE_MAX:
        raise Rejected("The .bip is larger than 48 MB.")
    return package


def version_key(text):
    return [int(part) if part.isdigit() else part for part in re.split(r"[.\-+]", text)]


def newer(a, b):
    try:
        return version_key(a) > version_key(b)
    except TypeError:
        return a != b


# ---------- The checks ----------

def evaluate(event):
    issue = event["issue"]
    author = issue["user"]["login"]
    fields = form_fields(issue.get("body"))

    app_id = fields.get("App ID", "").strip().upper()
    if not ID_RE.match(app_id):
        raise Rejected("The App ID must be 1 to 8 letters, digits, _ or -, the same as the id in bip.xml.")
    source = fields.get("Source code", "").strip()
    if not URL_RE.match(source):
        raise Rejected("Add a link to the app's source code, starting with https://.")
    attachments = ATTACHMENT_RE.findall(fields.get("Package", "") or issue.get("body", ""))
    if not attachments:
        raise Rejected("Attach a zip file holding your .bip in the Package field. Drag it into the box on the form, "
                       "or paste the link to a zip on one of your GitHub releases.")

    package = package_from_zip(download_zip(attachments[0]), app_id)
    image_size, relocations, meta = read_package(package)
    name = ascii_text(meta["name"], "name", 31)
    description = ascii_text(meta["description"], "description", 191)
    version = ascii_text(meta["version"], "version", 31)
    developer = ascii_text(meta["developer"], "developer", 63, required=False) or author

    existing = APPS / app_id / "app.json"
    update_of = None
    if existing.exists():
        current = json.loads(existing.read_text(encoding="utf-8"))
        if current.get("submitter", "").lower() != author.lower():
            raise Rejected(f"The App ID {app_id} already belongs to another developer. Choose a different id.")
        if not newer(version, current.get("version", "")):
            raise Rejected(f"{app_id} {current.get('version')} is already published. Raise the version for an update.")
        update_of = current.get("version")

    return {
        "id": app_id,
        "name": name,
        "description": description,
        "version": version,
        "developer": developer,
        "submitter": author,
        "source": source,
        "size": len(package),
        "sha256": hashlib.sha256(package).hexdigest(),
        "window": [meta["width"], meta["height"]],
        "issue": issue["number"],
        "update_of": update_of,
        "_package": package,
        "_image": image_size,
        "_relocations": relocations,
    }


def summary(app):
    lines = [
        "| | |",
        "| --- | --- |",
        f"| App ID | `{app['id']}` |",
        f"| Name | {app['name']} |",
        f"| Version | {app['version']}" + (f" (update from {app['update_of']})" if app["update_of"] else "") + " |",
        f"| Developer | {app['developer']} |",
        f"| Description | {app['description']} |",
        f"| Size | {app['size']:,} bytes |",
        f"| SHA-256 | `{app['sha256']}` |",
        f"| Source | {app['source']} |",
    ]
    return "\n".join(lines)


def write_comment(text):
    (ROOT / "review-comment.md").write_text(text + "\n", encoding="utf-8")


def set_output(name, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


# ---------- Catalog ----------

def build_catalog():
    apps = []
    for meta_file in sorted(APPS.glob("*/app.json")):
        app = json.loads(meta_file.read_text(encoding="utf-8"))
        app["url"] = f"{RAW_BASE}/apps/{app['id']}/{app['id']}.BIP"
        apps.append(app)
    apps.sort(key=lambda a: a["name"].lower())
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    public = [{k: a[k] for k in ("id", "name", "description", "version", "developer", "size", "sha256", "url", "source", "published")} for a in apps]
    (ROOT / "catalog.json").write_text(json.dumps({"version": 1, "updated": now, "apps": public}, indent=2) + "\n", encoding="utf-8")

    # catalog.txt is what Cinder's App Store reads: one app per line, fields separated by |.
    # ID|Name|Version|Developer|Size|SHA-256|Path|Description   (no field may contain | or a newline)
    rows = ["CINDER-CATALOG 1"]
    for a in apps:
        fields = [a["id"], a["name"], a["version"], a["developer"], str(a["size"]), a["sha256"],
                  f"/apps/{a['id']}/{a['id']}.BIP", a["description"]]
        rows.append("|".join(f.replace("|", "/").replace("\n", " ") for f in fields))
    (ROOT / "catalog.txt").write_text("\n".join(rows) + "\n", encoding="ascii", errors="replace", newline="\n")


def publish(app):
    folder = APPS / app["id"]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{app['id']}.BIP").write_bytes(app["_package"])
    record = {k: v for k, v in app.items() if not k.startswith("_") and k != "update_of"}
    record["published"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    (folder / "app.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    build_catalog()


# ---------- Commands ----------

def main():
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "catalog":
        build_catalog()
        return 0
    if command == "add":
        # Maintainer shortcut: review.py add PATH/ID.BIP SOURCE-URL [SUBMITTER]
        if len(sys.argv) < 4:
            print("Usage: review.py add PATH/ID.BIP SOURCE-URL [GITHUB-USER]")
            return 2
        path, source = Path(sys.argv[2]), sys.argv[3]
        submitter = sys.argv[4] if len(sys.argv) > 4 else OWNER_REPO.split("/")[0]
        app_id = path.stem.upper()
        body = (f"### App ID\n\n{app_id}\n\n### Source code\n\n{source}\n\n"
                f"### Package\n\nhttps://github.com/user-attachments/files/0/{app_id}.zip\n")
        global download_zip
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(f"{app_id}.BIP", path.read_bytes())
        download_zip = lambda url: buffer.getvalue()
        try:
            app = evaluate({"issue": {"number": 0, "user": {"login": submitter}, "body": body}})
        except Rejected as problem:
            print(f"Not published: {problem}")
            return 1
        publish(app)
        print(summary(app))
        return 0
    if command not in ("check", "publish"):
        print(__doc__)
        return 2

    event = issue_event()
    try:
        app = evaluate(event)
    except Rejected as problem:
        write_comment(
            "### The automatic check found a problem\n\n"
            f"{problem}\n\n"
            "Edit this issue to fix it (replace the attachment if needed) and the check runs again."
        )
        set_output("ok", "false")
        return 0
    except Exception as error:  # network failures and the like: say so, don't blame the package
        write_comment(f"### The automatic check couldn't finish\n\n{type(error).__name__}: {error}\n\nIt runs again when the issue is edited.")
        set_output("ok", "false")
        return 0

    if command == "check":
        write_comment(
            "### The package passed the automatic check\n\n" + summary(app) +
            "\n\nIt's now waiting for a person to review it. You'll get a comment here when that's done."
        )
        set_output("ok", "true")
    else:
        publish(app)
        write_comment(
            f"### Published\n\n**{app['name']} {app['version']}** is in the App Store now. "
            "Cinder shows it the next time someone opens the App Store.\n\n" + summary(app)
        )
        set_output("ok", "true")
        set_output("app", f"{app['id']} {app['version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
