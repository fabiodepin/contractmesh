"""Check public release inputs without copying private project labels into CI."""

import hashlib
import re
import tarfile
import zipfile
from pathlib import Path
from urllib.parse import unquote_to_bytes

# Length and SHA-256 of each lowercase ASCII label without separators.
# These are regression checks, not a way of keeping a guessable label secret.
PRIVATE_LABELS = (
    (12, bytes.fromhex("8c3850e8e1ea73393a75114e054a5f952578c12df2eb23968dae86e1008e0dc5")),
    (8, bytes.fromhex("732f8cce3f771a7e1f6a22568d6ce210d855e806fbbe01d4f366bfcf283b98f8")),
    (18, bytes.fromhex("2bc80ba04e403ed1c360fb668c7076f2f8b556ace1ae74152686c0735ae2e4af")),
    # Source symbols used in the original private case studies.
    (23, bytes.fromhex("9dc1f85724103bfddf59cea893cccbbebf30367f776659f00a5ef205b0bca317")),
    (29, bytes.fromhex("18062c7dc7cb88989e499a6dca39f04479f3f08d4296eef6f787c31681478cac")),
    (21, bytes.fromhex("adf5e7aa1e202fc56a17c8f8995a18e77806d8da5e692a447b883eee2dfecd6f")),
    (19, bytes.fromhex("033467fbd993fb6dcc8b914e46f0a41ea0c48575afef336f729384746cfe64d4")),
    (41, bytes.fromhex("f7b54a13784b66719eb3b2a72d7ee3969d39532c1bf302b061faf22d27c3cd45")),
    (37, bytes.fromhex("bcdc87984c152f85892f826a2d2f1f8f51832d860ff3a267e3ee6ec2f44ddd81")),
    (13, bytes.fromhex("26eaadccfcd2e5b92a20d2fd62aa064098bca7e001f778cb8d429f84281b2905")),
)

# Changes require a visual review. A text scan cannot inspect rendered frames.
REVIEWED_GIFS = {
    "bootstrap.gif": "7c120e4cbb827754fab65fe99fc75cdc5c8aa48c2060f2ecbf3c8c42ed9d4254",
    "contractmesh-demo.gif": "85cf863be25f23a1537664e1fa5e64fdc4fb8c680b019da12efafb9ed2fcec47",
    "preflight.gif": "b078061d99ca87ec29b96d32f30d72ef741b114c565bfe30cd150fcdd59a539f",
    "spec-to-pr.gif": "1cb513d6bc8b7850b426d4f398db0700aa5a5a3415c90edaf2c75da2276cae9b",
    "symbol-review.gif": "27ae183a163f0bba4a99e501256ef25de40a708a274c5d90451d763d41dc2bd4",
}

HOME = re.compile(rb"(?:/Users/|/home/|[a-zA-Z]:/Users/)[\w.-]+/")
CREDENTIAL = re.compile(
    rb"-----BEGIN (?:OPENSSH |RSA |EC |DSA |ENCRYPTED )?PRIVATE KEY-----"
    rb"|(?:pypi-|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{32,}"
)


def check_text(data: bytes, location: str) -> None:
    decoded = unquote_to_bytes(data).replace(b"\\\\", b"/").replace(b"\\", b"/")
    if HOME.search(decoded):
        raise ValueError(f"{location}: local home path")
    if CREDENTIAL.search(decoded):
        raise ValueError(f"{location}: possible credential")
    compact = re.sub(rb"[^a-z0-9]", b"", decoded.lower())
    for length, digest in PRIVATE_LABELS:
        if any(hashlib.sha256(compact[i:i + length]).digest() == digest
               for i in range(len(compact) - length + 1)):
            raise ValueError(f"{location}: private project label")


def check_name(name: str, location: str) -> None:
    check_text(name.encode(), location)
    parts = name.lower().replace("\\", "/").split("/")
    local = {".git", ".env", ".contractmesh", ".ssh", ".pypirc", ".netrc"}
    for part in parts:
        if part in local or part.startswith(".env."):
            raise ValueError(f"{location}: unexpected local file")


def check_archives(wheel: Path, sdist: Path) -> None:
    # Check each entry separately, including filenames and package metadata.
    # Use positions in diagnostics so a rejected name never reaches the log.
    with zipfile.ZipFile(wheel) as archive:
        for i, item in enumerate(archive.infolist(), 1):
            location = f"wheel entry {i}"
            check_name(item.filename, location)
            check_text(archive.read(item), location)

    with tarfile.open(sdist, "r:gz") as archive:
        for i, member in enumerate(archive, 1):
            location = f"sdist entry {i}"
            check_name(member.name, location)
            if member.isfile():
                with archive.extractfile(member) as stream:
                    check_text(stream.read(), location)
            elif not member.isdir():
                raise ValueError(f"{location}: unexpected archive link or special file")


def check_documents(root: Path) -> None:
    paths = list(root.glob("*.md"))
    for folder in ("docs", "prompts", ".github"):
        paths.extend((root / folder).rglob("*"))
    for i, path in enumerate(sorted(paths), 1):
        if not path.is_file():
            continue
        location = f"public document {i}"
        check_name(path.relative_to(root).as_posix(), location)
        data = path.read_bytes()
        if path.suffix.lower() == ".gif":
            if REVIEWED_GIFS.get(path.name) != hashlib.sha256(data).hexdigest():
                raise ValueError(f"{location}: GIF needs visual review")
        else:
            check_text(data, location)
