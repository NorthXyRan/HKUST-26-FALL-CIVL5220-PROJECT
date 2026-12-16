"""Restore the original BIM files from the repository ZIP parts with Python 3."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import zipfile

DATA = Path(__file__).resolve().parents[1] / "datasets"
NAMES = ("gni", "mendeley", "shaw")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def restore(name):
    directory = DATA / name
    raw = directory / "raw"
    expected = json.loads((directory / "bim_sha256.json").read_text())
    parts = sorted(raw.glob(name + ".zip.[0-9][0-9][0-9]"))
    if not parts:
        parts = [raw / (name + ".zip")]
    with tempfile.TemporaryDirectory(dir=directory) as temp:
        work = Path(temp)
        archive = work / "models.zip"
        with archive.open("wb") as out:
            for part in parts:
                with part.open("rb") as stream:
                    shutil.copyfileobj(stream, out, 1024 * 1024)
        pending = []
        with zipfile.ZipFile(archive) as z:
            if sorted(z.namelist()) != sorted(expected):
                raise ValueError(f"{name}: archive contents differ from manifest")
            for index, (filename, checksum) in enumerate(expected.items()):
                target = directory / filename
                if raw.resolve() not in target.resolve().parents or target.is_symlink():
                    raise ValueError(f"Invalid destination: {target}")
                if target.exists():
                    if digest(target) != checksum:
                        raise FileExistsError(f"Preserving different local file: {target}")
                    continue
                stage = work / str(index)
                with z.open(filename) as src, stage.open("wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                if digest(stage) != checksum:
                    raise ValueError(f"Invalid checksum: {filename}")
                pending.append((stage, target))
        for stage, target in pending:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(stage, target)
    print(f"{name}: verified {len(expected)} models, restored {len(pending)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", nargs="?", choices=(*NAMES, "all"), default="all")
    args = parser.parse_args()
    for dataset in NAMES if args.dataset == "all" else [args.dataset]:
        restore(dataset)
