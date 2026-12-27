"""Install the local Chinese-to-English model used for Bilinovel titles."""

from hashlib import sha256
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

MODEL = Path(__file__).resolve().parents[1] / "models" / "translate-zh_en-1_9"
URL = "https://argos-net.com/v1/translate-zh_en-1_9.argosmodel"
SHA256 = "62e7af5a3a48b530e47b7b3e5c78c2de79073ecd815750d2bf3ab35b4a67da2d"
FILES = ("sentencepiece.model", "model/config.json", "model/model.bin",
         "model/shared_vocabulary.json", "metadata.json", "README.md")


def install(archive=None):
    if all((MODEL / name).is_file() for name in FILES):
        return
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MODEL.parent) as tmp:
        if archive is None:
            archive = Path(tmp) / "model.zip"
            print("Downloading the Argos Chinese-to-English model…")
            with urlopen(URL, timeout=60) as response, archive.open("wb") as output:
                copyfileobj(response, output)
        with archive.open("rb") as data:
            digest = sha256()
            for chunk in iter(lambda: data.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != SHA256:
            raise ValueError("The downloaded title model did not match the expected checksum.")
        with ZipFile(archive) as package:
            for name in FILES:
                package.extract(f"{MODEL.name}/{name}", tmp)
        for name in FILES:
            target = MODEL / name
            target.parent.mkdir(parents=True, exist_ok=True)
            (Path(tmp) / MODEL.name / name).replace(target)


if __name__ == "__main__":
    install()
    print(f"Title translation is ready in {MODEL}")
