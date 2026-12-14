"""Package XML and a guarded TEST-only platform validation script; no credentials."""
import argparse
import base64
import hashlib
import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def build(source: Path, target: Path):
    ElementTree.parse(source / "Configuration.xml")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                if path.suffix not in {".xml", ".bsl"}:
                    raise ValueError("Unexpected file in extension XML tree")
                if path.suffix == ".xml":
                    ElementTree.parse(path)
                archive.write(path, path.relative_to(source).as_posix())
    payload = buffer.getvalue()
    encoded = base64.b64encode(payload).decode()
    digest = hashlib.sha256(payload).hexdigest()
    installer = Path(__file__).with_name("check-test-reference-extension.ps1").read_text(
        encoding="utf-8-sig",
    )
    bootstrap = r"""$ErrorActionPreference = 'Stop'
$work = 'C:\Rarus\onec-reference-update-20261127'
$source = Join-Path $work 'source'
New-Item -ItemType Directory -Path $work -Force | Out-Null
$zipPath = Join-Path $work 'source.zip'
$payload = [Convert]::FromBase64String('__PAYLOAD__')
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $hex = [BitConverter]::ToString($sha.ComputeHash($payload))
    $hash = $hex.Replace('-', '').ToLowerInvariant()
}
finally { $sha.Dispose() }
if ($hash -cne '__SHA256__') { throw 'Source bundle checksum mismatch.' }
[IO.File]::WriteAllBytes($zipPath, $payload)
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [IO.Compression.ZipFile]::OpenRead($zipPath)
try {
    $prefix = [IO.Path]::GetFullPath($source).TrimEnd('\') + '\'
    foreach ($entry in $zip.Entries) {
        $resolved = [IO.Path]::GetFullPath((Join-Path $source $entry.FullName))
        if (-not $resolved.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Unexpected path in source archive.'
        }
    }
} finally { $zip.Dispose() }
Expand-Archive -LiteralPath $zipPath -DestinationPath $source -Force
& {
"""
    bootstrap = bootstrap.replace("__PAYLOAD__", encoded).replace("__SHA256__", digest)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        bootstrap + installer + "\n} -SourceDirectory $source\n",
        encoding="utf-8-sig", newline="\r\n",
    )
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    print(build(args.source, args.out))
