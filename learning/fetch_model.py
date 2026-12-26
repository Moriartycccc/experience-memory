"""Explicit one-time download; the import command never accesses a network."""
import argparse
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from .semantic import REVISION, FILES, verified


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    folder = Path(parser.parse_args().folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        dest = folder / name
        if dest.exists():
            verified(folder, name)
            print(name, "already verified")
            continue
        path = name if name.endswith("json") else "onnx/" + name
        url = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/" + REVISION + "/" + path
        with urlopen(url, timeout=90) as response:
            data = response.read(25_000_001)
        if sha256(data).hexdigest() != digest:
            raise ValueError("model download integrity check failed")
        with dest.open("xb") as output:
            output.write(data)
        print(name, "verified")


if __name__ == "__main__":
    main()
