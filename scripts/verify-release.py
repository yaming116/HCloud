"""Verify the distribution tree and optionally build GitHub Release assets."""

import argparse
import ast
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import tempfile
import tokenize
import zipfile

PREFIX = "custom_components/hcloud/"
MODULES = (
    "__init__", "config_flow", "bridge", "capabilities", "crypto", "pairing",
    "panel", "runtime", "settings", "transport", "history", "light_history",
    "lan", "lan_address", "remote_rules", "presence", "sensor",
)
ASSETS = (
    "manifest.json", "strings.json", "translations/en.json", "translations/zh-Hans.json",
    "frontend/panel.js", "frontend/brand.png", "frontend/official-account-qr.jpeg",
    "brand/icon.png", "brand/icon@2x.png",
    "history_metrics.json", "README.md", "THIRD_PARTY_NOTICES.md",
)
PAYLOAD = set(ASSETS) | {name + ".py" for name in MODULES}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(root, tag=None):
    root = Path(root)
    expected_tree = {PREFIX + name for name in PAYLOAD | {"release.json"}} | {
        "README.md", "THIRD_PARTY_NOTICES.md", "scripts/verify-release.py",
        ".github/workflows/release.yml", ".gitignore",
    }
    paths = [path for path in root.rglob("*") if ".git" not in path.relative_to(root).parts]
    require(not any(path.is_symlink() for path in paths), "repository symlinks are forbidden")
    actual_tree = {path.relative_to(root).as_posix() for path in paths if path.is_file()}
    require(actual_tree == expected_tree,
            f"public repository allowlist mismatch: {sorted(actual_tree ^ expected_tree)}")
    package = root / "custom_components/hcloud"
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    version = manifest.get("version", "")
    require(re.fullmatch(r"\d+\.\d+\.\d+", version), "invalid release version")
    require(manifest.get("domain") == "hcloud", "invalid integration domain")
    require(tag is None or tag == f"v{version}", "tag and manifest version disagree")
    metadata = json.loads((package / "release.json").read_text(encoding="utf-8"))
    require(metadata.get("format") == 2 and metadata.get("kind") == "portable-python",
            "invalid portable format")
    require(metadata.get("version") == version, "release metadata version mismatch")
    require(metadata.get("python_syntax_floor") == "3.11", "invalid syntax floor")
    require(metadata.get("validation", {}).get("status") == "passed",
            "only tested releases may be published")
    payload = {name: (package / name).read_bytes() for name in PAYLOAD}
    inventory = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
    require(metadata.get("files") == inventory, "release file inventory mismatch")
    require((root / "THIRD_PARTY_NOTICES.md").read_bytes()
            == payload["THIRD_PARTY_NOTICES.md"], "third-party notice mismatch")
    require(b"sourceMappingURL" not in payload["frontend/panel.js"],
            "frontend source map reference is forbidden")
    for module in MODULES:
        name = module + ".py"
        source = payload[name].decode("utf-8")
        tree = ast.parse(source, filename=name, feature_version=(3, 11))
        compile(tree, name, "exec")
        require(not any(token.type == tokenize.COMMENT for token
                        in tokenize.generate_tokens(io.StringIO(source).readline)),
                f"untransformed Python comments: {name}")
        require(not any(ast.get_docstring(node) for node in ast.walk(tree)
                        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                             ast.AsyncFunctionDef))),
                f"untransformed Python docstrings: {name}")
        if module == "__init__":
            values = [ast.literal_eval(node.value) for node in tree.body
                      if isinstance(node, ast.Assign) and any(
                          isinstance(target, ast.Name) and target.id == "MINIMUM_HA_VERSION"
                          for target in node.targets)]
            require(values == [metadata.get("minimum_home_assistant")] and values[0],
                    "minimum HA version mismatch")
    return {"version": version, "integration_files": len(PAYLOAD) + 1}


def verify_archive(root, archive, tag=None):
    root, archive = Path(root), Path(archive)
    result = verify(root, tag)
    require(archive.name == f'hcloud-{result["version"]}-portable.zip',
            "archive filename and version disagree")
    fields = archive.with_suffix(".zip.sha256").read_text(encoding="utf-8").split()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    require(fields == [digest, archive.name], "ZIP checksum or filename mismatch")
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        expected = {PREFIX + name for name in PAYLOAD | {"release.json"}}
        require(len(names) == len(expected) and set(names) == expected,
                "ZIP file allowlist mismatch")
        require(all(not stat.S_ISLNK(info.external_attr >> 16)
                    for info in zipped.infolist()), "ZIP symlinks are forbidden")
        for name in names:
            require((root / name).read_bytes() == zipped.read(name),
                    f"repository and ZIP disagree: {name}")
    return {**result, "archive": archive.name, "sha256": digest}


def build(root, output_dir, tag=None):
    root, output_dir = Path(root).resolve(), Path(output_dir).resolve()
    require(output_dir != root and root not in output_dir.parents,
            "release output must be outside the repository")
    result = verify(root, tag)
    filename = f'hcloud-{result["version"]}-portable.zip'
    destination = output_dir / filename
    checksum = destination.with_suffix(".zip.sha256")
    require(not destination.exists() and not checksum.exists(), "release output already exists")
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".hcloud-build-", dir=output_dir) as temporary:
        archive = Path(temporary) / filename
        with zipfile.ZipFile(archive, "w") as zipped:
            for name in sorted(PAYLOAD | {"release.json"}):
                info = zipfile.ZipInfo(PREFIX + name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                zipped.writestr(info, (root / PREFIX / name).read_bytes(),
                                compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        staged_checksum = archive.with_suffix(".zip.sha256")
        staged_checksum.write_text(f"{digest}  {filename}\n", encoding="utf-8")
        verify_archive(root, archive, tag)
        archive.replace(destination)
        staged_checksum.replace(checksum)
    return {**result, "archive": str(destination), "sha256": digest}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--tag")
    parser.add_argument("--output-dir", type=Path,
                        help="build ZIP and SHA-256 outside the repository")
    args = parser.parse_args()
    result = (build(args.root, args.output_dir, args.tag) if args.output_dir
              else verify(args.root, args.tag))
    print(json.dumps(result, indent=2))
