"""Pack the clean Windows onedir build, without any local preferences or logs."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED


def pack(root):
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    folder = root / "dist" / "OmniScanner"
    target = root / "installer" / f"OmniScanner-{version}-Portable.zip"
    target.parent.mkdir(exist_ok=True)
    if not (folder / "omni.exe").is_file():
        raise FileNotFoundError(folder / "omni.exe")
    for lang in ("IT", "EN"):
        guide = folder / "_internal" / "manuals" / f"Omni-Scanner-{lang}.pdf"
        if not guide.is_file():
            raise FileNotFoundError(guide)
    with ZipFile(target, "w", ZIP_DEFLATED) as archive:
        archive.write(folder / "OmniScanner.exe", "OmniScanner.exe")
        # la riga di comando (senza Qt), costruita da Omni.spec
        archive.write(folder / "omni.exe", "omni.exe")
        archive.write(root / "LICENSE", "LICENSE")
        archive.writestr("portable.flag", version)
        for path in sorted((folder / "_internal").rglob("*")):
            if path.is_file() and path.suffix.lower() != ".log":
                archive.write(path, path.relative_to(folder))
    return target


if __name__ == "__main__":
    print(pack(Path(__file__).resolve().parents[1]))
