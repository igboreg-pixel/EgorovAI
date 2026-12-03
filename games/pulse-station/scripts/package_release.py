from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import shutil
ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
WEB = ROOT / "web"
YDX = DIST / "yandex-games"
if YDX.exists(): shutil.rmtree(YDX)
YDX.mkdir(parents=True)
shutil.copy2(WEB / "index.html", YDX / "index.html")
shutil.copytree(WEB / "assets", YDX / "assets")
zip_path = DIST / "PulseStation-YandexHTML5.zip"
with ZipFile(zip_path, "w", ZIP_DEFLATED, compresslevel=9) as z:
    for p in YDX.rglob("*"):
        if p.is_file(): z.write(p, p.relative_to(YDX).as_posix())
assert (YDX / "index.html").is_file()
assert (YDX / "assets" / "station-keyart.webp").is_file()
print(f"Yandex ZIP: {zip_path} ({zip_path.stat().st_size} bytes)")
print(f"Unpacked: {sum(p.stat().st_size for p in YDX.rglob('*') if p.is_file())} bytes")
