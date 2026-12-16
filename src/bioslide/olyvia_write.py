"""Experimental VSI-copy interoperability for the verified OlyVIA XML subset.

Keep all offsets and the file length unchanged by reusing existing measurement
storage. Insufficient space is an explicit failure, never an unsafe relocation.
"""
from copy import deepcopy
from dataclasses import asdict
from pathlib import Path
import hashlib
import json
import math
import os
import re
import shutil
import stat
import tempfile
from contextlib import contextmanager
from datetime import datetime
import xml.etree.ElementTree as ET

from . import olyvia
from .annotation_exchange import geometry
from .legacy_annotations import same_vertices, merge_reviewed

MARKER = olyvia.SYNC_MARKER


def caption(roi):
    return roi.label or 'ROI ' + roi.uid[:8]


def _prop(obj, key):
    node = obj.find(f'./Property[@Key="measure:{key}"]')
    if node is None or len(node) != 1:
        raise ValueError('OlyVIA 测量模板缺少属性：' + key)
    return node[0]


def _strip_whitespace(root):
    for node in root.iter():
        if len(node) and node.text is not None and not node.text.strip():node.text = None
        if node.tail is not None and not node.tail.strip():node.tail = None


def patch(path, reader, rois):
    """Return new VSI bytes and a manifest, without writing any file."""
    path = Path(path)
    if path.suffix.lower() != '.vsi':raise ValueError('只支持 VSI 副本回写')
    if getattr(reader, 'z', 0) != 0 or getattr(reader, 't', 0) != 0:
        raise ValueError('暂只支持 Z=0、T=0 的回写')
    rois = tuple(rois)
    geometry(rois, reader.info)
    if not rois or any(r.legacy_source for r in rois):
        raise ValueError('请选择 BioSlide 新建的 ROI；不重复写入历史保护框')
    meta = olyvia.load(path, reader)
    existing, issues = olyvia.history(path, reader, meta)
    if issues:raise ValueError('现有标注未完整识别，暂停回写：' + '; '.join(issues[:5]))
    carriers = [r for r in meta['records'] if r[0][:2] == meta['stack'] and len(r[0]) == 4 and r[0][-1][0] == 2024]
    if len(carriers) != 1:
        raise ValueError('当前组织层需要一个已验证的测量数据块；不新建未知格式的数据块')
    chain, _, begin, end, _, _ = carriers[0]
    raw = meta['raw']
    start = raw.find('<?xml'.encode('utf-16le'), begin, end)
    stop = raw.find('</siXML>'.encode('utf-16le'), start, end) + 16
    if start < begin or stop <= start:raise ValueError('测量 XML 范围无效')
    root = ET.fromstring(raw[start:stop].decode('utf-16le'))
    version = root.find('./Holder/PropertySet/Property[@Key="measure:ObjectVersion"]/int')
    objects = root.find('./Holder/PropertySet/Property[@Key="measure:ObjectList"]')
    if version is None or version.text != '5' or objects is None or len(objects) != len(existing) or not len(objects):
        raise ValueError('回写仅支持已验证的非空 ObjectVersion 5 多边形测量列表')
    original = deepcopy(root)
    ids = set()
    exported = {}
    for component in objects:
        obj = component.find('PropertySet')
        identity = int(_prop(obj, 'ObjectCreationID').text)
        if identity in ids:raise ValueError('原有测量对象 ID 重复')
        ids.add(identity)
        match = MARKER.search(_prop(obj, 'ObjectName').text or '')
        if match:
            if match[1] in exported:raise ValueError('已有 BioSlide 标记身份重复')
            exported[match[1]] = component
    next_id = max(ids) + 1
    manifest_by_uid=olyvia.sync_rows(path,meta,reader)
    inserted, updated = [], []
    template = deepcopy(objects[0])
    for roi in rois:
        component = exported.get(roi.uid)
        if component is None:
            component = deepcopy(template)
            _prop(component.find('PropertySet'), 'ObjectCreationID').text = str(next_id)
            next_id += 1
            objects.append(component)
            inserted.append(roi.uid)
        else:updated.append(roi.uid)
        obj = component.find('PropertySet')
        _prop(obj, 'ShapeClass').text = 'xv.polygon.meas'
        _prop(obj, 'ObjectName').text = caption(roi) + '\n[BioSlide ROI ' + roi.uid + ']'
        requested = [tuple((xy[i] * meta['scale'][i] + meta['origin'][i] - meta['doc_origin'][i]) / meta['doc_scale'][i]
                            for i in (0, 1)) for xy in roi.corners()]
        # Verified against OlyVIA save/reopen: native vertices are pixel centers.
        points = [tuple(math.floor(v)+.5 for v in pair) for pair in requested]
        local_points=[tuple((pair[i]*meta['doc_scale'][i]+meta['doc_origin'][i]-meta['origin'][i])/meta['scale'][i]
                            for i in (0,1)) for pair in points]
        rounding=max(math.dist(a,b) for a,b in zip(local_points,roi.corners()))
        if not all(0<=x<=reader.info.levels[0].width and 0<=y<=reader.info.levels[0].height for x,y in local_points):
            raise ValueError('OlyVIA 像素中心取整后超出组织层边界')
        vertex_property = obj.find('./Property[@Key="measure:ShapePoints"]')
        if vertex_property is None:raise ValueError('测量模板没有顶点列表')
        vertex_property.clear()
        vertex_property.set('Key', 'measure:ShapePoints');vertex_property.set('IsArray', 'true')
        for x, y in points:
            vec = ET.SubElement(ET.SubElement(vertex_property, 'Component'), 'CdVec2')
            ET.SubElement(vec, 'double').text = format(x, '.17g')
            ET.SubElement(vec, 'double').text = format(y, '.17g')
        anchor = obj.find('./Property[@Key="measure:ShapeProps"]/PropertySet/Property[@ID="327680"]/CdVec2')
        if anchor is None or len(anchor) != 2:raise ValueError('测量模板缺少文字锚点')
        for node, value in zip(anchor, points[0]):node.text = format(value, '.17g')
        manifest_by_uid[roi.uid]=dict(roi=asdict(roi), caption=caption(roi), global_points=points,
                                     local_points=local_points, rounding_pixels=rounding)
    if len(objects) > 500:raise ValueError('写入后标注数超过 500 项')
    _strip_whitespace(root)
    xml = '<?xml version="1.0" encoding="UTF-16" standalone="yes"?>\r\n' + ET.tostring(root, encoding='unicode')
    encoded = xml.encode('utf-16le')
    capacity = stop-start
    if len(encoded) > capacity:
        raise ValueError(f'现有 VSI 测量块空间不足（需要 {len(encoded)} 字节，可用 {capacity}）；未生成回写文件。请减少本次选区。')
    xml = xml.replace('</siXML>', ' ' * ((capacity-len(encoded))//2) + '</siXML>')
    patched = raw[:start] + xml.encode('utf-16le') + raw[stop:]
    if len(patched) != len(raw):raise ValueError('拒绝改变 VSI 长度或未知偏移')
    # Existing unowned objects must survive XML serialization without semantic edits.
    for before, after in zip(original.find('./Holder/PropertySet/Property[@Key="measure:ObjectList"]'), objects):
        name = _prop(before.find('PropertySet'), 'ObjectName').text or ''
        match = MARKER.search(name)
        if match and match[1] in {r.uid for r in rois}:continue
        _strip_whitespace(before)
        if ET.tostring(before) != ET.tostring(after):raise ValueError('原有 OlyVIA 标注意外变化')
    return patched, dict(version=1, stack_id=meta['stack'][1][1], series=getattr(reader, 'series', None),
        size=[reader.info.levels[0].width, reader.info.levels[0].height],
        source_sha256=hashlib.sha256(raw).hexdigest(), output_sha256=hashlib.sha256(patched).hexdigest(),
        original_count=len(existing), output_count=len(objects), inserted=inserted, updated=updated,
        rois=list(manifest_by_uid.values()), xml_capacity_bytes=capacity, xml_used_bytes=len(encoded),
        max_rounding_pixels=max(row.get('rounding_pixels',0) for row in manifest_by_uid.values()),
        verification='BioSlide 回读通过；仍需使用 OlyVIA 打开核对本次输出')


def export_copy(path, reader, rois, destination, *, cancel=None):
    """Create a new complete project directory; never modify the source project."""
    rois=tuple(rois)
    path, destination = Path(path).resolve(), Path(destination).resolve()
    if destination.exists():raise FileExistsError('目标目录已存在，请选择新的副本目录')
    companion = path.parent / ('_' + path.stem + '_')
    if not companion.is_dir():raise ValueError('找不到 VSI 配套目录')
    patched, manifest = patch(path, reader, rois)
    entries = [path] + sorted(p for p in companion.rglob('*') if p.is_file())
    if len(entries) > 8192:raise ValueError('项目文件超过复制预算')
    if destination.is_relative_to(companion) or destination == path.parent:
        raise ValueError('输出目录不能位于原配套目录内')
    before = {}
    for p in [companion] + list(companion.rglob('*')) + [path]:
        s = p.lstat()
        if p.is_symlink() or getattr(s, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0):
            raise ValueError('不复制符号链接或重解析点')
        if p.is_file():before[str(p)] = (s.st_size, s.st_mtime_ns)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.bioslide-olyvia-', dir=destination.parent) as tmp:
        staging = Path(tmp) / 'project';staging.mkdir()
        for p in entries:
            if cancel is not None and cancel.is_set():raise ValueError('已取消复制')
            target = staging / p.relative_to(path.parent)
            target.parent.mkdir(parents=True, exist_ok=True)
            if p == path:target.write_bytes(patched)
            else:shutil.copy2(p, target)
        out = staging / path.name
        sidecar = out.with_name(out.name + '.bioslide-sync.json')
        sidecar.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        decoded, issues = olyvia.history(out, reader)
        if issues or len(decoded) != manifest['output_count']:
            raise ValueError('回写副本未通过完整标注回读')
        for roi in rois:
            match = [r for r in decoded if r.exchange_uid == roi.uid]
            expected=next(row['local_points'] for row in manifest['rois'] if row['roi']['uid']==roi.uid)
            if len(match) != 1 or any(math.dist(a,b)>1e-6 for a,b in zip(expected,match[0].legacy_points)):
                raise ValueError('回写坐标或 ROI 身份校验失败')
        after = {str(p):(p.stat().st_size,p.stat().st_mtime_ns) for p in entries}
        if before != after or hashlib.sha256(path.read_bytes()).hexdigest() != manifest['source_sha256']:
            raise ValueError('复制期间源项目变化，未发布副本')
        if cancel is not None and cancel.is_set():raise ValueError('已取消复制')
        if not staging.resolve().is_relative_to(Path(tmp).resolve()) or destination.exists():
            raise ValueError('副本发布路径冲突')
        staging.rename(destination)
    return destination / path.name, manifest


def merge_import(existing, incoming, info, baselines=None):
    """Refresh matching OlyVIA object identities, preserving the BioSlide UID."""
    from dataclasses import replace
    prepared, conflicts, updates = [], 0, {}
    for roi in incoming:
        identity = roi.legacy_source.rsplit(':', 1)[0] if roi.legacy_source.startswith('OlyVIA:') else ''
        matches = [old for old in existing if (roi.exchange_uid and roi.exchange_uid in (old.uid, old.exchange_uid))
                   or (identity and old.legacy_source.startswith(identity + ':'))]
        if matches:
            if len(matches) != 1:
                conflicts += 1
                roi = replace(roi, exchange_uid='')
            else:
                old = matches[0]
                updates[old.uid]=replace(roi,uid=old.uid,export_count=old.export_count,
                                         group=roi.group or old.group,note=roi.note or old.note,
                                         exchange_uid='')
                continue
        prepared.append(roi)
    refreshed=[updates.get(old.uid,old) for old in existing]
    return merge_reviewed(refreshed, prepared, info), conflicts


def _durable_write(path, data):
    with Path(path).open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


@contextmanager
def _reserve_file(path):
    """Deny readers/writers while allowing our atomic replacement on Windows."""
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,
                                     wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
        kernel.CreateFileW.restype=wintypes.HANDLE
        kernel.CloseHandle.argtypes=[wintypes.HANDLE]
        kernel.GetFileSizeEx.argtypes=[wintypes.HANDLE,ctypes.POINTER(ctypes.c_longlong)]
        kernel.SetFilePointerEx.argtypes=[wintypes.HANDLE,ctypes.c_longlong,ctypes.c_void_p,wintypes.DWORD]
        kernel.ReadFile.argtypes=[wintypes.HANDLE,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.c_void_p]
        handle=kernel.CreateFileW(str(path),0xc0000000,4,None,3,0,None)
        if handle == ctypes.c_void_p(-1).value:
            code=ctypes.get_last_error()
            raise PermissionError(f'无法独占保存文件（Windows {code}）；请关闭 OlyVIA 中的此切片或其他占用它的窗口后重试')
        def read():
            size=ctypes.c_longlong()
            if not kernel.GetFileSizeEx(handle,ctypes.byref(size)) or not 0<=size.value<=olyvia.MAX_BYTES:
                raise ValueError('保存文件大小无法核验')
            if not kernel.SetFilePointerEx(handle,0,None,0):raise OSError('无法核验已锁定文件')
            result=[];remaining=size.value
            while remaining:
                length=min(remaining,1024*1024);buf=ctypes.create_string_buffer(length);got=wintypes.DWORD()
                if not kernel.ReadFile(handle,buf,length,ctypes.byref(got),None) or got.value==0:
                    raise OSError('无法读取已锁定文件')
                result.append(buf.raw[:got.value]);remaining-=got.value
            return b''.join(result)
        closed=False
        def close():
            nonlocal closed
            if not closed:
                kernel.CloseHandle(handle);closed=True
        read.close=close
        try:yield read
        finally:close()
    else:
        import fcntl
        with Path(path).open('rb+') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            def read():
                stream.seek(0)
                data=stream.read(olyvia.MAX_BYTES+1)
                if len(data)>olyvia.MAX_BYTES:raise ValueError('保存文件超过预算')
                return data
            try:yield read
            finally:fcntl.flock(stream,fcntl.LOCK_UN)


def _companion_stats(path, reader):
    result={}
    for raw in getattr(reader,'used_files',()):
        p=Path(raw)
        if not p.is_absolute():p=path.parent/p
        if p.resolve()==path:continue
        s=p.lstat()
        if p.is_symlink() or not stat.S_ISREG(s.st_mode) or getattr(s,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0):
            raise ValueError('配套像素文件不是普通本地文件')
        if not p.resolve().is_relative_to(path.parent):raise ValueError('配套像素文件位于项目目录外')
        result[str(p.resolve())]=(s.st_size,s.st_mtime_ns)
    if not result:raise ValueError('无法核验配套像素文件，暂不能直接保存')
    return result


def save_current(path, reader, rois, *, expected_sha256=None, release_reader=None):
    """Back up metadata, validate, then replace current VSI and sync JSON.

    The caller must pause all pixel reads. release_reader runs only after a
    candidate passes validation, before acquiring an exclusive Windows handle.
    Companion pixel files are never copied or written.
    """
    path=Path(path)
    if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0):
        raise ValueError('不直接保存符号链接或重解析点')
    path=path.resolve();rois=tuple(rois)
    sidecar=Path(str(path)+'.bioslide-sync.json')
    if sidecar.is_symlink():raise ValueError('同步记录不能是符号链接')
    lock=Path(str(path)+'.bioslide-save.lock')
    try:fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:
        raise ValueError('另一个保存操作正在进行，或上次保存未完成；请检查同目录的保存锁与自动备份') from None
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:stream.write(str(os.getpid()))
        original_stat=path.stat()
        with path.open('rb') as f:original=f.read(olyvia.MAX_BYTES+1)
        if len(original)>olyvia.MAX_BYTES:raise ValueError('VSI 元数据超过保存预算')
        original_hash=hashlib.sha256(original).hexdigest()
        if expected_sha256 is not None and original_hash!=expected_sha256:
            raise ValueError('VSI 已被外部修改，请先刷新历史标注，未覆盖文件')
        old_sidecar=sidecar.read_bytes() if sidecar.exists() else None
        if old_sidecar is not None and len(old_sidecar)>2*1024*1024:raise ValueError('同步记录超过预算')
        pixels=_companion_stats(path,reader)
        patched,manifest=patch(path,reader,rois)
        if manifest['source_sha256']!=original_hash:raise ValueError('准备保存期间 VSI 发生变化，请刷新后重试')
        old_json=json.loads(old_sidecar) if old_sidecar is not None else {}
        same_rows=json.dumps(old_json.get('rois'),sort_keys=True,ensure_ascii=False)==json.dumps(manifest['rois'],sort_keys=True,ensure_ascii=False)
        if patched==original and same_rows:
            return dict(manifest,unchanged=True,backup=None)
        encoded=json.dumps(manifest,ensure_ascii=False,indent=2).encode('utf-8')
        with tempfile.TemporaryDirectory(prefix='.bioslide-save-',dir=path.parent) as tmp:
            staging=Path(tmp)/path.name;_durable_write(staging,patched)
            staged_json=Path(str(staging)+'.bioslide-sync.json');_durable_write(staged_json,encoded)
            decoded,issues=olyvia.history(staging,reader)
            if issues or len(decoded)!=manifest['output_count']:raise ValueError('直接保存候选未通过回读')
            for roi in rois:
                expected=next(row['local_points'] for row in manifest['rois'] if row['roi']['uid']==roi.uid)
                rows=[r for r in decoded if r.exchange_uid==roi.uid]
                if len(rows)!=1 or any(math.dist(a,b)>1e-6 for a,b in zip(expected,rows[0].legacy_points)):
                    raise ValueError('直接保存候选的身份或坐标不一致')
            if release_reader is not None:release_reader()
            with _reserve_file(path) as read_old:
                if read_old()!=original or (sidecar.read_bytes() if sidecar.exists() else None)!=old_sidecar:
                    raise ValueError('文件在保存前被外部修改，已停止覆盖')
                if hashlib.sha256(staging.read_bytes()).hexdigest()!=manifest['output_sha256']:
                    raise ValueError('临时 VSI 在保存前发生变化，已停止覆盖')
                if _companion_stats(path,reader)!=pixels:raise ValueError('配套像素文件发生变化，已停止保存')
                backups=path.parent/(path.name+'.bioslide-backups');backups.mkdir(exist_ok=True)
                if backups.is_symlink() or getattr(backups.lstat(),'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0):
                    raise ValueError('自动备份目录不能是重解析点')
                backup=Path(tempfile.mkdtemp(prefix=datetime.now().strftime('%Y%m%d-%H%M%S-'),dir=backups))
                _durable_write(backup/path.name,original)
                if old_sidecar is not None:_durable_write(backup/sidecar.name,old_sidecar)
                journal=backup/'save-record.json'
                info=dict(source=str(path),before_sha256=original_hash,after_sha256=manifest['output_sha256'],
                          had_sidecar=old_sidecar is not None,state='prepared')
                journal.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
                vsi_replaced=json_replaced=False
                try:
                    # Windows won't rename over a destination with our own
                    # deny-write handle open. Recheck under that handle,
                    # then release it immediately before the atomic swap.
                    read_old.close()
                    os.replace(staging,path);vsi_replaced=True
                    os.replace(staged_json,sidecar);json_replaced=True
                    if hashlib.sha256(path.read_bytes()).hexdigest()!=manifest['output_sha256']:
                        raise ValueError('保存后 VSI 内容校验失败')
                    if sidecar.read_bytes()!=encoded or _companion_stats(path,reader)!=pixels:
                        raise ValueError('保存后同步记录或配套文件变化')
                    info['state']='committed'
                    journal.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
                except Exception as error:
                    try:
                        if vsi_replaced:
                            rollback=Path(tmp)/'rollback.vsi';_durable_write(rollback,original);os.replace(rollback,path)
                            os.utime(path,ns=(original_stat.st_atime_ns,original_stat.st_mtime_ns))
                        if json_replaced:
                            if old_sidecar is None:sidecar.unlink()
                            else:
                                rollback=Path(tmp)/'rollback.json';_durable_write(rollback,old_sidecar);os.replace(rollback,sidecar)
                        info['state']='rolled_back'
                        journal.write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf-8')
                    except Exception as recovery_error:
                        raise RuntimeError(f'保存未完成且自动恢复失败；请从 {backup} 恢复。{recovery_error}') from error
                    raise RuntimeError(f'保存未完成，已恢复原标注；备份：{backup}。{error}') from error
        return dict(manifest,unchanged=False,backup=str(backup))
    finally:
        lock.unlink(missing_ok=True)
