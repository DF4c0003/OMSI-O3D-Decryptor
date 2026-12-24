# OMSI O3D 解密工具 / OMSI O3D Decryptor

用于恢复 OMSI / OMSI 2 `.o3d` 模型中被加扰（俗称“加密”）的顶点数据，并附带可直接在 Blender 等右手系 3D 软件中打开的 OBJ / GLB 文件。

<img src="app_icon.png" alt="OMSI O3D 解密工具平面版图标" width="180">

> **v1.1.1**：增加专属图标取代直接使用效果图作为应用的图标。提供 [app_icon.ico](app_icon.ico) 与 [app_icon.png](app_icon.png)，并已嵌入 EXE 文件资源和窗口/任务栏图标。
>
> **v1.1.0**：新增独立可执行文件 **`OMSI_O3D_Decryptor.exe`**（无需安装 Python）；图形界面中**转换成功的文件会自动从待处理列表移除**，失败的条目会保留以便重试。

## 解密效果：

| 项目 | 内容 |
|---|---|
| 原模型 | `E:\SteamLibrary\steamapps\common\OMSI 2\Vehicles\MAN_NL_NG\Model\EN92\EN92_wagenkasten.o3d` |
| 解密结果 | [output/EN92_wagenkasten.decrypted.o3d](output/EN92_wagenkasten.decrypted.o3d) |
| 模型结构 | O3D v5，flags=2，6054 顶点，6073 三角形，2 个材质 |
| Key 字段 | `0x00000000` → `0xFFFFFFFF`（明文标记） |
| 文件大小 | 242508 字节（解密前后不变） |
| SHA-256（解密前） | `2632fc681cea4adfe40c4c055dd97bcdc13b2abbb768e72bc7ce94e1205a053e` |
| SHA-256（解密后） | `bdc479b41c1a81be0190005359dc8be2489eafb952a0e0c41f3ca71fd822fced` |

> 原文件未被修改。解密版只在输出目录中生成；如有需要，请先自行备份，再用解密版替换游戏内原文件。

![EN92_wagenkasten 解密后的预览](output/EN92_wagenkasten_preview.png)

预览图展示的是本文件 `EN92_wagenkasten.o3d` 单独导出的**车身壳体**（车门、车轮、内饰等是 OMSI 车辆目录中的其他 `.o3d`，不在这一次解密文件的范围里）。

## 交付文件

| 文件 | 说明 |
|---|---|
| **[OMSI_O3D_Decryptor.exe](OMSI_O3D_Decryptor.exe)** | **独立单文件 EXE（免 Python）**，双击打开图形界面；也可把 `.o3d` 文件/文件夹直接拖到它上面。 |
| [app_icon.ico](app_icon.ico) / [app_icon.png](app_icon.png) | 本工具的新平面版图标。ICO 含 16–256 像素多尺寸；PNG 为 1024×1024 透明圆角版本。 |
| [o3d_decrypt.py](o3d_decrypt.py) | 解密/导出主程序。纯 Python 标准库，可导入为模块，也可作为命令行工具。 |
| [o3d_gui.pyw](o3d_gui.pyw) | 图形界面，适合不想敲命令的时候使用。 |
| [run_gui.bat](run_gui.bat) | 源码方式启动图形界面（需要系统里装有 Python）。 |
| [decrypt_drag_drop.bat](decrypt_drag_drop.bat) | 把一个或多个 `.o3d` 文件/文件夹拖到它上面，自动解密到旁边的 `decrypted\` 文件夹。 |
| [output/EN92_wagenkasten.decrypted.o3d](output/EN92_wagenkasten.decrypted.o3d) | **本次解密得到的明文 O3D 文件**。 |
| [output/EN92_wagenkasten.blend](output/EN92_wagenkasten.blend) | **Blender 3.3 工程**（贴图已打包，视角已摆好，默认关闭透视/X-Ray）。在 Blender 中查看最不容易出问题。 |
| [output/EN92_wagenkasten.glb](output/EN92_wagenkasten.glb) | 带内嵌贴图的 GLB，Y-up 朝向和轴向已烘焙进网格（不依赖节点旋转），方便用 Windows 3D 查看器、Blender 等直接看。 |
| [output/EN92_wagenkasten.decrypted.obj](output/EN92_wagenkasten.decrypted.obj) | OBJ 版本，配套 [MTL](output/EN92_wagenkasten.decrypted.mtl) 和 [EN92_1.png](output/EN92_1.png)（由原 TGA 贴图转换）。 |
| [output/decrypt_report.json](output/decrypt_report.json) | 本次处理的 JSON 记录。 |
| [validation_summary.json](validation_summary.json) | 校验结果汇总（见下文）。 |

## 快速使用

**只想马上在 Blender 里核对模型：** 用 Blender 3.3 或更新版本打开 [output/EN92_wagenkasten.blend](output/EN92_wagenkasten.blend) 即可，无需导入设置。

### 1. 图形界面（推荐）

直接双击 **`OMSI_O3D_Decryptor.exe`**，不需要安装 Python。也可以双击 `run_gui.bat` 以 Python 源码方式启动。

1. 点击“添加文件…”或“添加文件夹…”选择 O3D 模型；
2. 在“输出位置”选择输出文件夹；
3. 默认勾选“同时导出 OBJ + MTL”，需要时取消即可；
4. 点击“开始解密”。**每成功处理完一个文件，该条目就会自动从待处理列表消失**；处理失败或无法导出的条目会继续留在列表里，方便检查后重试。

图形界面默认会为 OBJ 自动查找 OMSI 车辆的 `Texture` 目录，把 TGA 转成 RGB PNG 并复制到 OBJ 旁边。

> **关于单文件 EXE：** 这是 PyInstaller 打包的单文件程序，启动时会在 EXE 所在目录临时建立 `_MEI...` 解包目录，退出后自动清理。请把 EXE 放在可写目录（例如解压后的工具文件夹、桌面、文档）中运行，不要直接放在只读的 `Program Files` 里。第一次启动会比源码版慢 1–2 秒。
>
> 打包说明：Python 3.14 + PyInstaller 6.22.3，`--onefile --windowed`，运行时临时目录设为当前目录（相对路径 `.`），不依赖系统 `%TEMP%`。

### 2. 拖放

把一个或多个 `.o3d` 文件（也可以直接拖入文件夹）拖到 **`OMSI_O3D_Decryptor.exe`** 上，程序会打开界面并把这些文件放入待处理列表，检查输出位置后点“开始解密”即可。也可以拖到 `decrypt_drag_drop.bat` 上使用免界面的 Python 批处理模式。

### 3. 命令行

在解压后的工具目录中运行（Windows PowerShell）：

```powershell
# 解密单个文件，并同时导出 OBJ/MTL
python .\o3d_decrypt.py "E:\SteamLibrary\steamapps\common\OMSI 2\Vehicles\MAN_NL_NG\Model\EN92\EN92_wagenkasten.o3d" -o ".\EN92_wagenkasten.decrypted.o3d" --obj

# 只导出 OBJ（输入可以是已经解密的 O3D）
python .\o3d_decrypt.py ".\EN92_wagenkasten.decrypted.o3d" --obj

# 批量处理整个 Model 文件夹（递归），保留相对目录结构
python .\o3d_decrypt.py "E:\SteamLibrary\steamapps\common\OMSI 2\Vehicles\MAN_NL_NG\Model" -r --out-dir ".\decrypted" --obj --overwrite

# 生成 JSON 报告
python .\o3d_decrypt.py "E:\...\Model" -r --out-dir ".\decrypted" --report ".\report.json"
```

常用参数：

| 参数 | 作用 |
|---|---|
| `-o` / `--out-dir` | 单文件输出路径，或批量的输出文件夹。 |
| `-r` / `--recursive` | 递归处理输入文件夹的子文件夹。 |
| `--obj` | 同时导出 OBJ + MTL（并默认复制/转换贴图）。 |
| `--texture-dir DIR` | 明确指定贴图目录；默认自动向上级目录找 `Texture`。 |
| `--no-copy-textures` | 导出 OBJ 但不复制/转换贴图。 |
| `--skip-clear` | 输入本来就是明文时，不重复写出 O3D 副本。 |
| `--overwrite` | 覆盖同名输出；不加时自动使用新文件名或拒绝覆盖显式指定的单文件输出。 |
| `--raw-obj-axes` | OBJ 保持 O3D 原始坐标轴，不做 X 轴镜像（默认会镜像以适配右手系 3D 软件）。 |
| `--report FILE` | 把处理结果写入 JSON。 |

## 工具支持范围

- **O3D v4–v7**：读取扩展头（flags + key），解密 key 不是 `0xFFFFFFFF` 的顶点加扰数据；包括：
  - `key == 0` 且 `flags & 2`（固定种子 `0x130`）；
  - `key == 0` 且 `flags & 2 == 0`（固定种子 0）；
  - 非零 key（初始 state 由 key/version/flags 推导，逐顶点递推）；
  - 长三角形索引（`flags & 1`）和短三角形索引都保留原样。
- **O3D v1–v3**：没有扩展头/没有顶点加扰，直接原样通过（状态会报告为“旧版明文”）。
- **本来就是明文（key=`0xFFFFFFFF`）**：不改变字节，不重复加扰。
- 解密只修改两处：扩展头的 key 字段（偏移 `0x04..0x07`）和开头的顶点数据区；三角形、材质、骨骼、变换矩阵及文件末尾全部原样保留。程序内置了这一点的自检。
- 批量模式默认不会让不同子文件夹里的同名模型互相覆盖。
- `TGA → PNG` 转换器支持常见的 24/32 位真彩和 8 位灰度 TGA（未压缩与 RLE）；遇到不支持的 TGA 形式会退回复制原 TGA，并在报告中提示。

## 解密原理（简明版）

这个文件并不是用 AES 之类的密码算法加密，而是 OMSI 的**顶点加扰**：顶点坐标被交换轴、法线被交换/翻转、UV 被做小的偏移。`key = 0xFFFFFFFF` 表示“未加扰”，原始加载器看到别的 key 就按特定规则还原。

本模型的参数与还原过程（与 `openOMSI` 的 `omsi-o3d` 以及 OMSI 原版加载器行为一致）：

1. 文件头 `84 19 05 02 00 00 00 00` 后是顶点块 `17`，数量为 6054；每个顶点 32 字节（`x y z nx ny nz u v`，8 个 float32）。
2. 把 key 改为 `0xFFFFFFFF`，并依次处理 6054 个原始顶点。令 `n = 6054 mod 65000`、`b = 0`，固定种子为 `0x130`（304，因为 `flags & 2`）。
3. 每个顶点：
   - `state = ((0x130 + b_prev) * n) mod 8000`；
   - 按 state 交换位置轴（`<1000: x↔y`、`<3000: x↔z`、`>7000: y↔z`）；
   - state 为 4 的倍数时翻转 nx 的符号，为 3 的倍数时翻转 ny，为 7 的倍数时翻转 nz；`state < 600` 交换 ny/nz，`state > 4500` 交换 nx/ny；
   - `state % 5 == 0` 时 `u += -(state % 100)^2 / 10000`（float32）；`state % 3 == 0` 时 `v += -(state % 50)^2 / 2500`（float32）；
   - 最后用**加扰前的原始位置**计算下一顶点的 `b`：`trunc(abs(frac(x)·frac(y)·frac(z))·600) & 0xFF`（`frac(a)=a-trunc(a)`），其中 `b_prev` 是上一个顶点算出的值（第一个顶点为 0）。

工具中的 [o3d_decrypt.py](o3d_decrypt.py) 就是这个过程的独立、纯 Python 实现。

## 校验结果

- **与参考解码器逐项对比**：在本机用 `openOMSI 0.3.64` 的 `--export-glb` 对同一辆 `MAN_EN92_main.bus` 做参考转换，取其中 `EN92\EN92_wagenkasten.o3d` 网格（GLB 中 6054 顶点、6073 三角形）与本工具输出的解密顶点比对：
  - 顶点双射匹配：**6054 / 6054**；
  - 位置最大差异：**0**；
  - UV 最大差异：**0**；
  - 法线最大差异：**1.19e-7**（float32 末位舍入）；
  - 三角形几何集合：**6073 / 6073 完全一致**（导出器翻转 Z 轴和绕序，比对时已还原）。
- **批量回归**：对 `Vehicles\MAN_NL_NG\Model` 下全部 **726 个 `.o3d`** 运行：
  - 325 个加密文件全部解密成功、无报错；
  - 401 个 v1–v3 旧版明文文件字节保持不变。
- 我们生成的 OBJ 已在 Blender 3.3.21 中成功导入并渲染出预览图；GLB 也由 Blender 导出并内嵌贴图。

更详细的数值见 [validation_summary.json](validation_summary.json)。

## 说明与限制

- 本工具只负责 O3D 的**顶点加扰**；不处理 `.sco` / `.cfg` 脚本、贴图模糊或模型缺失，也不会“破解”其他格式。
- 标准 O3D 的第一段就是顶点块（本工具依赖这一点）。遇到非标准的区块顺序会明确报错，而不会乱改文件。
- OBJ 导出时默认把 X 轴取反并反转三角形绕序。这是为了在 Blender 等右手系软件中保持车头文字/车门方向正确（OMSI 是左手系）。需要原始坐标时可加 `--raw-obj-axes`。
- **关于“透视里看着像从里面/下面看”：** 这不是模型朝向或法线反了。Blender 的“透视 / X-Ray”模式（快捷键 `Alt+Z`，顶栏右上角的方形半透明图标）会关闭深度遮挡，于是视线会穿过车顶看到车内的轮拱、地板和另一侧围板，屋顶和地板在画面里叠在一起，看起来就像翻过来了。关闭 X-Ray 后即为正常实体视图。附带工程里 X-Ray 已默认关闭；`EN92_wagenkasten.blend` 打开后如果此前手动按过 `Alt+Z`，再按一次即可恢复。模型的 6073 个三角形绕序均与顶点法线同向，屋顶法线朝上、地板朝下、车头朝前，法线是向外的。
- 原始 TGA 的 alpha 通道在 OMSI 纹理里常被挪作他用，直接交给 Blender 等会呈现发黑/透明；OBJ 导出默认把 TGA 转成 RGB PNG。若某张贴图确实是靠 alpha 做透明玻璃等的，需要以 OMSI 原工程和着色器设置为准。
- `EN92_wagenkasten` 只是车身壳体；完整车辆还需要解密并加载其他部件（车门、车轮、内饰、玻璃等）。本工具可以批量处理它们。
- 本工具默认不写原文件；若要替换游戏文件，请先备份。

## 作者的话
- 这是我真正让Deepseek产出的第一个“改车友好”程序，其实类似的软件早有人做过，但以付费订阅制提供。作为一个对编程和建模一窍不通的小白研究这套加密系统难如登天，但如今AI成为潮流，发展速度飞快，还有openOMSI这一开源版游戏相关读取模型的参考，自制一个工具显然更加经济实惠。这个小工具花费了大约8块大洋的额度，相较于其他作者动辄5美元一个月以上档位才能获取的工具，性价比高下立判。而对于我和我的朋友来说其实际价值远高于这8块钱的用量。以前我们心血来潮，看到别人用原版车修改的NL232 CNG非常眼馋，觉得这款车可以改出不少我们熟知的车型当代餐（~~本性难改这一块~~），萌生了魔改EN92的想法，却因为模型加密望而却步，后来一些作者推出了付费订阅专属的工具，可惜因为付款困难，破解网站需求低等种种原因至今仍未被玩家泄露，还是专属于少部分人，制作这个补丁不仅方便了我和我的好友，还方便了广大因为模型导入直接爆开，红球打不开的想让这些车变得更好的玩家。


## 参考

- openOMSI 项目及 `docs/FORMATS.md`：<https://github.com/openOMSI-org/openOMSI>
- Blender-O3D-IO（O3D 格式与 UV 约定参考）：<https://github.com/space928/Blender-O3D-IO-Public>

## 附录：使用“加密模型”技术的代表车型
- OMSI 2自带的MAN_NL_NG
- Citybus O405 DLC* [注：仅车壳和内饰]
- Citybus M301
- 
- **Darius Bode的所有作品：**
- Citybus O305(G)
- O405N(Hamburg Day&Night)
- O405N/N2/C2(Three Generation)
- Volvo 7900H/LH(Hafencity - Hamburg Modern)
- eCITARO(E-Bus Hamburg)* [注：只有三门版被加密，两门版(Bonus)可以直接被建模软件打开。]
- eCITARO G(Hamburg Linie 20)
- Citaro I(Mallorca/Cologne?)
- New Flyer D40LF/D60LF(Chicago Downtown)
- C2系列(Wuppertal/Rheinhausen/Hamburg Buspaket等)
- VANHOOL A330/AGG300(Doppelgelenkbus AGG 300)
  
