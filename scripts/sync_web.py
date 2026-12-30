"""Copy web/ into public/, which Vercel serves as static files. Run this after changing web/."""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    for source in sorted((ROOT / "web").iterdir()):
        shutil.copyfile(source, ROOT / "public" / "static" / source.name)
    shutil.copyfile(ROOT / "web" / "index.html", ROOT / "public" / "index.html")
    print("public/ now matches web/")
