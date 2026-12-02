// Tynys: минимальное чтение DICOM (КТ) в браузере. Только несжатые синтаксисы Little Endian.
// Файлы никуда не отправляются: всё считается здесь. Работает и в Node (для тестов).
(function (root) {
  const IMPLICIT = '1.2.840.10008.1.2';
  const EXPLICIT = '1.2.840.10008.1.2.1';
  const LONG_VR = new Set(['OB', 'OD', 'OF', 'OL', 'OV', 'OW', 'SQ', 'SV', 'UC', 'UN', 'UR', 'UT', 'UV']);
  const UNDEF = 0xffffffff;
  // нужные теги: group<<16 | element
  const T = {
    TS: 0x00020010, MODALITY: 0x00080060, SERIES_DESC: 0x0008103e, THICK: 0x00180050,
    SERIES_UID: 0x0020000e, INSTANCE: 0x00200013, IPP: 0x00200032, IOP: 0x00200037,
    SPP: 0x00280002, PHOTO: 0x00280004, FRAMES: 0x00280008, ROWS: 0x00280010, COLS: 0x00280011, SPACING: 0x00280030,
    BITS: 0x00280100, PIXREP: 0x00280103, INTERCEPT: 0x00281052, SLOPE: 0x00281053, PIXELS: 0x7fe00010,
  };
  const WANT = new Set(Object.values(T));

  class DicomError extends Error {}

  function str(bytes, off, len) {
    let s = '';
    for (let i = 0; i < len; i++) { const c = bytes[off + i]; if (c) s += String.fromCharCode(c); }
    return s.trim();
  }

  // Пропустить последовательность неопределённой длины (items до FFFE,E0DD).
  function skipUndefinedSeq(dv, pos, explicit) {
    while (pos + 8 <= dv.byteLength) {
      const tag = ((dv.getUint16(pos, true) << 16) | dv.getUint16(pos + 2, true)) >>> 0;
      const len = dv.getUint32(pos + 4, true);
      pos += 8;
      if (tag === 0xfffee0dd) return pos; // конец последовательности
      if (tag !== 0xfffee000) throw new DicomError('Повреждённая последовательность в файле');
      if (len === UNDEF) pos = walk(dv, pos, dv.byteLength, explicit, null, true);
      else pos += len;
    }
    throw new DicomError('Файл обрывается внутри последовательности');
  }

  // Пройти набор элементов; нужные теги складывать в out. inItem: остановиться на FFFE,E00D.
  function walk(dv, pos, end, explicit, out, inItem) {
    const bytes = new Uint8Array(dv.buffer, dv.byteOffset, dv.byteLength);
    while (pos + 8 <= end) {
      const group = dv.getUint16(pos, true);
      const tag = ((group << 16) | dv.getUint16(pos + 2, true)) >>> 0;
      if (tag === 0xfffee00d) return pos + 8; // конец item
      let vr = '', len, hdr;
      if (explicit && group !== 0xfffe) {
        vr = String.fromCharCode(bytes[pos + 4], bytes[pos + 5]);
        if (LONG_VR.has(vr)) { len = dv.getUint32(pos + 8, true); hdr = 12; }
        else { len = dv.getUint16(pos + 6, true); hdr = 8; }
      } else { len = dv.getUint32(pos + 4, true); hdr = 8; }
      pos += hdr;
      if (len === UNDEF) {
        if (tag === T.PIXELS) throw new DicomError('Сжатые изображения (JPEG и т.п.) пока не поддерживаются');
        pos = skipUndefinedSeq(dv, pos, explicit);
        continue;
      }
      if (pos + len > end) {
        if (tag === T.PIXELS) throw new DicomError('Файл обрезан: не хватает пиксельных данных');
        throw new DicomError('Файл обрезан или повреждён');
      }
      if (out && WANT.has(tag)) out[tag] = { off: pos, len, vr };
      pos += len;
    }
    if (inItem) throw new DicomError('Файл обрывается внутри item');
    return pos;
  }

  function parse(buffer) {
    const dv = new DataView(buffer);
    const bytes = new Uint8Array(buffer);
    let pos = 0, explicit = false, ts = IMPLICIT;
    const out = {};
    if (buffer.byteLength > 132 && str(bytes, 128, 4) === 'DICM') {
      pos = 132;
      // мета-заголовок (группа 0002) всегда Explicit VR Little Endian
      let metaEnd = pos;
      while (metaEnd + 8 <= buffer.byteLength && dv.getUint16(metaEnd, true) === 0x0002) {
        const vr = String.fromCharCode(bytes[metaEnd + 4], bytes[metaEnd + 5]);
        metaEnd += LONG_VR.has(vr) ? 12 + dv.getUint32(metaEnd + 8, true) : 8 + dv.getUint16(metaEnd + 6, true);
      }
      walk(dv, pos, metaEnd, true, out, false);
      ts = out[T.TS] ? str(bytes, out[T.TS].off, out[T.TS].len).replace(/\0/g, '') : IMPLICIT;
      pos = metaEnd;
      if (ts === EXPLICIT) explicit = true;
      else if (ts !== IMPLICIT) throw new DicomError(`Формат файла не поддерживается (${ts}). Нужны несжатые DICOM.`);
    } else if (buffer.byteLength < 8 || dv.getUint16(0, true) !== 0x0008) {
      throw new DicomError('Это не файл DICOM');
    }
    walk(dv, pos, buffer.byteLength, explicit, out, false);

    const s = (t) => (out[t] ? str(bytes, out[t].off, out[t].len) : '');
    const u16 = (t) => (out[t] ? dv.getUint16(out[t].off, true) : NaN);
    const nums = (t) => s(t).split('\\').filter(Boolean).map(Number);
    const rows = u16(T.ROWS), cols = u16(T.COLS);
    if (!out[T.PIXELS] || !rows || !cols) throw new DicomError('В файле нет изображения');
    const bits = u16(T.BITS) || 16;
    const spp = out[T.SPP] ? u16(T.SPP) : 1;
    const frames = Number(s(T.FRAMES) || 1);
    if (spp !== 1) throw new DicomError('Цветные изображения не поддерживаются (нужна КТ)');
    if (frames > 1) throw new DicomError('Многокадровые файлы пока не поддерживаются');
    if (bits !== 16 && bits !== 8) throw new DicomError(`Неподдерживаемая разрядность: ${bits} бит`);
    const n = rows * cols;
    const px = out[T.PIXELS];
    if (px.len < n * (bits / 8)) throw new DicomError('Пиксельных данных меньше, чем нужно');
    const signed = u16(T.PIXREP) === 1;
    const slope = Number(s(T.SLOPE) || 1) || 1;
    const intercept = Number(s(T.INTERCEPT) || 0) || 0;
    // единицы Хаунсфилда (для КТ), копия без привязки к исходному буферу
    const hu = new Int16Array(n);
    for (let i = 0; i < n; i++) {
      let v;
      if (bits === 16) v = signed ? dv.getInt16(px.off + i * 2, true) : dv.getUint16(px.off + i * 2, true);
      else v = signed ? dv.getInt8(px.off + i) : dv.getUint8(px.off + i);
      const h = Math.round(v * slope + intercept);
      hu[i] = h < -32768 ? -32768 : h > 32767 ? 32767 : h;
    }
    const spacing = nums(T.SPACING);
    return {
      rows, cols, hu,
      seriesUid: s(T.SERIES_UID) || 'без-идентификатора',
      seriesDesc: s(T.SERIES_DESC),
      modality: s(T.MODALITY),
      instance: Number(s(T.INSTANCE)) || 0,
      ipp: nums(T.IPP).length === 3 ? nums(T.IPP) : null,
      iop: nums(T.IOP).length === 6 ? nums(T.IOP) : null,
      rowSpacing: spacing[0] || 1, colSpacing: spacing[1] || spacing[0] || 1,
      thickness: Number(s(T.THICK)) || 0,
    };
  }

  // Собрать объём из разобранных срезов: самая большая серия, сортировка вдоль нормали.
  function buildVolume(slices) {
    if (!slices.length) throw new DicomError('Нет срезов');
    const bySeries = new Map();
    for (const sl of slices) {
      const k = `${sl.seriesUid}|${sl.rows}x${sl.cols}`;
      if (!bySeries.has(k)) bySeries.set(k, []);
      bySeries.get(k).push(sl);
    }
    const series = [...bySeries.values()].sort((a, b) => b.length - a.length);
    let list = series[0];
    const first = list[0];
    let normal = null;
    if (first.iop) {
      const [a, b, c, d, e, f] = first.iop;
      normal = [b * f - c * e, c * d - a * f, a * e - b * d];
    }
    const pos = (sl) => (normal && sl.ipp ? sl.ipp[0] * normal[0] + sl.ipp[1] * normal[1] + sl.ipp[2] * normal[2] : sl.instance);
    list = list.slice().sort((x, y) => pos(x) - pos(y));
    // убрать дубликаты положения
    list = list.filter((sl, i) => i === 0 || Math.abs(pos(sl) - pos(list[i - 1])) > 1e-4);
    let sliceSpacing = first.thickness || 1;
    if (list.length > 1 && normal && list[0].ipp) {
      const d = [];
      for (let i = 1; i < list.length; i++) d.push(pos(list[i]) - pos(list[i - 1]));
      d.sort((x, y) => x - y);
      sliceSpacing = d[Math.floor(d.length / 2)] || sliceSpacing;
    }
    const { rows, cols } = first;
    const nz = list.length;
    const data = new Int16Array(rows * cols * nz);
    list.forEach((sl, z) => data.set(sl.hu, z * rows * cols));
    return {
      data, nx: cols, ny: rows, nz,
      sx: first.colSpacing, sy: first.rowSpacing, sz: Math.abs(sliceSpacing),
      modality: first.modality, seriesDesc: first.seriesDesc,
      seriesCount: series.length, skipped: slices.length - nz,
    };
  }

  const api = { parse, buildVolume, DicomError };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.TynysDicom = api;
})(typeof self !== 'undefined' ? self : this);
