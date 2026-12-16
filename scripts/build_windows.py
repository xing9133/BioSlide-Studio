"""Build and verify a Windows portable distribution in an isolated venv."""
import json
import os
from pathlib import Path
import sysconfig
import shutil
import subprocess
import sys
import traceback
from datetime import datetime
import zipfile
import hashlib

ROOT = Path(__file__).resolve().parents[1]


def main():
    os.chdir(ROOT)
    with (ROOT / "build-windows.log").open("w", encoding="utf-8") as log:
        def say(message):
            print(message, flush=True)
            log.write(message + "\n")
            log.flush()

        def run(args, **kwargs):
            say("Running: " + subprocess.list2cmdline([str(a) for a in args]))
            with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, encoding="utf-8", errors="replace", **kwargs) as process:
                for line in process.stdout:
                    say(line.rstrip())
                if process.wait():
                    raise RuntimeError(f"Command failed with exit code {process.returncode}")

        try:
            if sys.platform != "win32" or sysconfig.get_platform() != "win-amd64" or sys.maxsize <= 2**32:
                raise RuntimeError("Build requires Windows and x64 Python 3.11+.")
            if sys.version_info < (3, 11):
                raise RuntimeError("Python 3.11 or newer is required.")
            run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                 ".[gui,tiled,openslide,bioformats]", "PySide6-Essentials==6.8.3", "pyinstaller>=6.11,<7"])
            run([sys.executable, "-m", "pip", "check"])
            stamp=datetime.now().strftime('%Y%m%d-%H%M%S')
            staging=ROOT/'build'/('windows-dist-'+stamp)
            jar=ROOT/'build'/'vendor'/'bioformats_package-8.5.0.jar'
            jar.parent.mkdir(parents=True,exist_ok=True)
            if not jar.is_file():
                fetch_env=os.environ.copy()
                fetch_env.update(BIOSLIDE_BF_VERSION='8.5.0',BIOSLIDE_BF_JAR=str(jar))
                run([sys.executable,'scripts/fetch_bioformats.py'],env=fetch_env)
            with zipfile.ZipFile(jar) as archive:
                manifest=archive.read('META-INF/MANIFEST.MF').decode('utf-8')
                if jar.stat().st_size!=53843906 or 'Implementation-Version: 8.5.0' not in manifest or archive.testzip() is not None:
                    raise ValueError('Bundled Bio-Formats JAR failed version/integrity validation')
                archive.getinfo('loci/formats/ImageReader.class')
            say('Bundling Bio-Formats 8.5.0: '+hashlib.sha256(jar.read_bytes()).hexdigest())
            run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
                 "--windowed", "--noupx", "--name", "BioSlide-Studio",
                 "--distpath", str(staging), "--workpath", "build/pyinstaller",
                 "--specpath", "build", "--paths", str(ROOT / "src"),
                 "--collect-all", "openslide_bin", "--collect-all", "imagecodecs",
                 "--collect-all", "zarr", "--collect-all", "jpype",
                 "--add-data", str(jar)+';vendor',
                 "--hidden-import", "openslide", str(ROOT / "scripts/windows_entry.py")])
            dist = ROOT / "dist"
            app_dir = staging / "BioSlide-Studio"
            report = ROOT / "build" / "windows-smoke.json"
            report.unlink(missing_ok=True)
            env = os.environ.copy()
            env["QT_QPA_PLATFORM"] = "offscreen"
            say("Checking the packaged executable (timeout: 120 seconds)...")
            completed = subprocess.run([str(app_dir / "BioSlide-Studio.exe"), "--bioslide-build-check", str(report)],
                                       env=env, timeout=120, cwd=app_dir)
            if not report.is_file():
                raise RuntimeError(f"EXE did not produce a check report; exit code {completed.returncode}.")
            result = json.loads(report.read_text(encoding="utf-8"))
            if completed.returncode or result.get("status") != "ok":
                raise RuntimeError(f"Packaged smoke check failed: {result}")
            say("Packaged executable check passed: " + json.dumps(result))
            shutil.copy2(report, app_dir / "build-check.json")
            shutil.copy2(ROOT / "docs/BUILD-WINDOWS.md", app_dir / "BUILD-WINDOWS.md")
            shutil.copy2(ROOT / "docs/OLYVIA-ROI-CN.md", app_dir / "OLYVIA-ROI-CN.md")
            (app_dir/'BIOFORMATS-NOTICE.txt').write_text(
                'Bio-Formats 8.5.0, Open Microscopy Environment.\n'
                'Official binary: https://downloads.openmicroscopy.org/bio-formats/8.5.0/artifacts/bioformats_package.jar\n'
                'Corresponding source: https://github.com/ome/bioformats/tree/v8.5.0\n'
                'Licenses and third-party notices are retained inside the unmodified bundled JAR.\n'
                'SHA256: '+hashlib.sha256(jar.read_bytes()).hexdigest()+'\n',encoding='utf-8')
            run([sys.executable, "-m", "pip", "freeze"])
            frozen = subprocess.check_output([sys.executable, "-m", "pip", "freeze"], text=True)
            (app_dir / "build-dependencies.txt").write_text(frozen, encoding="utf-8")
            say("Creating ZIP...")
            dist.mkdir(exist_ok=True)
            published=dist/('BioSlide-Studio-'+stamp)
            if not app_dir.resolve().is_relative_to((ROOT/'build').resolve()) or not published.resolve().is_relative_to(dist.resolve()):
                raise ValueError('Build publication paths escaped workspace')
            app_dir.rename(published)
            archive = shutil.make_archive(str(dist / ('BioSlide-Studio-windows-x64-'+stamp)), "zip", dist, published.name)
            (dist/'last-build.txt').write_text(str(published/'BioSlide-Studio.exe')+'\n'+archive+'\n',encoding='utf-8')
            say('EXE: '+str(published/'BioSlide-Studio.exe'))
            say("SUCCESS: " + archive)
            return 0
        except Exception:
            say(traceback.format_exc())
            return 1


if __name__ == "__main__":
    sys.exit(main())
