"""Rebuild installer UI only, preserving every verified published application byte.

Use an explicitly hash-pinned, previously verified baseline MSI. This is not a
substitute for the full application gate when any application source changes.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

from build_msi import author_files, digest, no_links, NAMESPACE
from inspect_msi import Msi


def verify_payload(payload):
    manifest = json.loads((payload / "installation-manifest.json").read_text(encoding="utf-8-sig"))
    if not re.fullmatch(r"[0-9a-f]{40}", manifest["SourceRevision"]):
        raise ValueError("Invalid baseline application revision")
    expected = {}
    for row in manifest["Files"]:
        relative = Path(row["path"])
        key = relative.as_posix().lower()
        if relative.is_absolute() or relative.drive or ".." in relative.parts or key in expected or relative.name.lower() == "appsettings.json":
            raise ValueError("Unsafe or duplicate baseline manifest entry")
        no_links(payload / relative)
        if digest(payload / relative) != row["sha256"]:
            raise ValueError("Baseline payload hash mismatch: " + key)
        expected[key] = row["sha256"]
    actual = {p.relative_to(payload).as_posix().lower() for p in payload.rglob("*") if p.is_file()}
    if actual != set(expected) | {"appsettings.json", "installation-manifest.json"}:
        raise ValueError("Baseline payload inventory differs")
    if not {"localai.desktop.exe", "localai.core.dll", "infinity.verify.exe"} <= set(expected):
        raise ValueError("Incomplete baseline application")
    return manifest


def extract_baseline(msi, output):
    database = Msi(msi)
    try:
        components = dict(database.rows("SELECT `Component`,`Directory_` FROM `Component`", 2))
        directories = {r[0]: (r[1], r[2].split(":")[0].split("|")[-1]) for r in database.rows("SELECT `Directory`,`Directory_Parent`,`DefaultDir` FROM `Directory`", 3)}

        def folder(key, visited=()):
            if key == "INSTALLFOLDER":
                return Path()
            if key in visited:
                raise ValueError("Cyclic MSI directory")
            parent, name = directories[key]
            return folder(parent, (*visited, key)) / name

        payload = output / "payload"
        payload.mkdir()
        members = output / "cabinet-files"
        members.mkdir()
        for cabinet, in database.rows("SELECT `Cabinet` FROM `Media`", 1):
            if not re.fullmatch(r"#[A-Za-z0-9_.-]+", cabinet):
                raise ValueError("Expected an embedded cabinet")
            cab = output / cabinet[1:]
            database.stream(cabinet[1:], cab)
            subprocess.run(["expand.exe", "-F:*", str(cab), str(members)], check=True, stdout=subprocess.DEVNULL)
        seen = set()
        for identifier, component, name in database.rows("SELECT `File`,`Component_`,`FileName` FROM `File`", 3):
            relative = folder(components[component]) / name.split("|")[-1]
            key = relative.as_posix().lower()
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", identifier) or relative.is_absolute() or relative.drive or ".." in relative.parts or key in seen:
                raise ValueError("Unsafe or duplicate MSI member")
            seen.add(key)
            destination = payload / relative
            no_links(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(members / identifier), destination)
        if list(members.iterdir()):
            raise ValueError("Unexpected cabinet members")
        return payload, dict(database.rows("SELECT `Property`,`Value` FROM `Property`", 2))
    finally:
        database.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--work", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--ui-extension", required=True, type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256) or digest(args.baseline) != args.sha256:
        raise ValueError("Baseline differs from the explicitly reviewed MSI hash")
    version = args.version.split(".")
    if len(version) != 3 or not all(v.isdigit() for v in version) or any(int(v) > limit for v, limit in zip(version, (255, 255, 65535))):
        raise ValueError("Invalid MSI version")
    root = args.work.resolve()
    root.relative_to(Path(tempfile.gettempdir()).resolve())
    no_links(root)
    if root.exists():
        raise ValueError("Owned build directory must be empty")
    root.mkdir(parents=True)
    payload, properties = extract_baseline(args.baseline.resolve(), root)
    manifest = verify_payload(payload)
    if tuple(map(int, version)) <= tuple(map(int, properties["ProductVersion"].split("."))):
        raise ValueError("Corrected installer must upgrade the baseline")
    repo = Path(__file__).resolve().parents[1]
    if (payload / "appsettings.json").read_bytes() != (repo / "installer/default-settings.json").read_bytes():
        raise ValueError("Baseline settings differ from public distribution defaults")
    pin = json.loads((repo / "installer/third-party/wix-ui-source-pin.json").read_text())
    if digest(args.ui_extension) != pin["uiExtensionSha256"]:
        raise ValueError("WiX UI extension differs from its pin")
    author_files(payload, root / "Files.wxs")
    output = args.output.resolve()
    no_links(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError("Do not overwrite a release")
    product = "{" + str(uuid.uuid5(NAMESPACE, args.version + "|" + manifest["SourceRevision"])) + "}"
    with (root / "msi-build.log").open("wb") as log:
        subprocess.run(["wix", "build", "-arch", "x64", "-ext", str(args.ui_extension.resolve()), "-d", "Payload=" + str(payload), "-d", "Version=" + args.version, "-d", "ProductCode=" + product, "-d", "SourceRevision=" + manifest["SourceRevision"], "-intermediatefolder", str(root / "wix"), "-pdbtype", "none", "-o", str(output), str(repo / "installer/Infinity.wxs"), str(repo / "installer/InstallerUI.wxs"), str(root / "Files.wxs")], check=True, stdout=log, stderr=subprocess.STDOUT)
    # Ensure authoring/build tooling did not modify the frozen application.
    verify_payload(payload)
    report = {"built": True, "msi": str(output), "sha256": digest(output), "bytes": output.stat().st_size, "version": args.version, "productCode": product, "applicationSourceRevision": manifest["SourceRevision"], "baselineMsiSha256": args.sha256, "applicationBytesUnchanged": True, "verifierManifestFiles": len(manifest["Files"]), "payload": str(payload), "signing": "Unsigned; trusted signing still required to address publisher reputation warnings", "definitionFiles": [{"path": str(p.relative_to(repo)), "sha256": digest(p)} for p in (repo / "installer/Infinity.wxs", repo / "installer/InstallerUI.wxs", Path(__file__))]}
    output.with_suffix(".build.json").write_text(json.dumps(report, indent=2))
    output.with_suffix(".sha256").write_text(report["sha256"] + "  " + output.name + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
