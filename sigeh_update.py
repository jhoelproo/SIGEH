"""Descubrimiento y validación de releases exclusivos de SIGEH."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from sigeh_product import APP_VERSION, GITHUB_REPOSITORY, PRODUCT_ID

LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
# The public release page redirects to the latest tag. It is the fallback when
# the API fails: every station behind the hospital's single public IP shares
# GitHub's limit of 60 anonymous API calls per hour, and some filters block
# api.github.com while allowing github.com.
LATEST_RELEASE_PAGE = f"https://github.com/{GITHUB_REPOSITORY}/releases/latest"
_RELEASE_TAG_URL = re.compile(
    rf"https://github\.com/{re.escape(GITHUB_REPOSITORY)}/releases/tag/(v?\d+\.\d+\.\d+)"
)


class UpdateError(RuntimeError):
    """El canal remoto no pudo validarse de forma segura.

    ``code`` classifies network failures (see ``network_trust``) so logs and
    messages can say why a station could not reach the channel.
    """

    def __init__(self, message: str = "", *, code: str = ""):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    name: str
    notes: str
    archive_url: str
    archive_name: str
    checksum_url: str
    manifest_url: str
    html_url: str
    optional_assets: tuple[tuple[str, str], ...] = ()
    signature_url: str = ""


@dataclass(frozen=True)
class DeltaInfo:
    from_version: str
    url: str
    sha256: str
    size: int


@dataclass(frozen=True)
class VerifiedReleasePayload:
    release: ReleaseInfo
    sha256: str
    delta: DeltaInfo | None = None


def version_tuple(value: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(value or "").strip().lstrip("vV"))
    if not match:
        raise UpdateError(f"Versión no válida: {value!r}")
    return tuple(int(part) for part in match.groups())


def is_newer(candidate: str, current: str = APP_VERSION) -> bool:
    return version_tuple(candidate) > version_tuple(current)


def release_asset_names(version: str) -> tuple[str, str, str]:
    normalized = ".".join(str(part) for part in version_tuple(version))
    archive = f"SIGEH-{normalized}-windows-x64.zip"
    return archive, archive + ".sha256", f"SIGEH-{normalized}-manifest.json"


def manifest_signature_name(version: str) -> str:
    return release_asset_names(version)[2] + ".sig"


def _network_failure(exc: BaseException) -> UpdateError:
    from network_trust import classify_network_error

    code = classify_network_error(exc)
    return UpdateError(f"No se pudo consultar el canal SIGEH [{code}]: {exc}", code=code)


def _open(url: str, *, timeout: int, headers: dict[str, str]):
    from network_trust import ssl_context

    request = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(request, timeout=timeout, context=ssl_context())


def _request_bytes(url: str, *, timeout: int) -> bytes:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"SIGEH/{APP_VERSION}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    try:
        with _open(url, timeout=timeout, headers=headers) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise _network_failure(exc) from exc


def _request_json(url: str, *, timeout: int = 12) -> dict:
    try:
        value = json.loads(_request_bytes(url, timeout=timeout).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("El canal SIGEH devolvió información inválida.") from exc
    if not isinstance(value, dict):
        raise UpdateError("El canal SIGEH no devolvió un objeto válido.")
    return value


def _stable_release_version(data: dict) -> str:
    if data.get("draft") or data.get("prerelease"):
        raise UpdateError("La última publicación SIGEH no es estable.")
    version = str(data.get("tag_name") or "").strip().lstrip("vV")
    version_tuple(version)
    return version


def _validated_release_url(data: dict) -> str:
    html_url = str(data.get("html_url") or "")
    expected_prefix = f"https://github.com/{GITHUB_REPOSITORY}/releases/"
    if not html_url.startswith(expected_prefix):
        raise UpdateError(
            "La publicación no pertenece al repositorio SIGEH autorizado."
        )
    return html_url


def _release_assets(data: dict) -> dict[str, dict]:
    return {
        str(item.get("name") or ""): item
        for item in data.get("assets", ())
        if isinstance(item, dict)
    }


def _require_release_assets(assets: dict[str, dict], names: tuple[str, ...]) -> None:
    missing = [name for name in names if name not in assets]
    if missing:
        raise UpdateError("La publicación SIGEH está incompleta: " + ", ".join(missing))


def _asset_url(assets: dict, name: str, tag: str) -> str:
    expected = f"https://github.com/{GITHUB_REPOSITORY}/releases/download/{tag}/{name}"
    if assets[name].get("browser_download_url") != expected:
        raise UpdateError("La descarga no pertenece al canal SIGEH autorizado.")
    return expected


def parse_release(data: dict) -> ReleaseInfo:
    version = _stable_release_version(data)
    archive_name, checksum_name, manifest_name = release_asset_names(version)
    html_url = _validated_release_url(data)
    signature_name = manifest_signature_name(version)
    assets = _release_assets(data)
    _require_release_assets(
        assets, (archive_name, checksum_name, manifest_name, signature_name)
    )
    tag = str(data["tag_name"]).strip()
    return ReleaseInfo(
        version=version,
        name=str(data.get("name") or f"SIGEH {version}"),
        notes=str(data.get("body") or "").strip(),
        archive_url=_asset_url(assets, archive_name, tag),
        archive_name=archive_name,
        checksum_url=_asset_url(assets, checksum_name, tag),
        manifest_url=_asset_url(assets, manifest_name, tag),
        signature_url=_asset_url(assets, signature_name, tag),
        html_url=html_url,
        optional_assets=tuple(
            (name, str(item.get("browser_download_url", "")))
            for name, item in assets.items()
            if name.endswith("-delta.zip")
        ),
    )


def _latest_tag_from_page(timeout: int) -> str:
    headers = {"User-Agent": f"SIGEH/{APP_VERSION}"}
    try:
        with _open(LATEST_RELEASE_PAGE, timeout=timeout, headers=headers) as response:
            final_url = response.geturl()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise _network_failure(exc) from exc
    match = _RELEASE_TAG_URL.fullmatch(str(final_url or ""))
    if not match:
        raise UpdateError("La página de publicaciones SIGEH no indicó una versión válida.")
    return match.group(1)


def release_from_tag(tag: str) -> ReleaseInfo:
    """Release built from a tag and the fixed asset names.

    Trust still comes from the signed manifest, which is verified before any
    of these URLs is used to install anything.
    """
    version = ".".join(str(part) for part in version_tuple(tag))
    archive_name, checksum_name, manifest_name = release_asset_names(version)
    base = f"https://github.com/{GITHUB_REPOSITORY}/releases/download/{tag}/"
    delta_name = f"SIGEH-{version}-from-{APP_VERSION}-delta.zip"
    return ReleaseInfo(
        version=version,
        name=f"SIGEH {version}",
        notes="",
        archive_url=base + archive_name,
        archive_name=archive_name,
        checksum_url=base + checksum_name,
        manifest_url=base + manifest_name,
        signature_url=base + manifest_signature_name(version),
        html_url=f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/{tag}",
        # Used only if the signed manifest lists this delta for APP_VERSION.
        optional_assets=((delta_name, base + delta_name),),
    )


def _preview_release(stable: ReleaseInfo, channel: str, timeout: int) -> ReleaseInfo:
    # Withdrawn versions also appear as prereleases. Only opt-in labelled builds qualify.
    try:
        url = LATEST_RELEASE_API.removesuffix("/latest") + "?per_page=15"
        releases = json.loads(_request_bytes(url, timeout=timeout))
    except (UpdateError, ValueError):
        return stable
    best = stable
    for row in releases if isinstance(releases, list) else ():
        if not isinstance(row, dict) or row.get("prerelease") is not True:
            continue
        if not str(row.get("name")).startswith(f"[{channel.upper()}] "):
            continue
        try:
            candidate = parse_release({**row, "prerelease": False})
            if is_newer(candidate.version, best.version):
                best = candidate
        except (UpdateError, TypeError):
            continue
    return best


def get_latest_release(
    api_url: str = LATEST_RELEASE_API, timeout: int = 12
) -> ReleaseInfo:
    if api_url != LATEST_RELEASE_API:
        raise UpdateError("SIGEH rechazó un canal de actualización no autorizado.")
    from update_channel import channel

    stable = _stable_channel_release(api_url, timeout)
    selected = channel()
    if selected == "stable":
        return stable
    return _preview_release(stable, selected, timeout)


def _stable_channel_release(api_url: str, timeout: int) -> ReleaseInfo:
    try:
        return parse_release(_request_json(api_url, timeout=timeout))
    except UpdateError as api_error:
        if not api_error.code:
            raise  # the API answered with a release SIGEH must not trust
        try:
            return release_from_tag(_latest_tag_from_page(timeout))
        except UpdateError as page_error:
            raise UpdateError(
                f"{api_error} | Respaldo github.com: {page_error}",
                code=api_error.code,
            ) from page_error


def parse_checksum(text: str, expected_name: str) -> str:
    for raw_line in str(text or "").splitlines():
        match = re.fullmatch(r"([A-Fa-f0-9]{64})\s+\*?(.+)", raw_line.strip())
        if match and Path(match.group(2)).name == expected_name:
            return match.group(1).lower()
    raise UpdateError("El checksum SIGEH no contiene el paquete esperado.")


def _verified_manifest_bytes(release: ReleaseInfo, timeout: int) -> bytes:
    """Trust the manifest only if a pinned Ed25519 key signed these bytes."""
    if not release.signature_url:
        raise UpdateError("La publicación SIGEH no está firmada.")
    manifest = _request_bytes(release.manifest_url, timeout=timeout)
    signature = _request_bytes(release.signature_url, timeout=timeout)
    try:
        from release_signing import SignatureError, verify_manifest_signature
    except ImportError as exc:
        raise UpdateError("Falta el verificador de firmas SIGEH.") from exc
    try:
        verify_manifest_signature(manifest, signature)
    except SignatureError as exc:
        raise UpdateError(str(exc)) from exc
    return manifest


def _load_manifest(release: ReleaseInfo, timeout: int) -> dict:
    try:
        manifest = json.loads(
            _verified_manifest_bytes(release, timeout).decode("utf-8")
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("El manifest SIGEH no es válido.") from exc
    if not isinstance(manifest, dict):
        raise UpdateError("El manifest SIGEH no es un objeto.")
    return manifest


def _validate_manifest(manifest: dict, release: ReleaseInfo) -> str:
    if str(manifest.get("product") or "") != PRODUCT_ID:
        raise UpdateError("El paquete pertenece a otro producto.")
    if str(manifest.get("version") or "") != release.version:
        raise UpdateError("La versión del manifest no coincide con el release.")
    if str(manifest.get("asset") or "") != release.archive_name:
        raise UpdateError("El asset del manifest no coincide con el release.")
    if str(manifest.get("entrypoint") or "") != "SIGEH.exe":
        raise UpdateError("El manifest no declara el entrypoint SIGEH.exe.")
    if str(manifest.get("updater") or "") != "SIGEH_Updater.exe":
        raise UpdateError("El manifest no declara SIGEH_Updater.exe.")
    if not str(manifest.get("published_at") or "").strip():
        raise UpdateError("El manifest no declara la fecha de publicación.")
    minimum_version = str(manifest.get("minimum_supported_version") or "")
    if version_tuple(APP_VERSION) < version_tuple(minimum_version):
        # Audit M1: this release cannot be applied over an installation this old.
        raise UpdateError(
            f"La versión {release.version} requiere tener instalada al menos la "
            f"{minimum_version}; instálela manualmente."
        )
    manifest_checksum = str(manifest.get("sha256") or "").strip().lower()
    if not re.fullmatch(r"[a-f0-9]{64}", manifest_checksum):
        raise UpdateError("El manifest no contiene un SHA-256 válido.")
    return manifest_checksum


def resolve_release_payload(
    release: ReleaseInfo, *, timeout: int = 20
) -> VerifiedReleasePayload:
    manifest = _load_manifest(release, timeout)
    manifest_checksum = _validate_manifest(manifest, release)
    checksum_text = _request_bytes(release.checksum_url, timeout=timeout).decode(
        "ascii"
    )
    checksum = parse_checksum(checksum_text, release.archive_name)
    if checksum != manifest_checksum:
        raise UpdateError("Manifest y checksum SIGEH no coinciden.")
    return VerifiedReleasePayload(
        release=release, sha256=checksum, delta=_select_delta(manifest, release)
    )


def _select_delta(manifest: dict, release: ReleaseInfo) -> DeltaInfo | None:
    deltas = manifest.get("deltas", [])
    if not isinstance(deltas, list):
        return None
    name = f"SIGEH-{release.version}-from-{APP_VERSION}-delta.zip"
    expected_url = release.archive_url.rsplit("/", 1)[0] + "/" + name
    if dict(release.optional_assets).get(name) != expected_url:
        return None
    for row in deltas:
        if not isinstance(row, dict) or row.get("from_version") != APP_VERSION:
            continue
        checksum = str(row.get("sha256", ""))
        if row.get("asset") == name and _valid_delta_metadata(row, checksum):
            return DeltaInfo(APP_VERSION, expected_url, checksum, row["size"])
    return None


def _valid_delta_metadata(row: dict, checksum: str) -> bool:
    return (
        re.fullmatch(r"[a-f0-9]{64}", checksum) is not None
        and type(row.get("size")) is int
        and row["size"] > 0
    )


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def verify_archive(path: str | Path, expected_sha256: str) -> None:
    expected = str(expected_sha256 or "").strip().lower()
    if not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise UpdateError("No existe un SHA-256 SIGEH válido para el paquete.")
    if sha256_file(path) != expected:
        raise UpdateError("El paquete SIGEH no supera la validación SHA-256.")
