"""Чтение DICOM в браузере (app/web/dicom.js): проверка на синтетических файлах.

Файлы пишутся здесь же вручную (без pydicom), пациентов нет. Нужен Node.js, иначе тест пропускается.
"""
import json
import random
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / 'web'
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(NODE is None, reason='нужен node')

ROWS, COLS, NZ = 6, 5, 4
LONG = {'OB', 'OW', 'SQ', 'UN', 'UT'}


def el(group, elem, vr, value, explicit):
    if isinstance(value, str):
        value = value.encode()
        if len(value) % 2:
            value += b'\0' if vr == 'UI' else b' '
    tag = struct.pack('<HH', group, elem)
    if not explicit:
        return tag + struct.pack('<I', len(value)) + value
    if vr in LONG:
        return tag + vr.encode() + b'\0\0' + struct.pack('<I', len(value)) + value
    return tag + vr.encode() + struct.pack('<H', len(value)) + value


def seq_undefined(explicit):
    """Последовательность неопределённой длины с одним item неопределённой длины: читатель должен её пропустить."""
    inner = el(0x0008, 0x0100, 'SH', 'X1', explicit) + struct.pack('<HHI', 0xFFFE, 0xE00D, 0)
    item = struct.pack('<HHI', 0xFFFE, 0xE000, 0xFFFFFFFF) + inner
    end = struct.pack('<HHI', 0xFFFE, 0xE0DD, 0)
    head = struct.pack('<HH', 0x0008, 0x1115) + ((b'SQ\0\0' + struct.pack('<I', 0xFFFFFFFF)) if explicit else struct.pack('<I', 0xFFFFFFFF))
    return head + item + end


def make_file(z, explicit, uid='1.2.3.4', slope=1, intercept=-1024):
    ts = '1.2.840.10008.1.2.1' if explicit else '1.2.840.10008.1.2'
    meta_body = el(0x0002, 0x0010, 'UI', ts, True)
    meta = el(0x0002, 0x0000, 'UL', struct.pack('<I', len(meta_body)), True) + meta_body
    px = [(z * 100 + r * 10 + c) for r in range(ROWS) for c in range(COLS)]  # хранимое значение
    ds = b''.join([
        el(0x0008, 0x0060, 'CS', 'CT', explicit),
        seq_undefined(explicit),
        el(0x0010, 0x0010, 'PN', 'Synthetic^Phantom', explicit),
        el(0x0018, 0x0050, 'DS', '2.5', explicit),
        el(0x0020, 0x000E, 'UI', uid, explicit),
        el(0x0020, 0x0013, 'IS', str(NZ - z), explicit),  # номер экземпляра в обратном порядке: сортировать надо по позиции
        el(0x0020, 0x0032, 'DS', f'-10\\-20\\{z * 2.5 - 50}', explicit),
        el(0x0020, 0x0037, 'DS', '1\\0\\0\\0\\1\\0', explicit),
        el(0x0028, 0x0002, 'US', struct.pack('<H', 1), explicit),
        el(0x0028, 0x0010, 'US', struct.pack('<H', ROWS), explicit),
        el(0x0028, 0x0011, 'US', struct.pack('<H', COLS), explicit),
        el(0x0028, 0x0030, 'DS', '0.7\\0.8', explicit),
        el(0x0028, 0x0100, 'US', struct.pack('<H', 16), explicit),
        el(0x0028, 0x0103, 'US', struct.pack('<H', 0), explicit),
        el(0x0028, 0x1052, 'DS', str(intercept), explicit),
        el(0x0028, 0x1053, 'DS', str(slope), explicit),
        el(0x7FE0, 0x0010, 'OW', struct.pack(f'<{len(px)}H', *px), explicit),
    ])
    return b'\0' * 128 + b'DICM' + meta + ds


RUNNER = r"""
const fs = require('fs');
const D = require(process.argv[2]);
const files = JSON.parse(process.argv[3]);
const out = { slices: [], errors: [] };
for (const f of files) {
  const b = fs.readFileSync(f);
  try { out.slices.push(D.parse(b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength))); }
  catch (e) { out.errors.push(e.message); }
}
if (out.slices.length) {
  const v = D.buildVolume(out.slices);
  out.vol = { nx: v.nx, ny: v.ny, nz: v.nz, sx: v.sx, sy: v.sy, sz: v.sz, seriesCount: v.seriesCount, data: Array.from(v.data) };
}
out.slices = out.slices.length;
console.log(JSON.stringify(out));
"""


def run(paths, tmp_path):
    script = tmp_path / 'run.js'
    script.write_text(RUNNER)
    r = subprocess.run([NODE, str(script), str(WEB / 'dicom.js'), json.dumps([str(p) for p in paths])], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.parametrize('explicit', [True, False])
def test_volume_sorted_and_in_hu(tmp_path, explicit):
    zs = list(range(NZ))
    random.Random(1).shuffle(zs)
    paths = []
    for z in zs:
        p = tmp_path / f'f{z}.dcm'
        p.write_bytes(make_file(z, explicit))
        paths.append(p)
    out = run(paths, tmp_path)
    assert out['errors'] == []
    v = out['vol']
    assert (v['nx'], v['ny'], v['nz']) == (COLS, ROWS, NZ)
    assert v['sx'] == pytest.approx(0.8) and v['sy'] == pytest.approx(0.7) and v['sz'] == pytest.approx(2.5)
    for z in range(NZ):
        for r in range(ROWS):
            for c in range(COLS):
                assert v['data'][z * ROWS * COLS + r * COLS + c] == z * 100 + r * 10 + c - 1024


def test_rejects_compressed_and_garbage(tmp_path):
    good = make_file(0, True)
    comp = good.replace(b'1.2.840.10008.1.2.1\0', b'1.2.840.10008.1.2.5\0')  # RLE Lossless, та же длина 20 байт
    (tmp_path / 'c.dcm').write_bytes(comp)
    (tmp_path / 'g.dcm').write_bytes(b'not a dicom file at all' * 20)
    (tmp_path / 't.dcm').write_bytes(good[:-20])  # обрезанный
    out = run([tmp_path / 'c.dcm', tmp_path / 'g.dcm', tmp_path / 't.dcm'], tmp_path)
    assert out['slices'] == 0
    assert 'не поддерживается' in out['errors'][0]
    assert 'не файл DICOM' in out['errors'][1]
    assert 'обрезан' in out['errors'][2]


def test_largest_series_wins(tmp_path):
    paths = []
    for z in range(NZ):
        p = tmp_path / f'a{z}.dcm'
        p.write_bytes(make_file(z, True, uid='1.1'))
        paths.append(p)
    p = tmp_path / 'b.dcm'
    p.write_bytes(make_file(0, True, uid='2.2'))
    paths.append(p)
    v = run(paths, tmp_path)['vol']
    assert v['nz'] == NZ and v['seriesCount'] == 2
