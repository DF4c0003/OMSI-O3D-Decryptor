# OMSI 12TM 解密工具 · O3D 分支

<img src="app_icon.png" alt="OMSI 12TM 解密工具图标" width="150">

这是 OMSI O3D 解密工具（主分支 `omsi_o3d_decryptor`）的 **12TM 专用分支**（`v1.2.0-12tm`），专用于 `Vehicles\1_Yutong_C12_Pro` 等使用 `.12tm` 扩展名的 OMSI 3D 模型。原 O3D 工具保持不变。

> **一句话结论：`fPgpmrhOhwwRhbzW.12tm` 已经解密完成；该目录的 2555 个 `.12tm` 已全部通过批量解密回归。**  
> 解密输出：[output/fPgpmrhOhwwRhbzW.decrypted.o3d](output/fPgpmrhOhwwRhbzW.decrypted.o3d)

## `.12tm` 是什么

`.12tm` 不是 ZIP/RAR 之类的容器，也不是全新的网格格式。它就是 OMSI 的 **O3D 二进制格式**，只是加上了针对原版 O3D 解密器/导入器的保护变体：

| 特征 | 普通 O3D | 本目录的 `.12tm` |
|---|---|---|
| 扩展名 | `.o3d` | `.12tm` |
| 文件头 | `84 19 <version>` | `84 19 07`（全部为 v7） |
| flags | 0–3 | 2552 个为 `0`，3 个为 `3`（长三角形索引 + 替代种子） |
| key | 常见为 0 或 `0xFFFFFFFF` | **每个文件一个不同的非零 32 位 key** |
| 区块顺序 | 通常顶点 `0x17` 在前 | **2501 个文件把变换 `0x79` 放在最前面**；54 个仍是顶点在前 |
| 材质/纹理名 | 可辨认 | 随机名，且内嵌材质常指向 468 字节占位 DDS |

目标文件 `fPgpmrhOhwwRhbzW.12tm` 的原始结构：

```
84 19 07 00 1D 20 56 28   O3D v7, flags=0, key=0x2856201D
79 [16 个 float 的变换矩阵]  ← 关键：变换块在顶点之前
17 [u32 顶点数 62089] [62089 × 32 字节顶点]
49 [u32 三角形数 57776] [57776 × 8 字节短索引三角形]
26 [u16 材质数 1] [材质 + 随机纹理名]
54 [u16 骨骼数 1] [骨骼名 (俄文声明) + 0 权重]
```

因为原版 O3D 工具（以及我们之前的版本）直接假设顶点块位于第一个，所以会在 `0x79` 处报“意外的区块标记”。本分支把解析器改成**按任意顺序遍历区块**，并沿用已有的非零 key 解密算法：

1. 读取 v7 扩展头中的 `key` 和 `flags`；
2. 找到 `0x17` 顶点块（不管它在第几段）；
3. 按原版加载器公式计算初始 `state = (key + version - 4 + (flags&2 ? 0x17D : 0)) mod 65000`；
4. 逐顶点递推 `state = ((state + b_prev) × (vertex_count mod 65000)) mod 8000`，按 state 交换坐标/法线轴、翻转法线符号、微调 UV；`b` 由**加扰前原始位置**的小数部分乘积算出；
5. 把 key 写成 `0xFFFFFFFF`，把处理后的顶点写回原偏移；其它字节全部不变。

## 本次目标结果

| 项目 | 内容 |
|---|---|
| 原文件 | `E:\SteamLibrary\steamapps\common\OMSI 2\Vehicles\1_Yutong_C12_Pro\Model\fPgpmrhOhwwRhbzW.12tm` |
| 明文输出 | [output/fPgpmrhOhwwRhbzW.decrypted.o3d](output/fPgpmrhOhwwRhbzW.decrypted.o3d) |
| 文件大小 | 2,449,448 字节（解密前后相同） |
| Key | `0x2856201D` → `0xFFFFFFFF` |
| 结构 | v7 / flags=0 / 62089 顶点 / 57776 三角形 / 1 材质 / 1 骨骼；保留原区块顺序 `79,17,49,26,54` |
| 修改范围 | **仅** key 4 字节 + 顶点数据区（560,304 个字节值发生变化；三角形/材质/骨骼/变换原样保留） |
| SHA-256 解密前 | `037c28ac893c8083a705f38f79677466c1077f5bd3b27b4cdd547c25ff8c9f4d` |
| SHA-256 解密后 | `4cff05b5d955a368c2841e777da280862cb8c0a4ada93188c2a0cfda578904dc` |
| 解密后包围盒 | X：-1.234…1.356；Y：0.593…3.950；Z：-6.173…6.258 |
| 面法线与顶点法线 `|dot|` 中位数 | 0.9847（解密成功、法线方向一致） |

原文件未被修改；所有输出都写在分支工具的 `output\` 文件夹内。

## 交付文件

| 文件 | 说明 |
|---|---|
| **[OMSI_12TM_Decryptor.exe](OMSI_12TM_Decryptor.exe)** | **独立单文件 EXE（免 Python）**，12TM 分支的图形界面；可拖入 `.12tm` 文件/文件夹。 |
| [o3d_decrypt.py](o3d_decrypt.py) | 分支核心程序 + 命令行工具。纯 Python 标准库。 |
| [o3d_gui.pyw](o3d_gui.pyw) | 图形界面源码；`run_gui.bat` 可以源码方式启动。 |
| [decrypt_drag_drop.bat](decrypt_drag_drop.bat) | 源码模式的拖放批处理（无界面，输出到本目录 `decrypted\`）。 |
| [output/fPgpmrhOhwwRhbzW.decrypted.o3d](output/fPgpmrhOhwwRhbzW.decrypted.o3d) | **本次目标模型的解密明文 O3D**。 |
| [output/decrypt_report.json](output/decrypt_report.json) | 本次目标的 JSON 处理记录。 |
| [validation_summary.json](validation_summary.json) | 全目录统计、目标校验数据。 |
| [app_icon.png](app_icon.png) / [app_icon.ico](app_icon.ico) | 沿用的平面版公交 + 钥匙图标。 |

## 快速使用

### 图形界面（推荐）

1. 解压完整压缩包到可写文件夹，双击 **[OMSI_12TM_Decryptor.exe](OMSI_12TM_Decryptor.exe)**（无需 Python）。
2. 点击“添加文件…”或“添加文件夹…”，选择 `.12tm`（也可以同时识别普通 `.o3d`）。
3. 选择输出文件夹；默认 `OBJ+MTL` **不勾选**（`.12tm` 的内嵌贴图通常是占位图，解密本身不需要它）。
4. 点击“开始解密”。**每成功解密一个文件，该条目就会自动从待处理列表消失**；失败的条目会保留。
5. 输出文件为 `原名.decrypted.o3d`（明文 O3D，key=`0xFFFFFFFF`，区块顺序保持原样）。

> 单文件 EXE 启动时会在同目录临时建立 `_MEI...` 解压文件夹，退出后自动清理；请将 EXE 放在可写目录（解压后的工具文件夹、桌面等）运行。

### 命令行

```powershell
# 解密本次目标（不指定 -o 时会在原文件旁写 原名.decrypted.o3d）
python .\o3d_decrypt.py "E:\SteamLibrary\steamapps\common\OMSI 2\Vehicles\1_Yutong_C12_Pro\Model\fPgpmrhOhwwRhbzW.12tm" -o ".\fPgpmrhOhwwRhbzW.decrypted.o3d"

# 整个 Model 目录批量解密（2555 个 .12tm，保留输入目录下的相对层级）
python .\o3d_decrypt.py "E:\SteamLibrary\steamapps\common\OMSI 2\Vehicles\1_Yutong_C12_Pro\Model" -r --out-dir ".\decrypted_yutong" --overwrite

# 同时生成 OBJ（可选，仅几何；内嵌贴图多为占位图）
python .\o3d_decrypt.py ".\output\fPgpmrhOhwwRhbzW.decrypted.o3d" --obj
```

`-o / --out-dir / -r / --overwrite / --obj / --report / --texture-dir` 等参数与 O3D 主分支一致。目录扫描现在同时匹配 `*.12tm` 和 `*.o3d`。

### 解密后如何给 OMSI 使用

分支默认输出**标准明文 `.o3d`**，方便查看/编辑/交给 Blender 等工具。如果要在游戏里继续沿原配置路径加载，只需把明文文件复制/改名为原路径对应的 `原名.12tm`（文件内容本身就是 O3D；只是扩展名不同），并先保留原 `.12tm` 备份。工具默认**不会**改原文件夹。

## 校验结果

详见 [validation_summary.json](validation_summary.json)。

- **目标文件独立交叉验证**：分支输出与已打包的独立 `o3d_crypto` 实现逐顶点比较，**最大绝对差 0**。
- **结构保持**：解密后仅 key 和顶点区变化，变换/三角形/材质/骨骼字节逐字节保持不变；明文仍保持原区块顺序 `0x79, 0x17, 0x49, 0x26, 0x54`。
- **全目录回归**：`Vehicles\1_Yutong_C12_Pro\Model` 下 **2555 个 `.12tm`**（共 178,238,762 字节，2555 个互不相同的非零 key）：
  - 解析 / 解密成功：**2555 / 2555，0 报错**；
  - 区块顺序：`79,17,49,26,54` 有 2501 个；`17,49,26,79,54` 有 54 个；
  - `flags=3`（长索引 + 替代种子）的 3 个文件也已通过；
  - 解密后法线-面法线 `|dot|` 中位数：**0.9878**（2 个特殊小部件低于 0.5：0.3335 / 0.345，其余正常）。
- **旧 O3D 兼容性回归**：对 `Vehicles\MAN_NL_NG\Model` 的 726 个 `.o3d` 再跑一遍：325 个加密文件全部成功解密，401 个 v1–v3 文件原样保持，0 报错。

## 说明与限制

- 本分支只负责 `.12tm` 的**顶点解扰与 key 清零**，不修复模型作者随机化的材质/贴图名，也不解析 `C12.cfg` 里的 `[matl]` 外观设置。`.12tm` 内嵌材质指向的 `wFuGQgBmobJWaib.dds` 等往往是占位贴图（例如 468 字节的 8×8 DDS），UV 多是 0.5；要恢复真实贴图效果，需要在 OMSI 工程中按车辆配置重新指定材质/贴图。
- 本分支仍保留普通 `.o3d` 支持，但主要针对 12TM 的 v7 + 非零 key + 任意区块顺序。若遇到新的变体（新的区块类型、多顶点块等），程序会明确报错而不会改坏输入。
- 输出扩展名为 `.o3d`；若要直接替换原 `.12tm`，请手动改回 `.12tm` 并自行备份。
- 路径和输出约定：GUI 默认输出到 EXE 同目录的 `decrypted\`；CLI 批量/目录模式默认输出到 `.\decrypted`；单文件不指定 `-o` 时写到原文件旁，`-o` 可指定精确位置。
- 单文件 EXE 与主分支一样由 Python 3.14 + PyInstaller 6.22.3 打包，已设置运行时临时目录为当前目录 `.`，不依赖系统 `%TEMP%`。

## 参考

- [openOMSI — OMSI 2 content formats](https://github.com/openOMSI-org/openOMSI)（O3D 格式与非零 key 加扰算法）
- [Blender-O3D-IO](https://github.com/space928/Blender-O3D-IO-Public)（O3D 导入与区块顺序处理）
- 工作区内的 `omsi_o3d_io_5.3.1_decrypt_x/importer/o3d_io/o3d_crypto.py`（本机已有的独立验证实现）
