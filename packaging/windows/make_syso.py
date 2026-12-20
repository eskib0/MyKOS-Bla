#!/usr/bin/env python3
"""
Generador COFF x86_64 (.syso) en Python puro para incrustar icono (.ico) y
manifiesto de Windows (asInvoker + PerMonitorV2 DPI) en binarios Go (GOOS=windows GOARCH=amd64).
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

MANIFEST_XML = b"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="3.0.0.0" processorArchitecture="amd64" name="MyKOS.MyKOSBla" type="win32"/>
  <description>MyKOS-Bla - Asistente de Voz 100% Local</description>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
    </windowsSettings>
  </application>
</assembly>
"""


def _align4(b: bytes) -> bytes:
    rem = len(b) % 4
    return b + (b"\x00" * (4 - rem) if rem else b"")


def parse_ico(ico_bytes: bytes) -> tuple[list[bytes], bytes]:
    reserved, ico_type, count = struct.unpack_from("<HHH", ico_bytes, 0)
    if reserved != 0 or ico_type != 1 or count == 0:
        raise ValueError("Archivo .ico inválido")
    frames: list[bytes] = []
    grp_entries: list[bytes] = []
    for i in range(count):
        off = 6 + i * 16
        w, h, color_count, res, planes, bit_count, size, img_off = struct.unpack_from("<BBBBHHII", ico_bytes, off)
        frames.append(ico_bytes[img_off : img_off + size])
        # GRPICONDIRENTRY usa H (uint16) para el ID del recurso RT_ICON (1..count)
        grp_entries.append(struct.pack("<BBBBHHIH", w, h, color_count, res, planes or 1, bit_count or 32, size, i + 1))
    grp_icon = struct.pack("<HHH", 0, 1, count) + b"".join(grp_entries)
    return frames, grp_icon


def build_rsrc_syso(ico_path: Path, out_syso: Path) -> None:
    frames, grp_icon = parse_ico(ico_path.read_bytes())

    # Lista ordenada por tipo de recurso (ID ascendente: 3=RT_ICON, 14=RT_GROUP_ICON, 24=RT_MANIFEST)
    # Cada elemento: (type_id, name_id, lang_id, raw_bytes)
    items: list[tuple[int, int, int, bytes]] = []
    for idx, frame in enumerate(frames, 1):
        items.append((3, idx, 0x0409, frame))
    items.append((14, 1, 0x0409, grp_icon))
    items.append((24, 1, 0x0409, MANIFEST_XML))

    # Agrupar por type_id
    by_type: dict[int, list[tuple[int, int, bytes]]] = {}
    for t_id, n_id, l_id, payload in items:
        by_type.setdefault(t_id, []).append((n_id, l_id, payload))
    type_ids = sorted(by_type.keys())

    # Calcular tamaños de los directorios de recursos
    # Nivel 1: 1 directorio raíz con len(type_ids) entradas
    lvl1_size = 16 + 8 * len(type_ids)
    # Nivel 2: un directorio por cada type_id
    lvl2_offsets: dict[int, int] = {}
    cur = lvl1_size
    for t_id in type_ids:
        lvl2_offsets[t_id] = cur
        cur += 16 + 8 * len(by_type[t_id])
    # Nivel 3: un directorio (1 idioma) por cada item
    lvl3_offsets: list[int] = []
    for t_id in type_ids:
        for _ in by_type[t_id]:
            lvl3_offsets.append(cur)
            cur += 16 + 8
    # IMAGE_RESOURCE_DATA_ENTRY (16 bytes cada uno)
    data_entry_base = cur
    total_items = len(items)
    raw_data_base = data_entry_base + 16 * total_items

    # Construir bloques de datos alineados a 4 bytes y registrar sus offsets
    data_blobs = bytearray()
    item_data_info: list[tuple[int, int]] = []  # (offset_in_rsrc, exact_size)
    for t_id in type_ids:
        for _, _, payload in by_type[t_id]:
            d_off = raw_data_base + len(data_blobs)
            item_data_info.append((d_off, len(payload)))
            data_blobs.extend(_align4(payload))

    # Construir árbol de directorios
    rsrc = bytearray()
    # Nivel 1
    rsrc.extend(struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(type_ids)))
    for t_id in type_ids:
        rsrc.extend(struct.pack("<II", t_id, 0x80000000 | lvl2_offsets[t_id]))

    # Nivel 2
    flat_idx = 0
    for t_id in type_ids:
        entries = by_type[t_id]
        rsrc.extend(struct.pack("<IIHHHH", 0, 0, 0, 0, 0, len(entries)))
        for n_id, _, _ in entries:
            rsrc.extend(struct.pack("<II", n_id, 0x80000000 | lvl3_offsets[flat_idx]))
            flat_idx += 1

    # Nivel 3
    flat_idx = 0
    for t_id in type_ids:
        for _, l_id, _ in by_type[t_id]:
            de_off = data_entry_base + 16 * flat_idx
            rsrc.extend(struct.pack("<IIHHHH", 0, 0, 0, 0, 0, 1))
            rsrc.extend(struct.pack("<II", l_id, de_off))
            flat_idx += 1

    # Data entries + relocalizaciones COFF (IMAGE_REL_AMD64_ADDR32NB = 0x0003 sobre el campo OffsetToData)
    relocs = bytearray()
    for idx, (d_off, d_size) in enumerate(item_data_info):
        rva_field_off = data_entry_base + 16 * idx
        rsrc.extend(struct.pack("<IIII", d_off, d_size, 0, 0))
        # IMAGE_RELOCATION: VirtualAddress (4), SymbolTableIndex (4 -> 0 = .rsrc), Type (2 -> 3 = ADDR32NB)
        relocs.extend(struct.pack("<IIH", rva_field_off, 0, 0x0003))

    rsrc.extend(data_blobs)

    # Cabecera COFF x86_64 (Machine = 0x8664, 1 sección: .rsrc)
    num_relocs = len(item_data_info)
    coff_hdr_size = 20
    sect_hdr_size = 40
    raw_ptr = coff_hdr_size + sect_hdr_size
    reloc_ptr = raw_ptr + len(rsrc)
    symtab_ptr = reloc_ptr + len(relocs)

    # Símbolo 0: ".rsrc" (SectionNumber=1, Type=0, StorageClass=3 IMAGE_SYM_CLASS_STATIC, Aux=0)
    sym_entry = struct.pack("<8sIhHBB", b".rsrc\x00\x00\x00", 0, 1, 0, 3, 0)
    str_table = struct.pack("<I", 4)  # tabla de strings vacía (longitud = 4)

    # IMAGE_SCN_CNT_INITIALIZED_DATA (0x40) | IMAGE_SCN_MEM_READ (0x40000000)
    characteristics = 0x40000040
    coff_hdr = struct.pack("<HHIIIHH", 0x8664, 1, 0, symtab_ptr, 1, 0, 0)
    sect_hdr = struct.pack(
        "<8sIIIIIIHHI",
        b".rsrc\x00\x00\x00",
        0,
        0,
        len(rsrc),
        raw_ptr,
        reloc_ptr,
        0,
        num_relocs,
        0,
        characteristics,
    )

    out_syso.parent.mkdir(parents=True, exist_ok=True)
    out_syso.write_bytes(coff_hdr + sect_hdr + bytes(rsrc) + bytes(relocs) + sym_entry + str_table)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Uso: make_syso.py <input.ico> <output.syso>", file=sys.stderr)
        sys.exit(1)
    build_rsrc_syso(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"✅ Generado recurso PE Windows: {sys.argv[2]}")
