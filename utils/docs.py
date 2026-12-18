import json
import os
import subprocess
import sys
from pathlib import Path

root = Path(__file__).parent.parent
type_enforced = root / "type_enforced" / "__init__.py"

VERSION = "2.14.0"
OLD_DOC_VERSIONS = [
    "2.13.2",
    "2.12.3",
    "2.11.0",
    "2.10.1",
    "2.9.0",
    "2.8.1",
    "2.7.0",
    "2.6.0",
    "2.5.0",
    "2.4.0",
    "2.3.0",
    "2.2.3",
    "2.1.0",
    "2.0.0",
    "1.10.2",
    "1.9.0",
    "1.8.1",
    "1.7.0",
    "1.6.0",
    "1.5.0",
    "1.4.0",
    "1.3.0",
    "1.2.0",
    "1.1.1",
    "0.0.16",
]


def update_versions_manifest():
    """Write all available documentation versions to docs/versions.json and docs/versions.js."""
    versions = [VERSION] + OLD_DOC_VERSIONS
    versions_json = root / "docs" / "versions.json"
    versions_json.write_text(json.dumps(versions, indent=2) + "\n")

    versions_js = root / "docs" / "versions.js"
    versions_js.write_text(
        f"window.DOC_VERSIONS = {json.dumps(versions, indent=2)};\n"
    )


def generate_docs(version):
    out_dir = str(root / "docs" / version)
    template_dir = str(root / "doc_template")

    if version != "./" and version != VERSION:
        # One-time rebuild of older versions from dist/ tarballs
        tarball = str(root / "dist" / f"type_enforced-{version}.tar.gz")
        subprocess.run(
            [
                "uv",
                "run",
                "--isolated",
                "--with",
                tarball,
                "--with",
                "pdoc",
                "pdoc",
                "-o",
                out_dir,
                "-t",
                template_dir,
                "type_enforced",
            ],
            check=True,
            cwd=str(root),
        )
    else:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "pdoc",
                "-o",
                out_dir,
                "-t",
                template_dir,
                "./type_enforced",
            ],
            check=True,
        )



# Build __init__.py from README
readme = (root / "README.md").read_text()
type_enforced.write_text(
    f'"""\n{readme}\n"""\n\nfrom .enforcer import Enforcer, FastEnforcer, FunctionMethodEnforcer\nfrom .module import ModuleEnforcer, FastModuleEnforcer\nfrom .utils import has_cpp\n'
)

# Update the versions manifest loaded dynamically by client-side JS
update_versions_manifest()

# Generate current docs
generate_docs("./")
generate_docs(VERSION)

# Rebuild old versions if '--rebuild-old' is passed or when executed with all
if "--rebuild-old" in sys.argv:
    for version in OLD_DOC_VERSIONS:
        print(f"Rebuilding docs for version {version}...")
        generate_docs(version)
