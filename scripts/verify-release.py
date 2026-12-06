"""Verify the public distribution without importing or executing the integration."""

import argparse
import ast
import hashlib
import io
import json
from pathlib import Path
import re
import stat
import tokenize
import zipfile

PREFIX = "custom_components/hcloud/"
MODULES = (
    "__init__", "config_flow", "bridge", "capabilities", "crypto", "pairing",
    "panel", "runtime", "settings", "transport", "history", "light_history",
    "lan", "lan_address", "remote_rules",
)
ASSETS = (
    "manifest.json", "strings.json", "translations/en.json", "translations/zh-Hans.json",
    "frontend/panel.js", "frontend/brand.png", "brand/icon.png", "brand/icon@2x.png",
    "history_metrics.json", "README.md", "THIRD_PARTY_NOTICES.md",
)
PAYLOAD = set(ASSETS) | {name + ".py" for name in MODULES}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(root, tag=None):
    root = Path(root)
    package = root / "custom_components/hcloud"
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    version = manifest.get("version", "")
    require(re.fullmatch(r"\d+\.\d+\.\d+", version), "invalid release version")
    require(manifest.get("domain") == "hcloud", "invalid integration domain")
    require(tag is None or tag == f"v{version}", "tag and manifest version disagree")
    folder = root / "releases" / f"v{version}"
    archive = folder / f"hcloud-{version}-portable.zip"
    checksum = archive.with_suffix(".zip.sha256")
    fields = checksum.read_text(encoding="utf-8").split()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    require(fields == [digest, archive.name], "ZIP checksum or filename mismatch")
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        expected = {PREFIX + name for name in PAYLOAD | {"release.json"}}
        require(len(names) == len(expected) and set(names) == expected,
                "ZIP file allowlist mismatch")
        require(all(not stat.S_ISLNK(info.external_attr >> 16)
                    for info in zipped.infolist()), "ZIP symlinks are forbidden")
        metadata = json.loads(zipped.read(PREFIX + "release.json"))
        require(metadata.get("format") == 2 and metadata.get("kind") == "portable-python",
                "invalid portable format")
        require(metadata.get("version") == version, "release metadata version mismatch")
        require(metadata.get("python_syntax_floor") == "3.11", "invalid syntax floor")
        require(metadata.get("validation", {}).get("status") == "passed",
                "only tested releases may be published")
        payload = {name: zipped.read(PREFIX + name) for name in PAYLOAD}
        inventory = {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}
        require(metadata.get("files") == inventory, "release file inventory mismatch")
        for name in names:
            require((root / name).read_bytes() == zipped.read(name),
                    f"repository and ZIP disagree: {name}")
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
    expected_tree = {PREFIX + name for name in PAYLOAD | {"release.json"}} | {
        "README.md", "THIRD_PARTY_NOTICES.md", "scripts/verify-release.py",
        ".github/workflows/release.yml",
    }
    releases = root / "releases"
    for directory in releases.iterdir():
        require(directory.is_dir() and re.fullmatch(r"v\d+\.\d+\.\d+", directory.name),
                f"unexpected release path: {directory.name}")
        release_version = directory.name[1:]
        expected_tree.update({
            f"releases/{directory.name}/NOTES.md",
            f"releases/{directory.name}/hcloud-{release_version}-portable.zip",
            f"releases/{directory.name}/hcloud-{release_version}-portable.zip.sha256",
        })
    paths = [path for path in root.rglob("*") if ".git" not in path.relative_to(root).parts]
    require(not any(path.is_symlink() for path in paths), "repository symlinks are forbidden")
    actual_tree = {path.relative_to(root).as_posix() for path in paths if path.is_file()}
    require(actual_tree == expected_tree,
            f"public repository allowlist mismatch: {sorted(actual_tree ^ expected_tree)}")
    return {"version": version, "archive": archive.name, "sha256": digest,
            "integration_files": len(PAYLOAD) + 1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--tag")
    args = parser.parse_args()
    print(json.dumps(verify(args.root, args.tag), indent=2))
