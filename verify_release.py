"""Check a packaged SIGEH release before and after it is published.

Usage (from the repository root, after signing):

    python verify_release.py --dir <release folder> --version 1.3.25
    python verify_release.py --dir <folder> --version 1.3.25 \
        --built-commit <commit the build came from> --tag v1.3.25 \
        --remote jhoelproo/SIGEH

Each check prints PASS or FAIL; the exit code is 1 when any check fails.
It only reads: the local files, git objects and, with --remote, the
published release through the gh CLI. It never needs the private key.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str = ""

    def line(self) -> str:
        status = "PASS" if self.ok else "FAIL"
        return f"{status}  {self.name}" + (f": {self.detail}" if self.detail else "")


def _sha256_stream(stream) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
        size += len(chunk)
    return digest.hexdigest(), size


def sha256_file(path: Path) -> str:
    with open(path, "rb") as stream:
        return _sha256_stream(stream)[0]


def release_names(version: str) -> dict[str, str]:
    prefix = f"SIGEH-{version}"
    return {
        "manifest": f"{prefix}-manifest.json",
        "signature": f"{prefix}-manifest.json.sig",
        "files_manifest": f"{prefix}-files-manifest.json",
        "archive": f"{prefix}-windows-x64.zip",
        "archive_sha256": f"{prefix}-windows-x64.zip.sha256",
    }


def check_local(folder: Path, version: str, public_keys=None) -> list[Check]:
    """Signature, manifest fields, archive and delta hashes, zip contents."""
    from release_signing import SignatureError, verify_manifest_signature

    names = release_names(version)
    checks: list[Check] = []
    missing = [name for name in names.values() if not (folder / name).is_file()]
    if missing:
        return [Check("archivos del release", False, "faltan " + ", ".join(missing))]

    manifest_bytes = (folder / names["manifest"]).read_bytes()
    try:
        verify_manifest_signature(
            manifest_bytes,
            (folder / names["signature"]).read_bytes(),
            public_keys,
        )
        checks.append(Check("firma del manifest", True))
    except SignatureError as exc:
        checks.append(Check("firma del manifest", False, str(exc)))

    manifest = json.loads(manifest_bytes)
    checks.append(
        Check(
            "versión y archivo en el manifest",
            manifest.get("version") == version
            and manifest.get("asset") == names["archive"],
            f"version={manifest.get('version')} asset={manifest.get('asset')}",
        )
    )

    archive = folder / names["archive"]
    archive_hash = sha256_file(archive)
    sidecar = (folder / names["archive_sha256"]).read_text(encoding="ascii").split()
    checks.append(
        Check(
            "sha256 del zip completo",
            manifest.get("sha256") == archive_hash
            and sidecar[:1] == [archive_hash],
            archive_hash,
        )
    )

    for delta in manifest.get("deltas") or []:
        path = folder / str(delta.get("asset"))
        name = f"delta desde {delta.get('from_version')}"
        if not path.is_file():
            checks.append(Check(name, False, f"no está {path.name}"))
            continue
        checks.append(
            Check(
                name,
                sha256_file(path) == delta.get("sha256")
                and path.stat().st_size == delta.get("size"),
                path.name,
            )
        )

    files_manifest = json.loads((folder / names["files_manifest"]).read_bytes())
    expected = {entry["relative_path"]: entry for entry in files_manifest.get("files", [])}
    mismatched = []
    with zipfile.ZipFile(archive) as bundle:
        members = {info.filename: info for info in bundle.infolist() if not info.is_dir()}
        for relative, entry in expected.items():
            info = members.get(relative)
            if info is None:
                mismatched.append(f"{relative} (no está en el zip)")
                continue
            with bundle.open(info) as stream:
                digest, size = _sha256_stream(stream)
            if digest != entry["sha256"] or size != entry["size"]:
                mismatched.append(relative)
        for component, digest in (manifest.get("components") or {}).items():
            matches = [name for name in members if name.split("/")[-1] == component]
            if len(matches) != 1:
                mismatched.append(f"{component} (aparece {len(matches)} veces)")
                continue
            with bundle.open(matches[0]) as stream:
                if _sha256_stream(stream)[0] != digest:
                    mismatched.append(component)
    checks.append(
        Check(
            "contenido del zip contra los manifests",
            files_manifest.get("archive_sha256") == archive_hash and not mismatched,
            f"{len(expected)} archivos"
            + (": " + ", ".join(mismatched[:8]) if mismatched else ""),
        )
    )
    return checks


def _git(*args: str, runner=subprocess.run) -> str:
    result = runner(["git", *args], capture_output=True, text=True, check=True)
    return result.stdout.strip()


def check_tree(built_commit: str, tag: str, runner=subprocess.run) -> list[Check]:
    """The tagged commit must hold exactly the tree that was built."""
    try:
        built = _git("rev-parse", f"{built_commit}^{{tree}}", runner=runner)
        tagged = _git("rev-parse", f"{tag}^{{tree}}", runner=runner)
    except subprocess.CalledProcessError as exc:
        return [Check("árbol del tag igual al compilado", False, (exc.stderr or "").strip())]
    return [
        Check(
            "árbol del tag igual al compilado",
            built == tagged,
            f"{built[:12]} vs {tagged[:12]}",
        )
    ]


def check_remote(folder: Path, version: str, repo: str, runner=subprocess.run) -> list[Check]:
    """Published assets must be byte-identical to the verified local files."""
    tag = f"v{version}"
    try:
        result = runner(
            [
                "gh", "release", "view", tag, "--repo", repo,
                "--json", "assets,isDraft,isPrerelease,tagName",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        return [Check("release publicado", False, (exc.stderr or "").strip())]
    release = json.loads(result.stdout)
    checks = [
        Check(
            "release publicado",
            release.get("tagName") == tag and not release.get("isDraft"),
            f"tag={release.get('tagName')} draft={release.get('isDraft')}",
        )
    ]
    local = {path.name: path for path in folder.iterdir() if path.is_file()}
    remote = {asset["name"]: asset for asset in release.get("assets", [])}
    checks.append(
        Check(
            "mismos archivos publicados",
            set(local) == set(remote),
            "solo local: " + ", ".join(sorted(set(local) - set(remote)) or ["-"])
            + "; solo remoto: " + ", ".join(sorted(set(remote) - set(local)) or ["-"]),
        )
    )
    differing = [
        name
        for name in sorted(set(local) & set(remote))
        if str(remote[name].get("digest") or "") != f"sha256:{sha256_file(local[name])}"
    ]
    checks.append(
        Check(
            "digest de cada archivo publicado",
            not differing,
            ", ".join(differing) if differing else f"{len(set(local) & set(remote))} iguales",
        )
    )
    return checks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", required=True, type=Path, help="carpeta del release")
    parser.add_argument("--version", required=True)
    parser.add_argument("--built-commit", help="commit desde el que se compiló")
    parser.add_argument("--tag", help="tag a comparar con --built-commit")
    parser.add_argument("--remote", help="owner/repo para comparar el release publicado")
    args = parser.parse_args(argv)
    if bool(args.built_commit) != bool(args.tag):
        parser.error("--built-commit y --tag van juntos")

    checks = check_local(args.dir, args.version)
    if args.built_commit:
        checks += check_tree(args.built_commit, args.tag)
    if args.remote:
        checks += check_remote(args.dir, args.version, args.remote)
    for check in checks:
        print(check.line())
    failed = sum(not check.ok for check in checks)
    print(f"\n{len(checks) - failed} PASS, {failed} FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
