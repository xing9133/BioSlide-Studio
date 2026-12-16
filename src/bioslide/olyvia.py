"""Read-only VSI measurement subset. Unknown layouts fail closed.

Supports little-endian XV record trees, planar calibrated stacks and
xv.freepoly.meas polygons. Coordinates are mapped via document/stack calibration.
No VSI writer and no assumptions based on Bio-Formats series ordering.
"""
from dataclasses import replace
from pathlib import Path
import hashlib
import json
import math
import re
import struct
import xml.etree.ElementTree as ET

from .fluorescence import default_styles
from .roi import ROI, fits

MAX_BYTES = 64 * 1024 * 1024
MAX_RECORDS = 100000
SYNC_MARKER = re.compile(r'\n\[BioSlide ROI ([0-9a-f]{32})\]$')


def sync_rows(path, meta, reader):
    sidecar=Path(str(path)+'.bioslide-sync.json')
    if not sidecar.is_file():return {}
    with sidecar.open('rb') as f:raw=f.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('同步记录超过 2 MiB')
    data=json.loads(raw)
    lv=reader.info.levels[0]
    if data.get('version')!=1 or data.get('stack_id')!=meta['stack'][1][1] or data.get('size')!=[lv.width,lv.height]:
        raise ValueError('同步记录与当前组织层不匹配')
    rows=data.get('rois')
    if not isinstance(rows,list) or len(rows)>500:raise ValueError('同步记录列表无效')
    result={}
    for row in rows:
        roi=ROI(**row['roi'])
        if roi.uid in result or roi.legacy_source or not fits(roi,reader.info):raise ValueError('同步记录身份或几何无效')
        if not isinstance(row.get('caption'),str):raise ValueError('同步记录名称无效')
        points=row.get('local_points')
        if not isinstance(points,list) or len(points)!=4 or any(not isinstance(p,list) or len(p)!=2 or not all(type(v) in (int,float) and math.isfinite(v) for v in p) for p in points):
            raise ValueError('同步记录顶点无效')
        result[roi.uid]=row
    return result


def _records(raw):
    if raw[:4] != b'II*\x00':
        raise ValueError('暂只支持小端 TIFF 结构的 VSI 标注')
    records, visited = [], set()

    def walk(base, path=(), depth=0):
        if depth > 40 or base in visited or base + 24 > len(raw):
            raise ValueError('VSI 记录树循环、过深或不完整')
        visited.add(base)
        header, magic, _, offset, flags, _ = struct.unpack_from('<HHIQII', raw, base)
        if header != 24 or magic != 21321:
            raise ValueError('不支持的 VSI 记录容器')
        count = flags & 0xfffffff
        if count == 0:
            return base + 24
        if count > MAX_RECORDS:
            raise ValueError('VSI 记录数量超过预算')
        at = base + offset
        seen = set()
        for _ in range(count):
            if at in seen or at < base + 24 or at + 16 > len(raw):
                raise ValueError('VSI 记录指针无效')
            seen.add(at)
            ft, tag, nxt, size = struct.unpack_from('<IiII', raw, at)
            data = at + 16
            index = None
            if ft & 0x8000000:
                if data + 4 > len(raw):
                    raise ValueError('VSI 索引截断')
                index = struct.unpack_from('<i', raw, data)[0]
                data += 4
            ext, inline, typ = bool(ft & 0x10000000), bool(ft & 0x40000000), ft & 0xffffff
            end = data if inline else data + size
            if end > len(raw):
                if (ext and typ in (0, 1, 2)) or (tag == 2023 and typ == 2 and ft & 0x20000000):
                    # Volume sizes in XV can include enclosing structural bytes.
                    end = len(raw)
                else:
                    raise ValueError(f'VSI 数据超出文件边界：offset={at}, tag={tag}, type={typ}, size={size}')
            chain = path + ((tag, index),)
            value = size if inline else None
            if not ext and not inline:
                payload = raw[data:end]
                if typ in (4, 5, 6, 256, 257, 258, 259, 8195, 8199) and size % 4 == 0 and size <= 128:
                    value = struct.unpack('<' + 'i' * (size // 4), payload)
                elif typ in (10, 260, 261, 262, 263, 268, 279) and size % 8 == 0 and size <= 128:
                    value = struct.unpack('<' + 'd' * (size // 8), payload)
                elif typ == 8192 and size <= 16384:
                    value = payload.decode('utf-16le').rstrip('\0')
            records.append((chain, value, data, end, typ, ext))
            if len(records) > MAX_RECORDS:
                raise ValueError('VSI 记录数量超过预算')
            if ext and typ in (1, 2):
                end = max(end, walk(data, chain, depth + 1))
            elif ext and typ == 0:
                pos = data
                while pos < end:
                    if pos + 24 > len(raw) or struct.unpack_from('<HH', raw, pos) != (24, 21321):
                        break
                    new = walk(pos, chain, depth + 1)
                    if new <= pos:
                        raise ValueError('VSI 容器无进展')
                    pos = new
            if not nxt:
                return end
            at = base + nxt
        return at

    walk(8)
    return records


def load(path, reader):
    """Return selected-stack metadata; selection is by name, size and calibration."""
    path = Path(path)
    with path.open('rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('VSI 元数据文件超过 64 MiB，未自动解析标注')
    records = _records(raw)
    values = {chain: value for chain, value, *_ in records if value is not None}
    doc = ((2000, 0), (2011, 0), (2012, 0), (2013, 0))
    doc_origin = values.get(doc + ((20006, None),))
    doc_scale = values.get(doc + ((20007, None),))
    lv = reader.info.levels[0]
    matches = []
    for chain, value in values.items():
        if len(chain) != 3 or chain[0] != (2000, 0) or chain[1][0] != 2001 or chain[-1] != (2027, None):
            continue
        stack = chain[:2]
        size = values.get(stack + ((2002, 0), (2018, None), (2053, None)))
        name = values.get(stack + ((2005, None), (2030, None)))
        if size and tuple(size[2:]) == (lv.width, lv.height):
            scene_name = getattr(reader, 'scene_name', None)
            if scene_name is None or name == scene_name:
                matches.append(stack)
    if len(matches) != 1:
        raise ValueError('无法唯一匹配 OlyVIA 组织层；未跨场景迁移标注')
    stack = matches[0]
    origin = values.get(stack + ((2005, None), (2018, None)))
    scale = values.get(stack + ((2005, None), (2019, None)))
    for pair in (doc_origin, doc_scale, origin, scale):
        if not isinstance(pair, tuple) or len(pair) != 2 or not all(math.isfinite(x) for x in pair):
            raise ValueError('VSI 缺少有效的文档/组织层坐标校准')
    if min(*doc_scale, *scale) <= 0:
        raise ValueError('VSI 坐标比例必须为正数')
    for actual, expected in zip(scale, (reader.info.pixel_size_x_um, reader.info.pixel_size_y_um)):
        if expected is None or not math.isclose(actual, expected, rel_tol=1e-6):
            raise ValueError('VSI 校准与当前读取器不一致')
    return dict(raw=raw, records=records, values=values, stack=stack,
                doc_origin=doc_origin, doc_scale=doc_scale, origin=origin, scale=scale)


def history(path, reader, metadata=None):
    meta = metadata or load(path, reader)
    if getattr(reader, 'z', 0) != 0 or getattr(reader, 't', 0) != 0:
        raise ValueError('暂只验证 Z=0、T=0 的 OlyVIA 标注，不跨平面复制')
    raw, stack = meta['raw'], meta['stack']
    rois, issues, identities = [], [], set()
    try:bridge=sync_rows(path,meta,reader)
    except (ValueError,TypeError,KeyError,OSError) as exc:
        bridge={};issues.append('同步配套记录无法核验：'+str(exc))
    for chain, _, start, end, typ, ext in meta['records']:
        if chain[:2] != stack or len(chain) != 4 or chain[2][0] != 2002 or chain[3][0] != 2024:
            continue
        payload = raw[start:end]
        marker = '<?xml'.encode('utf-16le')
        left = payload.find(marker)
        right = payload.find('</siXML>'.encode('utf-16le'), left)
        if left < 0 or right < 0 or right - left > 4 * 1024 * 1024:
            issues.append('组织层包含未支持的测量对象存储，未忽略为无标注')
            continue
        xml = payload[left:right + 16].decode('utf-16le')
        if re.search(r'<!\s*(DOCTYPE|ENTITY)', xml, re.I):
            raise ValueError('拒绝含 DTD/实体的 OlyVIA 标注')
        root = ET.fromstring(xml)
        objects = root.findall('./Holder/PropertySet/Property[@Key="measure:ObjectList"]/Component/PropertySet')
        if len(objects) + len(rois) > 500:
            raise ValueError('OlyVIA 标注超过 500 项')
        for obj in objects:
            try:
                def prop(key):
                    node = obj.find(f'./Property[@Key="measure:{key}"]')
                    if node is None or len(node) != 1:
                        raise ValueError('标注属性不完整：' + key)
                    return node[0].text or ''
                if prop('ShapeClass') not in ('xv.freepoly.meas','xv.polygon.meas'):
                    raise ValueError('暂只支持 OlyVIA 多边形测量标注')
                if prop('ObjectKeyFrameDimension') != '-1':
                    raise ValueError('暂不支持带关键帧维度的测量标注')
                identity = prop('ObjectCreationID')
                identity = f'{chain[2][1]}:{identity}'
                if identity in identities:
                    raise ValueError('测量对象身份重复')
                identities.add(identity)
                native_name=prop('ObjectName')
                marker=SYNC_MARKER.search(native_name)
                exchanged=marker[1] if marker else ''
                name = native_name[:marker.start()] if marker else native_name
                name = name or 'OlyVIA ROI ' + identity.split(':')[-1]
                group,note,label,export_count='', 'OlyVIA 历史保护区；保留原顶点，防重叠使用保守外接框。',name[:120],0
                if exchanged:
                    saved=bridge.get(exchanged)
                    if saved:
                        old=ROI(**saved['roi'])
                        group,note,export_count=old.group,old.note,old.export_count
                        label=old.label if name==saved['caption'] else name[:120]
                    else:
                        issues.append('BioSlide 返回标记缺少同步配套记录，组别和备注未恢复：'+exchanged[:8])
                vertices = obj.findall('./Property[@Key="measure:ShapePoints"]/Component/CdVec2')
                if not 3 <= len(vertices) <= 4096:
                    raise ValueError('不支持的顶点数量')
                points = []
                for vertex in vertices:
                    pair = [float(n.text) for n in vertex.findall('double')]
                    if len(pair) != 2 or not all(math.isfinite(v) for v in pair):
                        raise ValueError('无效测量顶点')
                    points.append(tuple((pair[i] * meta['doc_scale'][i] + meta['doc_origin'][i] - meta['origin'][i]) / meta['scale'][i] for i in (0, 1)))
                xs, ys = zip(*points)
                x0, y0, x1, y1 = math.floor(min(xs)), math.floor(min(ys)), math.ceil(max(xs)), math.ceil(max(ys))
                token = json.dumps([identity, points, native_name if marker else name], ensure_ascii=False, allow_nan=False)
                digest = hashlib.sha256(token.encode()).hexdigest()
                roi = ROI((x0+x1)/2, (y0+y1)/2, x1-x0, y1-y0,
                          uid=digest[:32], label=label, group=group, legacy_name=name,
                          legacy_kind='OlyVIA polygon', legacy_points=tuple(points),
                          legacy_source=f'OlyVIA:{stack[1][1]}:{identity}:{digest}',
                          note=note, exchange_uid=exchanged, export_count=export_count)
                if not fits(roi, reader.info):
                    raise ValueError('OlyVIA 坐标超出当前组织层边界')
                rois.append(roi)
            except (ValueError, TypeError, OverflowError) as exc:
                issues.append(str(exc))
    return rois, issues


def display_styles(path, reader, metadata=None):
    """Saved windows, gamma and linear LUT endpoints; never edit native pixels."""
    meta = metadata or load(path, reader)
    styles = default_styles(reader.info.channels, reader.info.dtype)
    result = []
    for index, style in enumerate(styles):
        prefix = meta['stack'] + ((2007, 0), (2008, index))
        limits = meta['values'].get(prefix + ((2003, None),))
        gamma = meta['values'].get(prefix + ((2005, None),), (1.,))
        if not limits or len(limits) != 2 or len(gamma) != 1:
            return None
        color = style.color
        for chain, _, start, end, typ, _ in meta['records']:
            if chain == prefix + ((2004, None), (268435458, None)) and typ in (269, 270) and end-start == 768:
                lut = meta['raw'][start:end]
                endpoint = tuple(lut[-3:])
                # Do not flatten a nonlinear/custom LUT into a misleading color.
                if any(abs(lut[i*3+j] - round(endpoint[j]*i/255)) > 1 for i in range(256) for j in range(3)):
                    return None
                color = endpoint if typ == 269 else endpoint[::-1]
        result.append(replace(style, low=limits[0], high=limits[1], gamma=gamma[0], color=color))
    return tuple(result)


def pixel_identity(path, reader, metadata=None):
    """Calibrated scene plus companion-file stats; excludes mutable VSI annotations."""
    meta = metadata or load(path, reader)
    path = Path(path).resolve()
    files = []
    for raw in getattr(reader, 'used_files', ()):
        q = Path(raw).resolve()
        if q == path:
            continue
        if q.is_symlink() or not q.is_relative_to(path.parent):
            raise ValueError('VSI 配套文件不在原项目内')
        stat = q.stat()
        files.append((str(q), stat.st_size, stat.st_mtime_ns))
    if not files:
        raise ValueError('无法确认 VSI 配套像素文件身份')
    lv = reader.info.levels[0]
    return json.loads(json.dumps(dict(files=sorted(set(files)), stack=meta['stack'],
        origin=meta['origin'], scale=meta['scale'], doc_origin=meta['doc_origin'], doc_scale=meta['doc_scale'],
        size=[lv.width, lv.height], dtype=reader.info.dtype, channels=reader.info.channels,
        series=getattr(reader, 'series', None), z=getattr(reader, 'z', None), t=getattr(reader, 't', None))))


def snapshot_key(path, reader):
    token = json.dumps([str(Path(path).resolve()), getattr(reader, 'series', None),
                        getattr(reader, 'z', None), getattr(reader, 't', None)])
    return 'olyvia_snapshots/' + hashlib.sha256(token.encode()).hexdigest()


def recover(snapshot, identity, info):
    if snapshot.get('identity') != identity:
        raise ValueError('像素配套文件或坐标校准变化，禁止复用旧 ROI')
    rois = [ROI(**row) for row in snapshot['rois']]
    if len(rois) > 500 or len({r.uid for r in rois}) != len(rois) or not all(fits(r, info) for r in rois):
        raise ValueError('旧 ROI 快照几何无效')
    return rois
