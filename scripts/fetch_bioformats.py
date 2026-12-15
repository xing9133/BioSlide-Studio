"""CI-only official JAR download, retry and structural validation."""
import os
import http.client
from pathlib import Path
import time
import urllib.request
import zipfile

URL="https://downloads.openmicroscopy.org/bio-formats/8.3.0/artifacts/bioformats_package.jar"
SIZE=53812386

def main():
    dest=Path(os.environ["BIOSLIDE_BF_JAR"])
    temp=dest.with_suffix(".part")
    for attempt in range(4):
        try:
            with urllib.request.urlopen(URL,timeout=60) as src,temp.open("wb") as out:
                total=0
                while block:=src.read(1024*1024):
                    total+=len(block)
                    if total>SIZE:
                        raise ValueError("unexpected JAR size")
                    out.write(block)
            if total!=SIZE:
                raise ValueError(f"incomplete JAR: {total}/{SIZE}")
            with zipfile.ZipFile(temp) as jar:
                if "loci/formats/ImageReader.class" not in jar.namelist() or jar.testzip() is not None:
                    raise ValueError("JAR archive integrity check failed")
            temp.replace(dest)
            return
        except (OSError,ValueError,zipfile.BadZipFile,http.client.HTTPException) as exc:
            print(f"attempt {attempt+1}: {exc}",flush=True)
            if attempt==3:
                raise
            time.sleep(2**attempt)
        finally:
            temp.unlink(missing_ok=True)

if __name__=="__main__":
    main()
