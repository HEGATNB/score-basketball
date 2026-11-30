from hashlib import file_digest
from pathlib import Path
import re


def model_version(path):
    with open(path, "rb") as weights:
        return "model-v1+" + file_digest(weights, "sha256").hexdigest()[:12]


def active_model_directory(root):
    root = Path(root)
    try:
        release = (root / "active-model").read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return root
    if not re.fullmatch(r"release-[0-9a-f]{32}", release):
        raise ValueError("Invalid model release name")
    return root / release


def publish_model_directory(root, release):
    root = Path(root)
    temporary = root / f".{release.name}.tmp"
    temporary.write_text(release.name + "\n", encoding="ascii")
    temporary.replace(root / "active-model")
