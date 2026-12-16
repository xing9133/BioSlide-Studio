"""Frozen GUI entry point and build-time smoke check."""
import sys


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--bioslide-build-check":
        import json
        import tempfile
        import os
        import zipfile
        from pathlib import Path
        import numpy as np
        import tifffile
        import imagecodecs
        import zarr
        import openslide
        import jpype
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QApplication
        from bioslide.viewer import MainWindow
        from bioslide.open_slide import open_slide
        from bioslide.reader import Region
        from bioslide.bioformats_reader import default_jar

        app = QApplication([])
        jar=default_jar()
        assert jar and Path(jar).is_file(), 'Bundled Bio-Formats JAR is missing'
        with zipfile.ZipFile(jar) as bundled:
            bundled.getinfo('loci/formats/ImageReader.class')
        checks=["Qt window", "TIFF read", "viewer open", "imagecodecs", "zarr", "JPype import", "bundled Bio-Formats JAR"]
        with tempfile.TemporaryDirectory() as tmp:
            settings = QSettings(str(Path(tmp) / "smoke.ini"), QSettings.Format.IniFormat)
            window = MainWindow(settings=settings)
            window.show()
            app.processEvents()
            path = Path(tmp) / "smoke.tif"
            pixels = np.arange(64 * 64 * 3, dtype=np.uint8).reshape(64, 64, 3)
            tifffile.imwrite(path, pixels, photometric="rgb", compression="deflate")
            with open_slide(path) as reader:
                actual = reader.read_region(Region(0, 0, 0, 32, 32))
                np.testing.assert_array_equal(actual, pixels[:32, :32].transpose(2, 0, 1))
            window.open_path(str(path))
            app.processEvents()
            assert window.active_path == str(path.resolve())
            window.close()
            app.processEvents()
            vsi=os.environ.get('BIOSLIDE_VERIFY_VSI')
            if vsi:
                import shutil
                import hashlib
                from PySide6.QtWidgets import QMessageBox
                from bioslide.roi import ROI
                source_vsi=Path(vsi).resolve()
                original_vsi_hash=hashlib.sha256(source_vsi.read_bytes()).hexdigest()
                project=Path(tmp)/'direct-save-project'
                shutil.copytree(source_vsi.parent,project)
                test_vsi=project/source_vsi.name
                pixel_files=[p for p in project.rglob('*') if p.is_file() and p.suffix.lower()=='.ets']
                pixel_signatures={str(p.relative_to(project)):(p.stat().st_size,p.stat().st_mtime_ns) for p in pixel_files}
                settings=QSettings(str(Path(tmp)/'vsi-smoke.ini'),QSettings.Format.IniFormat)
                window=MainWindow(settings=settings)
                reader=open_slide(test_vsi,jar=jar,series=2,z=0,t=0)
                window.attach(reader,str(test_vsi),path_key=str(test_vsi))
                assert len(window.canvas.history_preview)==3,window.roi_panel.history_note.text()
                assert window.fluorescence_panel.mode.isChecked()
                QMessageBox.question=lambda *a,**k:QMessageBox.StandardButton.Yes
                window.confirm_history_import()
                assert len(window.canvas.rois)==3
                roi=window.canvas.rois[0]
                try:window.canvas.add_roi(ROI(roi.cx,roi.cy,10,10),allow_overlap=True)
                except ValueError:pass
                else:raise AssertionError('Packaged historical overlap protection failed')
                window.refresh_olyvia_history()
                window.confirm_history_import()
                assert len(window.canvas.rois)==3
                from bioslide import olyvia,olyvia_write
                test_roi=ROI(roi.cx+1000,roi.cy-800,240,180,17,label='Packaged OlyVIA bridge')
                patched,manifest=olyvia_write.patch(test_vsi,reader,[test_roi])
                bridge=Path(tmp)/'bridge.vsi';bridge.write_bytes(patched)
                Path(str(bridge)+'.bioslide-sync.json').write_text(json.dumps(manifest),encoding='utf-8')
                returned,issues=olyvia.history(bridge,reader)
                assert len(returned)==4 and not issues
                assert any(r.exchange_uid==test_roi.uid for r in returned)
                window.ack_history()
                assert window.canvas.history_reviewed
                added=False
                for x,y in ((500,500),(17700,500),(500,18700),(17700,18700),(9100,9600)):
                    try:
                        window.canvas.add_roi(ROI(x,y,180,140,0,label='Packaged direct save'))
                        added=True;break
                    except ValueError:pass
                assert added,'Could not find a non-overlapping test ROI'
                window.save_olyvia_current()
                saved,save_issues=olyvia.history(test_vsi,window.canvas.reader)
                assert not save_issues and len(saved)==4
                assert sum(r.label=='Packaged direct save' for r in saved)==1
                assert window.active_path==str(test_vsi)
                assert window._roi_archive_valid and window.canvas.history_reviewed
                after_pixel_signatures={str(p.relative_to(project)):(p.stat().st_size,p.stat().st_mtime_ns) for p in pixel_files}
                assert after_pixel_signatures==pixel_signatures,'Direct save changed a companion ETS file'
                assert hashlib.sha256(source_vsi.read_bytes()).hexdigest()==original_vsi_hash,'Direct save changed the original project'
                assert Path(str(test_vsi)+'.bioslide-backups').is_dir()
                checks.extend(['native VSI polygon output','stable ROI identity roundtrip','direct in-place save','metadata backup','companion ETS unchanged','original project unchanged'])
                window.close();app.processEvents()
                checks.extend(['real VSI via bundled JAR','3 OlyVIA ROIs','historical overlap blocked','repeat refresh deduplicated','bright fluorescence enabled'])
            mrxs=os.environ.get('BIOSLIDE_VERIFY_MRXS')
            if mrxs:
                import shutil,hashlib
                from PySide6.QtWidgets import QMessageBox
                from bioslide.mrxs_bundle import fingerprint
                source=Path(mrxs).resolve();before=fingerprint(source)
                source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
                project=Path(tmp)/'caseviewer-mrxs-project'
                shutil.copytree(source.parent,project)
                test_slide=project/source.name
                window=MainWindow(settings=QSettings(str(Path(tmp)/'mrxs-smoke.ini'),QSettings.Format.IniFormat))
                reader=open_slide(test_slide)
                window.attach(reader,str(test_slide),path_key=str(test_slide))
                assert len(window.canvas.history_preview)==1,window.roi_panel.history_note.text()
                roi=window.canvas.history_preview[0]
                assert roi.legacy_name=='\u7528\u4e8e\u9020\u6a21' and len(roi.legacy_points)==4
                QMessageBox.question=lambda *a,**k:QMessageBox.StandardButton.Yes
                window.confirm_history_import();window.ack_history()
                assert len(window.canvas.rois)==1 and window.canvas.history_reviewed
                assert fingerprint(source)==before and hashlib.sha256(source.read_bytes()).hexdigest()==source_hash
                window.close();app.processEvents()
                checks.extend(['real MRXS via OpenSlide','CaseViewer embedded polygon import','MRXS source unchanged'])
        Path(sys.argv[2]).write_text(json.dumps({
            "status": "ok", "checks": checks,
            "openslide": openslide.__library_version__,
        }), encoding="utf-8")
        return
    from bioslide.viewer import main as viewer_main
    viewer_main()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--bioslide-build-check":
        try:
            main()
        except Exception:
            import json
            import traceback
            from pathlib import Path
            Path(sys.argv[2]).write_text(json.dumps({
                "status": "failed", "traceback": traceback.format_exc(),
            }), encoding="utf-8")
            sys.exit(1)
    else:
        main()
