#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OMSI 12TM / O3D 顶点加扰（俗称“加密”）解密与 OBJ 导出工具（12TM 分支）。

专用于 1_Yutong_C12_Pro 等使用 `.12tm` 扩展名的 O3D v7 模型：
  * 非零 32 位加密 key（每个文件不同，如 0x2856201D）
  * 变换矩阵 0x79 排在顶点块之前的非标准区块顺序
  * 顶点/三角形/材质/骨骼任意顺序，flags & 1 长三角形、flags & 2 替代种子
也继续兼容普通 O3D v1-v7 文件。
核心算法用纯 Python 标准库实现，不依赖 Blender 或其他第三方程序。

用法示例：
    python o3d_decrypt.py fPgpmrhOhwwRhbzW.12tm -o fPgpmrhOhwwRhbzW.decrypted.o3d
    python o3d_decrypt.py "E:\\...\\1_Yutong_C12_Pro\\Model" -r --out-dir decrypted
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import struct
import sys
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

TOOL_NAME = "OMSI 12TM Decryptor"
TOOL_VERSION = "1.2.0-12tm"

# 本分支处理 .12tm，同时兼容普通 .o3d（输出统一为明文 .o3d）
MODEL_SUFFIXES = (".12tm", ".o3d")

O3D_MAGIC = b"\x84\x19"
KEY_NONE = 0xFFFFFFFF
VERTEX_TAG = 0x17
TRIANGLE_TAG = 0x49
MATERIAL_TAG = 0x26
BONE_TAG = 0x54
TRANSFORM_TAG = 0x79

# 原版 OMSI 加载器使用的常量
VERTEX_MODULUS = 65000          # 0xFDE8
STATE_MODULUS = 8000            # 0x1F40
KEY_ZERO_ALT_SEED = 0x130       # 304
ALT_SEED_DELTA = 0x17D          # 381
VERTEX_SIZE = 32                # 8 x float32: x y z nx ny nz u v


class O3DError(Exception):
    """无法解析或不是受支持的 O3D 文件。"""


class OutputExistsError(O3DError):
    """目标文件已存在，且没有指定覆盖。"""


# ---------------------------------------------------------------------------
# 基础解析
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class O3DHeader:
    version: int
    flags: int
    key: int
    extended: bool

    @property
    def long_headers(self) -> bool:
        return self.extended

    @property
    def long_triangle_indices(self) -> bool:
        return bool(self.extended and (self.flags & 1))

    @property
    def alt_encryption_seed(self) -> bool:
        return bool(self.extended and (self.flags & 2))

    @property
    def scrambled(self) -> bool:
        # v4+ 只要 key 不是 0xFFFFFFFF，顶点区就是加扰数据。
        return bool(self.extended and self.key != KEY_NONE)

    @property
    def key_zero(self) -> bool:
        return bool(self.extended and self.key == 0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "flags": self.flags,
            "flag_bits": {
                "long_triangle_indices": bool(self.flags & 1),
                "alt_encryption_seed": bool(self.flags & 2),
            },
            "key": f"0x{self.key:08X}",
            "extended_header": self.extended,
            "scrambled": self.scrambled,
        }


@dataclass(frozen=True)
class VertexBlock:
    tag_offset: int
    data_offset: int
    count: int
    end_offset: int


@dataclass
class DecryptResult:
    output: bytes
    data: bytes                         # 指向 output 的别名，便于调用
    status: str                         # decrypted / already_clear / legacy_plain
    changed: bool
    header_before: O3DHeader
    header_after: O3DHeader
    vertex_count: int
    vertex_data_offset: int
    info_before: Dict[str, Any]
    info_after: Dict[str, Any]
    stats: Dict[str, Any]


def parse_header(data: bytes) -> O3DHeader:
    if len(data) < 3:
        raise O3DError("文件过短，不是有效的 O3D 文件")
    if data[:2] != O3D_MAGIC:
        raise O3DError(
            "不是 OMSI O3D 文件（文件头应为 84 19，实际为 "
            f"{data[:2].hex(' ').upper() or '空'}）"
        )
    version = data[2]
    if version <= 3:
        # v1-v3 没有扩展头，也没有顶点加扰。
        return O3DHeader(version=version, flags=0, key=KEY_NONE, extended=False)
    if version > 7:
        raise O3DError(f"暂不支持 O3D 版本 {version}（本工具支持 v1-v7）")
    if len(data) < 8:
        raise O3DError("O3D 扩展头不完整")
    flags = data[3]
    key = struct.unpack_from("<I", data, 4)[0]
    return O3DHeader(version=version, flags=flags, key=key, extended=True)


def _decode_name(raw: bytes) -> str:
    raw = raw.split(b"\x00", 1)[0]
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1", errors="replace")


def _parse_materials(data: bytes, offset: int) -> Tuple[List[Dict[str, Any]], Optional[int]]:
    """解析 0x26 材质块。材质名前的长度字节不含结尾 NUL。"""
    if offset + 3 > len(data) or data[offset] != MATERIAL_TAG:
        return [], None
    count = struct.unpack_from("<H", data, offset + 1)[0]
    start = offset + 3

    # 绝大多数文件：长度字节就是字符串字节数（不加 NUL）。
    # 少数旧工具可能把 NUL 计进长度，这里用额外 0/1 字节各试一次。
    for extra_nul in (0, 1):
        pos = start
        materials: List[Dict[str, Any]] = []
        ok = True
        for _ in range(count):
            if pos + 45 > len(data):
                ok = False
                break
            vals = struct.unpack_from("<11fB", data, pos)
            pos += 45
            name_len = vals[11] + extra_nul
            if pos + name_len > len(data):
                ok = False
                break
            name = _decode_name(data[pos:pos + name_len])
            pos += name_len
            materials.append({
                "diffuse": list(vals[0:4]),
                "specular": list(vals[4:7]),
                "emission": list(vals[7:10]),
                "specular_power": vals[10],
                "texture": name,
            })
        if not ok:
            continue
        # 后面应当是骨骼 0x54、变换 0x79、下一段或文件结尾。
        if pos == len(data) or data[pos] in (BONE_TAG, TRANSFORM_TAG, MATERIAL_TAG):
            return materials, pos
        # 某些文件可能在材质后直接结束；未知尾部也接受，但不把它当错误。
        if extra_nul == 0 and pos <= len(data):
            return materials, pos
    return [], None


def _parse_bones(data: bytes, offset: int, header: O3DHeader) -> Tuple[int, Optional[int]]:
    """解析 0x54 骨骼块。骨骼列表的条目数在 v4+ 仍是 u16。"""
    if offset + 3 > len(data) or data[offset] != BONE_TAG:
        return 0, None
    count = struct.unpack_from("<H", data, offset + 1)[0]
    pos = offset + 3
    weight_size = 8 if header.long_triangle_indices else 6
    for _ in range(count):
        if pos >= len(data):
            return 0, None
        name_len = data[pos]
        pos += 1
        if pos + name_len + 2 > len(data):
            return 0, None
        pos += name_len
        n_weights = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        if pos + n_weights * weight_size > len(data):
            return 0, None
        pos += n_weights * weight_size
    return count, pos


def _parse_sections(data: bytes, header: O3DHeader) -> Dict[str, Any]:
    """按任意顺序遍历全部 O3D 区块（12TM 的 0x79 变换块就在顶点块之前）。"""
    pos = 8 if header.extended else 3
    if pos > len(data):
        raise O3DError("O3D 区块开始位置超出文件末尾")
    vertex_blocks: List[VertexBlock] = []
    triangle_count: Optional[int] = None
    triangle_data_offset: Optional[int] = None
    materials: List[Dict[str, Any]] = []
    material_data_offset: Optional[int] = None
    bone_count = 0
    transform_offset: Optional[int] = None
    sections: List[Dict[str, int]] = []

    while pos < len(data):
        tag_offset = pos
        tag = data[pos]
        pos += 1

        if tag == VERTEX_TAG:
            if header.long_headers:
                if pos + 4 > len(data):
                    raise O3DError(f"顶点数量字段不完整（偏移 0x{tag_offset:X}）")
                count = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            else:
                if pos + 2 > len(data):
                    raise O3DError(f"顶点数量字段不完整（偏移 0x{tag_offset:X}）")
                count = struct.unpack_from("<H", data, pos)[0]
                pos += 2
            data_offset = pos
            end_offset = data_offset + count * VERTEX_SIZE
            if end_offset > len(data):
                raise O3DError(
                    f"顶点区越界：声明 {count} 个顶点，区块位于偏移 0x{tag_offset:X}，"
                    f"需要到 0x{end_offset:X}，但文件只有 0x{len(data):X} 字节"
                )
            vertex_blocks.append(VertexBlock(tag_offset, data_offset, count, end_offset))
            pos = end_offset

        elif tag == TRIANGLE_TAG:
            if header.long_headers:
                if pos + 4 > len(data):
                    raise O3DError(f"三角形数量字段不完整（偏移 0x{tag_offset:X}）")
                count = struct.unpack_from("<I", data, pos)[0]
                pos += 4
            else:
                if pos + 2 > len(data):
                    raise O3DError(f"三角形数量字段不完整（偏移 0x{tag_offset:X}）")
                count = struct.unpack_from("<H", data, pos)[0]
                pos += 2
            triangle_count = count
            triangle_data_offset = pos
            stride = 14 if header.long_triangle_indices else 8
            end_offset = pos + count * stride
            if end_offset > len(data):
                raise O3DError(
                    f"三角形区越界：声明 {count} 个三角形，区块位于偏移 0x{tag_offset:X}，"
                    f"需要到 0x{end_offset:X}，但文件只有 0x{len(data):X} 字节"
                )
            pos = end_offset

        elif tag == MATERIAL_TAG:
            mats, end_pos = _parse_materials(data, tag_offset)
            if end_pos is None:
                raise O3DError(f"材质块解析失败（偏移 0x{tag_offset:X}）")
            materials = mats
            material_data_offset = tag_offset
            pos = end_pos

        elif tag == BONE_TAG:
            bones, end_pos = _parse_bones(data, tag_offset, header)
            if end_pos is None:
                raise O3DError(f"骨骼块解析失败（偏移 0x{tag_offset:X}）")
            bone_count += bones
            pos = end_pos

        elif tag == TRANSFORM_TAG:
            if pos + 64 > len(data):
                raise O3DError(f"变换矩阵不完整（偏移 0x{tag_offset:X}）")
            transform_offset = tag_offset
            pos += 64

        else:
            raise O3DError(f"未知区块标记 0x{tag:02X}（偏移 0x{tag_offset:X}）")

        sections.append({"tag": tag, "tag_offset": tag_offset, "end_offset": pos})

    if not vertex_blocks:
        raise O3DError("没有找到顶点数据块（0x17）")
    if len(vertex_blocks) > 1:
        raise O3DError("发现多个顶点数据块，本分支当前只支持单顶点块模型")
    if pos != len(data):
        raise O3DError("区块遍历未在文件末尾正常结束")
    return {
        "vertex_block": vertex_blocks[0],
        "sections": sections,
        "triangle_count": triangle_count,
        "triangle_data_offset": triangle_data_offset,
        "materials": materials,
        "material_data_offset": material_data_offset,
        "bone_count": bone_count,
        "transform_offset": transform_offset,
    }


def locate_vertex_block(data: bytes, header: O3DHeader) -> VertexBlock:
    """定位顶点块；不要求顶点块在文件开头（兼容 12TM 的变换块在前）。"""
    return _parse_sections(data, header)["vertex_block"]


def inspect_data(data: bytes) -> Tuple[O3DHeader, VertexBlock, Dict[str, Any]]:
    """读取头部、任意顺序的全部区块及三角形/材质统计。"""
    header = parse_header(data)
    parsed = _parse_sections(data, header)
    vb: VertexBlock = parsed["vertex_block"]
    info: Dict[str, Any] = {
        "file_size": len(data),
        "version": header.version,
        "flags": header.flags,
        "key": header.key,
        "extended_header": header.extended,
        "long_headers": header.long_headers,
        "long_triangle_indices": header.long_triangle_indices,
        "alt_encryption_seed": header.alt_encryption_seed,
        "scrambled": header.scrambled,
        "vertex_count": vb.count,
        "vertex_tag_offset": vb.tag_offset,
        "vertex_data_offset": vb.data_offset,
        "vertex_end_offset": vb.end_offset,
        "section_order": [f"0x{s['tag']:02X}" for s in parsed["sections"]],
        "section_order_hex": [s["tag"] for s in parsed["sections"]],
        "triangle_count": parsed["triangle_count"],
        "triangle_data_offset": parsed["triangle_data_offset"],
        "material_count": len(parsed["materials"]) if parsed["materials"] else None,
        "materials": parsed["materials"],
        "material_data_offset": parsed["material_data_offset"],
        "bone_count": parsed["bone_count"],
        "transform_offset": parsed["transform_offset"],
    }
    return header, vb, info


# ---------------------------------------------------------------------------
# 解密核心（复刻 OMSI 原版加载器 / openOMSI omsi-o3d 的行为）
# ---------------------------------------------------------------------------

def _f32(value: float) -> float:
    """按 IEEE-754 binary32 舍入（等价于 C 的 float 运算结果）。"""
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _next_b(raw_vertex: bytes) -> int:
    """计算下一顶点的 b 值；等价于原加载器对原始位置小数部分的乘积取整。

    注意：这里读取的是磁盘上未解扰的 x/y/z（即本函数总是接收 raw 顶点）。
    """
    x, y, z = struct.unpack_from("<3f", raw_vertex, 0)
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
        return 0
    try:
        fx = float(x) - math.trunc(float(x))
        fy = float(y) - math.trunc(float(y))
        fz = float(z) - math.trunc(float(z))
        value = abs(fx * fy * fz) * 600.0
        if not math.isfinite(value):
            return 0
        integer = math.trunc(value)
    except (ValueError, OverflowError):
        return 0
    # 原代码在转换为 64 位整数后只保留 AL（最低 8 位）。
    return int(integer) & 0xFF


def _scramble_vertex(raw_vertex: bytes, state: int) -> bytes:
    """对一个 32 字节顶点应用一次加扰变换（解密即同向应用该变换）。"""
    v = bytearray(raw_vertex)

    def swap4(a: int, b: int) -> None:
        v[a:a + 4], v[b:b + 4] = v[b:b + 4], v[a:a + 4]

    # 位置：只交换坐标轴
    if state < 1000:                  # 0x3E8
        swap4(0, 4)                   # x <-> y
    elif state < 3000:                # 0xBB8
        swap4(0, 8)                   # x <-> z
    elif state > 7000:                # 0x1B58
        swap4(4, 8)                   # y <-> z

    # 法线：翻转符号（直接翻转 IEEE-754 符号位，保留 -0.0/NaN 的位模式）
    if state % 4 == 0:
        v[15] ^= 0x80                 # nx
    if state % 3 == 0:
        v[19] ^= 0x80                 # ny
    if state % 7 == 0:
        v[23] ^= 0x80                 # nz

    # 法线：交换分量
    if state < 600:                   # 0x258
        swap4(16, 20)                 # ny <-> nz
    if state > 4500:                  # 0x1194
        swap4(12, 16)                 # nx <-> ny

    # UV：按 state 的模数做微调（原版用 float32 的加减乘除）
    if state % 5 == 0:
        r = state % 100
        u = struct.unpack_from("<f", v, 24)[0]
        u = _f32(u + _f32(-(r * r) / 10000.0))
        struct.pack_into("<f", v, 24, u)
    if state % 3 == 0:
        r = state % 50
        w = struct.unpack_from("<f", v, 28)[0]
        w = _f32(w + _f32(-(r * r) / 2500.0))
        struct.pack_into("<f", v, 28, w)

    return bytes(v)


def decrypt_bytes(data: bytes, *, verify: bool = True) -> DecryptResult:
    """解密整份 O3D 字节流，返回可以写回磁盘的新字节流。

    对于未加密文件返回内容相同的副本并标明状态，不抛异常。
    """
    header, vb, info = inspect_data(data)
    original = bytes(data)
    vertex_offset = vb.data_offset
    vertex_end = vb.end_offset

    if not header.extended:
        return DecryptResult(
            output=original, data=original, status="legacy_plain", changed=False,
            header_before=header, header_after=header,
            vertex_count=vb.count, vertex_data_offset=vertex_offset,
            info_before=info, info_after=info, stats={"reason": "v1-v3 没有顶点加扰"},
        )

    if header.key == KEY_NONE:
        return DecryptResult(
            output=original, data=original, status="already_clear", changed=False,
            header_before=header, header_after=header,
            vertex_count=vb.count, vertex_data_offset=vertex_offset,
            info_before=info, info_after=info, stats={"reason": "key 已是 0xFFFFFFFF"},
        )

    n = vb.count % VERTEX_MODULUS
    alt = header.alt_encryption_seed
    states: List[int] = []
    if header.key == 0:
        # key=0 是原版对“使用固定种子”的特例处理。种子每个顶点都重新取固定值。
        fixed_seed = KEY_ZERO_ALT_SEED if alt else 0
        seed_mode = "key_zero_alt" if alt else "key_zero_default"
        initial_state = fixed_seed
        base_for_state: Optional[int] = None
        state = 0
    else:
        # 其它 key：初始状态由 key/version/flags 推出，随后跨顶点递推。
        fixed_seed = None
        seed_mode = "key_derived"
        state = (header.key + header.version - 4 + (ALT_SEED_DELTA if alt else 0)) % VERTEX_MODULUS
        initial_state = state
        base_for_state = state

    out = bytearray(original)
    # 先只改 key 字段：虽然 key=0xFFFFFFFF 本身就代表“不再解扰”，
    # 真正的顶点变换仍在下面完成。
    struct.pack_into("<I", out, 4, KEY_NONE)

    b = 0
    for i in range(vb.count):
        if header.key == 0:
            base = fixed_seed  # type: ignore[assignment]
        else:
            base = state       # type: ignore[assignment]
        state = ((int(base) + b) * n) % STATE_MODULUS
        raw = original[vertex_offset + i * VERTEX_SIZE:
                       vertex_offset + (i + 1) * VERTEX_SIZE]
        out[vertex_offset + i * VERTEX_SIZE:
            vertex_offset + (i + 1) * VERTEX_SIZE] = _scramble_vertex(raw, state)
        b = _next_b(raw)
        if verify and (i & 0x3FF) == 0x3FF:
            # 每 1024 个顶点做一次代价很低的边界自检，避免误解码大文件。
            if len(out) != len(original):
                raise AssertionError("内部错误：输出长度改变")

    output = bytes(out)
    header_after = parse_header(output)
    info_after = inspect_data(output)[2]

    stats: Dict[str, Any] = {
        "algorithm": "OMSI O3D vertex scramble / openOMSI omsi-o3d compatible",
        "vertex_count_mod_65000": n,
        "state_modulus": STATE_MODULUS,
        "seed_mode": seed_mode,
        "alt_encryption_seed": alt,
        "fixed_seed": fixed_seed,
        "derived_initial_state": initial_state,
        "last_state": state,
        "last_b": b,
        "key_before": f"0x{header.key:08X}",
        "key_after": f"0x{KEY_NONE:08X}",
    }

    if verify:
        # 自检：除 key 字段和顶点数据区外，其余字节必须原样不动。
        check = bytearray(output)
        check[4:8] = original[4:8]
        check[vertex_offset:vertex_end] = original[vertex_offset:vertex_end]
        if bytes(check) != original:
            raise AssertionError("内部错误：解密改动了顶点区与 key 以外的数据")
        if header_after.version != header.version or header_after.flags != header.flags:
            raise AssertionError("内部错误：版本/flags 被改动")
        if header_after.key != KEY_NONE:
            raise AssertionError("内部错误：解密后的 key 不是 0xFFFFFFFF")

    return DecryptResult(
        output=output, data=output, status="decrypted", changed=True,
        header_before=header, header_after=header_after,
        vertex_count=vb.count, vertex_data_offset=vertex_offset,
        info_before=info, info_after=info_after, stats=stats,
    )


# ---------------------------------------------------------------------------
# 提取网格并导出 OBJ/MTL
# ---------------------------------------------------------------------------

def extract_mesh(data: bytes) -> Dict[str, Any]:
    data = bytes(data)
    header, vb, info = inspect_data(data)
    if info.get("triangle_count") is None:
        raise O3DError("没有找到三角形数据块（0x49）")
    tri_count = int(info["triangle_count"])
    tri_off = int(info["triangle_data_offset"])
    triangles: List[Tuple[int, int, int, int]] = []
    if header.long_triangle_indices:
        for i in range(tri_count):
            a, b, c, m = struct.unpack_from("<IIIH", data, tri_off + i * 14)
            triangles.append((a, b, c, m))
    else:
        for i in range(tri_count):
            a, b, c, m = struct.unpack_from("<HHHH", data, tri_off + i * 8)
            triangles.append((a, b, c, m))
    vertices = [
        struct.unpack_from("<8f", data, vb.data_offset + i * VERTEX_SIZE)
        for i in range(vb.count)
    ]
    return {
        "header": header,
        "vertex_count": vb.count,
        "vertices": vertices,
        "triangles": triangles,
        "materials": info.get("materials", []),
        "info": info,
    }


def _fmt(value: float) -> str:
    # 9 位有效数字足以 round-trip 任意 float32
    return format(float(value), ".9g")


def _safe_texture_relpath(name: str) -> Optional[Path]:
    if not name:
        return None
    clean = name.strip().strip('"').replace("\\", "/")
    # 避免绝对路径或路径穿越；贴图名通常只是 basename，也可能有子目录。
    clean = clean.lstrip("/")
    parts = [p for p in clean.split("/") if p not in ("", ".", "..")]
    if not parts:
        return None
    return Path(*parts)


def find_texture_dir(input_path: Path, texture_names: Iterable[str]) -> Optional[Path]:
    """根据 O3D 在 OMSI 车辆中的位置，向上寻找 Texture 目录。"""
    wanted = set()
    for name in texture_names:
        rel = _safe_texture_relpath(name)
        if rel is not None:
            wanted.add(rel.name.lower())
    if not wanted:
        return None
    p = input_path.resolve()
    ancestors = [p.parent] + list(p.parent.parents)
    for base in ancestors[:8]:
        for dirname in ("Texture", "texture", "Textures", "textures"):
            candidate = base / dirname
            try:
                if candidate.is_dir():
                    names = {x.name.lower() for x in candidate.iterdir() if x.is_file()}
                    if wanted & names:
                        return candidate
            except OSError:
                continue
    return None


def _tga_to_rgb_rows(path: Path) -> Optional[Tuple[int, int, List[bytes]]]:
    """读取 OMSI 常见 TGA（8 位灰度或 24/32 位真彩，未压缩/RLE）并返回 RGB 行。

    OMSI 的 TGA 经常带一个基本全为 0 的“假 alpha”通道；它在 Blender 等
    OBJ 查看器里会把颜色变暗/变透明。这里只取 RGB，转成不透明的 PNG。
    """
    try:
        data = Path(path).read_bytes()
        if len(data) < 18:
            return None
        id_len, cmap_type, image_type = struct.unpack_from("<BBB", data, 0)
        if cmap_type != 0 or image_type not in (2, 3, 10, 11):
            return None
        width, height, bpp, descriptor = struct.unpack_from("<HHBB", data, 12)
        if width <= 0 or height <= 0:
            return None
        bypp = bpp // 8
        if image_type in (2, 10) and bpp not in (24, 32):
            return None
        if image_type in (3, 11) and bpp != 8:
            return None
        pos = 18 + id_len
        n_pixels = width * height

        def convert_pixel(raw: bytes) -> Optional[bytes]:
            if bpp == 32:
                return bytes((raw[2], raw[1], raw[0]))
            if bpp == 24:
                return bytes((raw[2], raw[1], raw[0]))
            if bpp == 8:
                return bytes((raw[0], raw[0], raw[0]))
            return None

        pixels: List[bytes] = []
        if image_type in (2, 3):
            need = n_pixels * bypp
            if pos + need > len(data):
                return None
            for i in range(n_pixels):
                px = convert_pixel(data[pos + i * bypp:pos + (i + 1) * bypp])
                if px is None:
                    return None
                pixels.append(px)
        else:
            # RLE: header byte，最高位=1 表示连续重复，否则为原样数据
            while len(pixels) < n_pixels:
                if pos >= len(data):
                    return None
                header = data[pos]
                pos += 1
                count = (header & 0x7F) + 1
                if header & 0x80:
                    if pos + bypp > len(data):
                        return None
                    px = convert_pixel(data[pos:pos + bypp])
                    if px is None:
                        return None
                    pos += bypp
                    pixels.extend([px] * min(count, n_pixels - len(pixels)))
                else:
                    if pos + count * bypp > len(data):
                        return None
                    for _ in range(count):
                        px = convert_pixel(data[pos:pos + bypp])
                        if px is None:
                            return None
                        pos += bypp
                        if len(pixels) < n_pixels:
                            pixels.append(px)

        rows = [b"".join(pixels[y * width:(y + 1) * width]) for y in range(height)]
        # TGA 原点默认为左下；第 5 位表示原点在顶部。
        if not (descriptor & 0x20):
            rows.reverse()
        # 第 4 位表示像素从右向左。
        if descriptor & 0x10:
            rows = [b"".join(row[x * 3:(x + 1) * 3] for x in range(width - 1, -1, -1))
                    for row in rows]
        return width, height, rows
    except (OSError, struct.error, ValueError):
        return None


def _write_png_rgb(path: Path, width: int, height: int, rows: List[bytes]) -> None:
    def chunk(tag: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + tag + payload +
                struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + row for row in rows)
    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 6)) +
           chunk(b"IEND", b""))
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(png)
    os.replace(temp, path)


def export_obj(
    data: bytes,
    obj_path: Path,
    *,
    texture_dir: Optional[Path] = None,
    copy_textures: bool = True,
    overwrite: bool = False,
    source_name: Optional[str] = None,
    mirror_x: bool = True,
) -> Dict[str, Any]:
    """将（解密后的）O3D 写成 OBJ+MTL，可选复制贴图和关联 MTL 纹理。

    mirror_x=True 时把 X 轴取反并反转三角形绕序。OMSI 是左手系坐标；
    这样做后，模型在 Blender 等右手系 3D 软件里不会左右镜像（车头文字/车门
    方向才正确）。需要与 O3D 完全相同的数值坐标时传 mirror_x=False。
    """
    obj_path = Path(obj_path)
    if obj_path.suffix.lower() != ".obj":
        obj_path = obj_path.with_suffix(".obj")
    mtl_path = obj_path.with_suffix(".mtl")
    if not overwrite and (obj_path.exists() or mtl_path.exists()):
        raise OutputExistsError(f"目标 OBJ/MTL 已存在：{obj_path}（使用 --overwrite 覆盖）")

    mesh = extract_mesh(data)
    vertices: List[Tuple[float, ...]] = mesh["vertices"]
    triangles: List[Tuple[int, int, int, int]] = mesh["triangles"]
    materials: List[Dict[str, Any]] = mesh["materials"]
    if not vertices or not triangles:
        raise O3DError("网格没有顶点或三角形，无法导出 OBJ")
    nv = len(vertices)
    for a, b, c, _m in triangles:
        if a >= nv or b >= nv or c >= nv:
            raise O3DError(f"三角形索引越界：({a}, {b}, {c}) / {nv}")

    # 如果某些三角形引用的材质号大于材质数，为它们准备一个兜底材质。
    max_mat = max(m for _a, _b, _c, m in triangles)
    mat_count = max(len(materials), max_mat + 1)
    while len(materials) < mat_count:
        materials.append({
            "diffuse": [0.8, 0.8, 0.8, 1.0], "specular": [0.0, 0.0, 0.0],
            "emission": [0.0, 0.0, 0.0], "specular_power": 1.0, "texture": "",
        })

    obj_path.parent.mkdir(parents=True, exist_ok=True)
    obj_name = source_name or obj_path.name

    # --- 写 OBJ ---
    lines: List[str] = [
        "# OMSI O3D -> Wavefront OBJ",
        "# Generated by OMSI O3D Decryptor",
        f"# source: {source_name}" if source_name else "# source: <memory>",
        f"mtllib {mtl_path.name}",
        f"o {Path(obj_name).stem}",
        "# OMSI is left-handed; this OBJ mirrors X and reverses triangle winding"
        if mirror_x else "# O3D numeric axes preserved (no X mirror), winding unchanged",
        "# UV follows the Blender O3D importer: (u, 1 - v), wrapped to [0, 1)",
    ]
    for x, y, z, _nx, _ny, _nz, _u, _v in vertices:
        lines.append(f"v {_fmt(-x if mirror_x else x)} {_fmt(y)} {_fmt(z)}")
    for _x, _y, _z, _nx, _ny, _nz, u, v in vertices:
        # OMSI / Blender O3D importer: (u, 1 - v)，归一到 [0,1) 以适应各 OBJ 查看器
        vt = (-float(v)) % 1.0
        lines.append(f"vt {_fmt(u)} {_fmt(vt)}")
    for _x, _y, _z, nx, ny, nz, _u, _v in vertices:
        lines.append(f"vn {_fmt(-nx if mirror_x else nx)} {_fmt(ny)} {_fmt(nz)}")

    current_mat: Optional[int] = None
    for a, b, c, m in triangles:
        if m != current_mat:
            current_mat = m
            lines.append(f"g material_{m}")
            lines.append(f"usemtl material_{m}")
        if mirror_x:
            b, c = c, b
        lines.append(f"f {a + 1}/{a + 1}/{a + 1} {b + 1}/{b + 1}/{b + 1} {c + 1}/{c + 1}/{c + 1}")

    tmp_obj = obj_path.with_name(obj_path.name + ".tmp")
    tmp_obj.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp_obj, obj_path)

    # --- 复制/查找贴图，并写 MTL ---
    copied: List[str] = []
    missing: List[str] = []
    converted: List[str] = []
    mat_to_tex: Dict[int, str] = {}
    seen_names = set()
    for mat in materials:
        rel = _safe_texture_relpath(mat.get("texture", ""))
        if rel is None:
            continue
        if not (copy_textures and texture_dir is not None):
            mat_to_tex[id(mat)] = rel.name
            continue
        src = Path(texture_dir) / rel
        if not src.is_file() and rel.name != str(rel):
            src = Path(texture_dir) / rel.name
        if not src.is_file():
            missing.append(str(rel))
            continue

        out_name = rel.name
        dst = obj_path.parent / out_name
        # TGA -> RGB PNG：去掉 OMSI 的假 alpha，否则很多 OBJ 查看器/Blender
        # 会按 alpha 把整个车漆渲染成近黑色。
        if src.suffix.lower() == ".tga":
            rgb = _tga_to_rgb_rows(src)
            if rgb is not None:
                w, h, rows = rgb
                png_dst = obj_path.parent / (src.stem + ".png")
                try:
                    _write_png_rgb(png_dst, w, h, rows)
                    out_name = png_dst.name
                    dst = png_dst
                    if out_name not in converted:
                        converted.append(out_name)
                except OSError as exc:
                    missing.append(f"{rel.name}（TGA 转 PNG 失败：{exc}）")
                    continue
            else:
                try:
                    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                        shutil.copy2(src, dst)
                except OSError as exc:
                    missing.append(f"{rel.name}（复制失败：{exc}）")
                    continue
        else:
            try:
                if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                    shutil.copy2(src, dst)
            except OSError as exc:
                missing.append(f"{rel.name}（复制失败：{exc}）")
                continue
        mat_to_tex[id(mat)] = out_name
        if out_name not in seen_names:
            seen_names.add(out_name)
            copied.append(out_name)

    mtl_lines: List[str] = [
        "# Generated by OMSI O3D Decryptor",
        "",
    ]
    for i, mat in enumerate(materials):
        d = mat.get("diffuse", [0.8, 0.8, 0.8, 1.0])
        sp = mat.get("specular", [0.0, 0.0, 0.0])
        em = mat.get("emission", [0.0, 0.0, 0.0])
        mtl_lines.extend([
            f"newmtl material_{i}",
            f"Kd {_fmt(d[0])} {_fmt(d[1])} {_fmt(d[2])}",
            f"Ka 0 0 0",
            f"Ks {_fmt(sp[0])} {_fmt(sp[1])} {_fmt(sp[2])}",
            f"Ke {_fmt(em[0])} {_fmt(em[1])} {_fmt(em[2])}",
            f"Ns {_fmt(mat.get('specular_power', 1.0))}",
            f"d {_fmt(d[3])}",
            f"illum 2",
        ])
        tex = mat_to_tex.get(id(mat))
        if tex:
            mtl_lines.append(f"map_Kd {tex}")
        mtl_lines.append("")
    tmp_mtl = mtl_path.with_name(mtl_path.name + ".tmp")
    tmp_mtl.write_text("\n".join(mtl_lines) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp_mtl, mtl_path)

    return {
        "obj": str(obj_path),
        "mtl": str(mtl_path),
        "vertices": nv,
        "triangles": len(triangles),
        "materials": len(materials),
        "textures_copied": copied,
        "textures_converted_from_tga": converted,
        "textures_missing": missing,
    }


# ---------------------------------------------------------------------------
# CLI / 批量处理
# ---------------------------------------------------------------------------

def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 10000):
        candidate = path.with_name(f"{stem}.{i}{suffix}")
        if not candidate.exists():
            return candidate
    raise OutputExistsError(f"无法为已存在的输出生成唯一文件名：{path}")


def _make_record(
    input_path: Path, output_path: Optional[Path], result: DecryptResult, raw: bytes,
    obj_info: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    rec: Dict[str, Any] = {
        "input": str(input_path),
        "output": str(output_path) if output_path else None,
        "status": result.status,
        "changed": result.changed,
        "sha256_before": sha256_bytes(raw),
        "input_size": len(raw),
        "changed_bytes": sum(1 for a, b in zip(raw, result.output) if a != b),
        "version": result.header_before.version,
        "flags": result.header_before.flags,
        "key_before": f"0x{result.header_before.key:08X}",
        "key_after": f"0x{result.header_after.key:08X}",
        "vertex_count": result.vertex_count,
        "triangle_count": result.info_before.get("triangle_count"),
        "material_count": result.info_before.get("material_count"),
        "bone_count": result.info_before.get("bone_count"),
        "section_order": result.info_before.get("section_order"),
        "stats": result.stats,
    }
    if output_path is not None and output_path.exists():
        rec["sha256_after"] = _hash_file(output_path)
        rec["output_size"] = output_path.stat().st_size
    if obj_info is not None:
        rec["obj"] = obj_info
    return rec


def _collect_jobs(args: argparse.Namespace) -> List[Tuple[Path, Path]]:
    inputs = [Path(x) for x in args.inputs]
    for p in inputs:
        if not p.exists():
            raise O3DError(f"输入不存在：{p}")
    path_inputs = [p for p in inputs if p.is_file()]
    dir_inputs = [p for p in inputs if p.is_dir()]

    out_opt = Path(args.output) if args.output else None
    out_dir_opt = Path(args.out_dir) if args.out_dir else None
    single_file = len(inputs) == 1 and len(path_inputs) == 1 and not dir_inputs

    jobs: List[Tuple[Path, Path]] = []

    if single_file and out_opt is not None and not out_opt.is_dir() and out_dir_opt is None:
        src = path_inputs[0]
        text = args.output or ""
        if text.endswith(("/", "\\")):
            out_dir = out_opt
        else:
            jobs.append((src, out_opt))
            return jobs
    elif single_file and out_dir_opt is None and out_opt is None:
        src = path_inputs[0]
        dst = src.with_name(src.stem + ".decrypted.o3d")
        if dst.exists() and not args.overwrite:
            dst = _unique_path(dst)
        jobs.append((src, dst))
        return jobs
    else:
        out_dir = out_dir_opt or out_opt or (Path.cwd() / "decrypted")

    out_dir = Path(out_dir)
    # 保持目录输入的相对层级，避免不同模型文件夹里同名文件相撞。
    for src in path_inputs:
        base = src.name
        rel = Path(base)
        dst = out_dir / (rel.stem + ".decrypted.o3d")
        jobs.append((src, dst))

    for d in dir_inputs:
        iterator = d.rglob("*") if args.recursive else d.glob("*")
        files = sorted(p for p in iterator if p.is_file() and p.suffix.lower() in MODEL_SUFFIXES)
        for src in files:
            rel = src.relative_to(d)
            dst = out_dir / rel.with_name(rel.stem + ".decrypted.o3d")
            jobs.append((src, dst))

    # 对冲突目标和已存在的目标做处理（--overwrite 则保留原名）。
    final_jobs: List[Tuple[Path, Path]] = []
    used_set: set = set()
    for src, dst in jobs:
        key = str(dst.resolve()).lower()
        if key in used_set:
            dst = _unique_path(dst)
            key = str(dst.resolve()).lower()
        used_set.add(key)
        if dst.exists() and not args.overwrite:
            dst = _unique_path(dst)
        final_jobs.append((src, dst))
    return final_jobs


def _print_result(rec: Dict[str, Any], quiet: bool = False) -> None:
    if quiet:
        return
    status = rec["status"]
    if status == "decrypted":
        label = "已解密"
        detail = f"{rec['vertex_count']} 顶点 / {rec.get('triangle_count')} 三角形，key {rec['key_before']} -> {rec['key_after']}"
    elif status == "already_clear":
        label = "已是明文"
        detail = "key 已是 0xFFFFFFFF，未改动"
    else:
        label = "旧版明文"
        detail = "v1-v3 无顶点加扰，未改动"
    print(f"[{label}] {rec['input']}")
    print(f"         -> {rec['output'] if rec['output'] else '(未写出 .o3d)'}")
    print(f"         {detail}")
    obj = rec.get("obj")
    if obj:
        print(f"         OBJ: {obj['obj']}  ({obj['vertices']} v / {obj['triangles']} f)")
        if obj.get("textures_copied"):
            print(f"         已复制贴图: {', '.join(obj['textures_copied'])}")
        if obj.get("textures_converted_from_tga"):
            print(f"         已转换 TGA→PNG: {', '.join(obj['textures_converted_from_tga'])}")
        if obj.get("textures_missing"):
            print(f"         未找到贴图: {', '.join(obj['textures_missing'])}")


def run_cli(args: argparse.Namespace) -> int:
    if not args.inputs:
        print("错误：没有输入文件或文件夹。使用 --help 查看帮助。", file=sys.stderr)
        return 2
    try:
        jobs = _collect_jobs(args)
    except O3DError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    if not jobs:
        print("没有找到 .12tm / .o3d 文件。", file=sys.stderr)
        return 1

    any_errors = False
    results: List[Dict[str, Any]] = []
    for src, dst in jobs:
        rec: Dict[str, Any] = {"input": str(src), "output": str(dst), "status": "error"}
        try:
            raw = src.read_bytes()
            res = decrypt_bytes(raw)
            dst.parent.mkdir(parents=True, exist_ok=True)
            wrote_output = False
            if res.changed or not args.skip_clear:
                if dst.exists() and not args.overwrite and args.output and len(jobs) == 1:
                    raise OutputExistsError(f"输出文件已存在：{dst}（使用 --overwrite 覆盖）")
                dst.write_bytes(res.output)
                wrote_output = True
            obj_info = None
            if args.obj:
                mesh_info = res.info_after or res.info_before
                tex_names = [m.get("texture", "") for m in mesh_info.get("materials", [])]
                texture_dir = Path(args.texture_dir) if args.texture_dir else find_texture_dir(src, tex_names)
                obj_path = dst.with_suffix(".obj")
                if obj_path.exists() and not args.overwrite:
                    obj_path = _unique_path(obj_path)
                obj_info = export_obj(
                    res.output, obj_path, texture_dir=texture_dir,
                    copy_textures=not args.no_copy_textures, overwrite=args.overwrite,
                    source_name=src.name, mirror_x=not args.raw_obj_axes,
                )
            rec = _make_record(src, dst if wrote_output else None, res, raw, obj_info)
            results.append(rec)
            _print_result(rec, quiet=args.quiet)
        except Exception as exc:  # 单个文件失败不应中断批量任务
            any_errors = True
            rec["error"] = str(exc)
            results.append(rec)
            print(f"[失败] {src}\n         {exc}", file=sys.stderr)

    if args.report:
        report_path = Path(args.report)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "results": results,
        }
        report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    decrypted = sum(1 for r in results if r["status"] == "decrypted")
    clear = sum(1 for r in results if r["status"] in ("already_clear", "legacy_plain"))
    failed = sum(1 for r in results if r["status"] == "error")
    if not args.quiet:
        print(f"\n完成：{len(results)} 个输入；已解密 {decrypted}，本来就未加密 {clear}，失败 {failed}。")
    return 1 if any_errors else 0


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="o3d_decrypt.py",
        description="OMSI 12TM / O3D 顶点加扰解密工具（12TM 分支，纯 Python，支持批量与 OBJ 导出）",
    )
    p.add_argument("inputs", nargs="*", help="一个或多个 .12tm / .o3d 文件，或包含模型的文件夹")
    p.add_argument("-o", "--output", help="单个文件的输出路径；批量时为输出文件夹")
    p.add_argument("--out-dir", help="批量输出文件夹（默认 ./decrypted）")
    p.add_argument("-r", "--recursive", action="store_true", help="递归处理输入文件夹里的子文件夹")
    p.add_argument("--obj", action="store_true", help="同时导出 OBJ/MTL（可在 Blender 等软件中查看）")
    p.add_argument("--texture-dir", help="OBJ 贴图所在目录；默认自动在 O3D 上级目录找 Texture")
    p.add_argument("--no-copy-textures", action="store_true", help="导出 OBJ 时不复制贴图到 OBJ 同目录")
    p.add_argument("--raw-obj-axes", action="store_true", help="OBJ 保留 O3D 原始左手系坐标（默认镜像 X 以适配 Blender 等右手系软件）")
    p.add_argument("--skip-clear", action="store_true", help="输入本来就未加密时不写 .o3d 副本")
    p.add_argument("--overwrite", action="store_true", help="允许覆盖同名输出文件（默认自动改名）")
    p.add_argument("--report", metavar="JSON", help="把处理记录写入 JSON 报告")
    p.add_argument("--quiet", action="store_true", help="不打印每个文件的详细信息")
    p.add_argument("--version", action="version", version=f"{TOOL_NAME} {TOOL_VERSION}")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    raise SystemExit(main())
