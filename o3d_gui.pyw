#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OMSI 12TM 解密工具（O3D 分支）— Tkinter 图形界面。

无需安装第三方包。可双击 run_gui.bat 启动；也可把 .12tm 文件/文件夹作为
命令行参数传给本脚本。专用于 .12tm（O3D v7 非零 key、变换块前置），
同时兼容普通 .o3d 文件。
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import List, Optional, Tuple

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    from o3d_decrypt import (
        MODEL_SUFFIXES, TOOL_VERSION, O3DError, decrypt_bytes, export_obj, find_texture_dir,
    )
except ImportError as exc:  # 双击时最常见的错误：脚本没和 o3d_decrypt.py 放在一起
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror("缺少文件", f"找不到 o3d_decrypt.py：\n{exc}\n\n请把本程序和 o3d_decrypt.py 放在同一个文件夹。")
    raise SystemExit(1)


def unique_available(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(1, 10000):
        p = path.with_name(f"{stem}.{i}{suffix}")
        if not p.exists():
            return p
    raise OSError(f"无法生成唯一文件名：{path}")


def path_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path))).lower()


def default_output_dir() -> Path:
    # 打包成单文件 EXE 后，__file__ 位于临时解压目录 _MEIxxxx；输出目录不能放那里。
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "decrypted"
    return Path(__file__).resolve().parent / "decrypted"


def resource_path(name: str) -> Path:
    """获取随 EXE 一同打包的资源；源码方式运行时取脚本同目录。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        bundled = Path(getattr(sys, "_MEIPASS")) / name
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent / name


def apply_window_icon(root: tk.Tk) -> None:
    """设置平面版工具图标（Windows 窗口/任务栏图标）。"""
    for candidate in (resource_path("app_icon.ico"), Path(__file__).resolve().parent / "app_icon.ico"):
        try:
            if candidate.is_file():
                root.iconbitmap(default=str(candidate))
                return
        except Exception:
            pass


def expand_inputs(items: List[Path], recursive: bool = True) -> List[Path]:
    files: List[Path] = []
    seen = set()
    for item in items:
        item = Path(item)
        if not item.exists():
            continue
        if item.is_dir():
            iterator = item.rglob("*") if recursive else item.glob("*")
            candidates = sorted(p for p in iterator if p.is_file() and p.suffix.lower() in MODEL_SUFFIXES)
        elif item.is_file() and item.suffix.lower() in MODEL_SUFFIXES:
            candidates = [item]
        else:
            continue
        for p in candidates:
            key = path_key(p)
            if key not in seen:
                seen.add(key)
                files.append(p)
    return files


class O3DGui:
    def __init__(self, root: tk.Tk, initial_items: List[str]):
        self.root = root
        self.root.title(f"OMSI 12TM 解密工具  v{TOOL_VERSION}")
        self.root.geometry("900x680")
        self.root.minsize(760, 560)
        self.items: List[Path] = []
        self.queue: "queue.Queue[tuple]" = queue.Queue()
        self.worker: Optional[threading.Thread] = None
        self.output_dir_var = tk.StringVar(value=str(default_output_dir()))
        self.obj_var = tk.BooleanVar(value=False)
        self.recursive_var = tk.BooleanVar(value=True)
        self.status_var = tk.StringVar(value="请选择 .12tm 文件或包含模型的文件夹。")
        self._build_ui()
        if initial_items:
            self._add_paths([Path(x) for x in initial_items])
        self._refresh_list()
        self.root.after(80, self._poll_queue)

    def _build_ui(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("vista")
        except tk.TclError:
            pass
        default_font = ("Microsoft YaHei UI", 10)
        self.root.option_add("*Font", default_font)

        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(header, text="OMSI 12TM 解密工具 · O3D 分支", font=("Microsoft YaHei UI", 17, "bold")).pack(side="left")
        ttk.Label(header, text=f"  v{TOOL_VERSION}", foreground="#666").pack(side="left", anchor="s", pady=(6, 0))

        ttk.Label(
            outer,
            text="专用于 .12tm 模型（O3D v7、非零 key、变换块前置，例如 Yutong C12 Pro），同时兼容普通 .o3d。恢复为明文 .o3d，原文件不变。",
            wraplength=840, foreground="#333",
        ).pack(fill="x", pady=(6, 8))

        list_frame = ttk.LabelFrame(outer, text="待处理的模型（处理完成后自动从列表移除；失败的会保留）", padding=8)
        list_frame.pack(fill="both", expand=True)

        self.listbox = tk.Listbox(list_frame, selectmode="extended", activestyle="none", height=8)
        sb = ttk.Scrollbar(list_frame, orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<Delete>", lambda _e: self._remove_selected())

        # 横向按钮条放在列表下方
        btns = ttk.Frame(outer)
        btns.pack(fill="x", pady=(6, 6))
        ttk.Button(btns, text="添加文件…", command=self._add_files).pack(side="left")
        ttk.Button(btns, text="添加文件夹…", command=self._add_folder).pack(side="left", padx=(6, 0))
        ttk.Button(btns, text="移除所选", command=self._remove_selected).pack(side="left", padx=(6, 0))
        ttk.Button(btns, text="清空列表", command=self._clear).pack(side="left", padx=(6, 0))
        self.count_label = ttk.Label(btns, text="0 个模型待处理", foreground="#666")
        self.count_label.pack(side="right")

        out_frame = ttk.LabelFrame(outer, text="输出位置", padding=8)
        out_frame.pack(fill="x", pady=(0, 6))
        ttk.Entry(out_frame, textvariable=self.output_dir_var).pack(side="left", fill="x", expand=True)
        ttk.Button(out_frame, text="浏览…", command=self._choose_outdir).pack(side="left", padx=(6, 0))
        ttk.Button(out_frame, text="打开", command=self._open_outdir).pack(side="left", padx=(6, 0))

        opts = ttk.Frame(outer)
        opts.pack(fill="x", pady=(0, 6))
        ttk.Checkbutton(
            opts, text="同时导出 OBJ + MTL（可选；12TM 内嵌材质多为占位贴图，一般只看几何时不用勾）",
            variable=self.obj_var,
        ).pack(anchor="w")
        ttk.Checkbutton(opts, text="添加文件夹时包含子文件夹", variable=self.recursive_var).pack(anchor="w", pady=(3, 0))

        action = ttk.Frame(outer)
        action.pack(fill="x", pady=(4, 6))
        self.start_btn = ttk.Button(action, text="开始解密", command=self._start)
        self.start_btn.pack(side="left")
        self.progress = ttk.Progressbar(action, mode="determinate", maximum=1.0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(10, 8))
        ttk.Label(action, textvariable=self.status_var, width=34).pack(side="left")

        log_frame = ttk.LabelFrame(outer, text="处理记录", padding=6)
        log_frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_frame, height=8, state="disabled", wrap="word", relief="flat")
        log_sb = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=log_sb.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_sb.pack(side="right", fill="y")

        ttk.Label(
            outer, text="提示：转换成功的条目会自动从列表消失；失败的条目会保留，可修正后重试。请保留原文件备份。",
            foreground="#666",
        ).pack(fill="x", pady=(6, 0))

    # ---- 文件列表 ----
    def _add_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="选择 OMSI .12tm / .o3d 文件",
            filetypes=[("OMSI 12TM / O3D 模型", "*.12tm *.o3d"), ("12TM 模型", "*.12tm"),
                       ("OMSI O3D", "*.o3d"), ("所有文件", "*.*")],
        )
        if paths:
            self._add_paths([Path(x) for x in paths])

    def _add_folder(self) -> None:
        folder = filedialog.askdirectory(title="选择包含 .12tm / .o3d 的文件夹", mustexist=True)
        if folder:
            self._add_paths([Path(folder)])

    def _add_paths(self, paths: List[Path]) -> None:
        existing = {path_key(x) for x in self.items}
        added = 0
        found = expand_inputs(paths, recursive=bool(self.recursive_var.get()))
        for p in found:
            key = path_key(p)
            if key in existing:
                continue
            existing.add(key)
            self.items.append(p)
            added += 1
        if added:
            self._refresh_list()
            self._log(f"添加了 {added} 个 .12tm / .o3d 文件。")
        elif paths:
            self._log("没有找到可添加的 .12tm / .o3d 文件（或已在列表中）。")

    def _refresh_list(self) -> None:
        self.listbox.delete(0, "end")
        for p in self.items:
            self.listbox.insert("end", str(p))
        self.count_label.config(text=f"{len(self.items)} 个模型待处理")

    def _remove_selected(self) -> None:
        for idx in reversed(self.listbox.curselection()):
            if 0 <= idx < len(self.items):
                del self.items[idx]
        self._refresh_list()

    def _remove_item(self, path: str) -> None:
        key = path_key(Path(path))
        before = len(self.items)
        self.items = [p for p in self.items if path_key(p) != key]
        if len(self.items) != before:
            self._refresh_list()

    def _clear(self) -> None:
        self.items.clear()
        self._refresh_list()
        self.status_var.set("列表已清空。")

    def _choose_outdir(self) -> None:
        d = filedialog.askdirectory(title="选择输出文件夹", initialdir=self.output_dir_var.get() or str(Path.cwd()))
        if d:
            self.output_dir_var.set(d)

    def _open_outdir(self) -> None:
        d = Path(self.output_dir_var.get()).expanduser()
        try:
            d.mkdir(parents=True, exist_ok=True)
            if hasattr(os, "startfile"):
                os.startfile(str(d))  # type: ignore[attr-defined]
            else:
                messagebox.showinfo("输出位置", str(d))
        except OSError as exc:
            messagebox.showerror("无法打开", str(exc))

    def _log(self, text: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    # ---- 后台任务 ----
    def _start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        # 列表现在只保存模型文件；这里仍兼容旧状态中可能残留的文件夹条目。
        files = expand_inputs(self.items, recursive=True)
        if len(files) != len(self.items):
            self.items = files
            self._refresh_list()
        if not files:
            messagebox.showinfo("没有模型", "请先添加 .12tm / .o3d 文件，或包含模型的文件夹。")
            return
        out_dir = Path(self.output_dir_var.get().strip() or str(default_output_dir())).expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            messagebox.showerror("输出位置不可用", f"{out_dir}\n{exc}")
            return

        self.start_btn.config(state="disabled")
        self.progress["value"] = 0.0
        self.progress["maximum"] = len(files)
        self.status_var.set(f"正在处理 0 / {len(files)} …")
        export_obj_enabled = bool(self.obj_var.get())
        self.worker = threading.Thread(
            target=self._work, args=(files, out_dir, export_obj_enabled), daemon=True
        )
        self.worker.start()

    def _work(self, files: List[Path], out_dir: Path, export_obj_enabled: bool) -> None:
        done = 0
        failed = 0
        decrypted = 0
        for src in files:
            try:
                raw = src.read_bytes()
                res = decrypt_bytes(raw)
                dest = unique_available(out_dir / (src.stem + ".decrypted.o3d"))
                dest.write_bytes(res.output)
                obj_line = ""
                if export_obj_enabled:
                    names = [m.get("texture", "") for m in res.info_before.get("materials", [])]
                    tex_dir = find_texture_dir(src, names)
                    obj_path = unique_available(dest.with_suffix(".obj"))
                    obj = export_obj(
                        res.output, obj_path, texture_dir=tex_dir,
                        copy_textures=True, overwrite=True, source_name=src.name,
                    )
                    obj_line = f"；OBJ {obj['vertices']} v / {obj['triangles']} f"
                if res.changed:
                    decrypted += 1
                    self.queue.put(("log", f"已解密  {src.name}  →  {dest.name}{obj_line}  [已从列表移除]"))
                else:
                    self.queue.put(("log", f"无需解密（{res.status}）  {src.name}  →  {dest.name}{obj_line}  [已从列表移除]"))
                self.queue.put(("converted", str(src)))
            except Exception as exc:  # 单文件失败继续处理其他文件
                failed += 1
                self.queue.put(("log", f"失败（保留在列表中）  {src}\n        {exc}"))
            done += 1
            self.queue.put(("progress", done, len(files)))
        self.queue.put(("done", decrypted, failed, len(files), str(out_dir)))

    def _poll_queue(self) -> None:
        try:
            while True:
                msg = self.queue.get_nowait()
                kind = msg[0]
                if kind == "log":
                    self._log(msg[1])
                elif kind == "converted":
                    self._remove_item(msg[1])
                elif kind == "progress":
                    done, total = msg[1], msg[2]
                    self.progress["value"] = done
                    self.status_var.set(f"正在处理 {done} / {total} …")
                elif kind == "done":
                    decrypted, failed, total, out_dir = msg[1:]
                    self.start_btn.config(state="normal")
                    self.status_var.set(f"完成：{decrypted} 已解密，{failed} 失败")
                    self._log(f"全部完成：共 {total} 个，已解密 {decrypted}，失败 {failed}。输出：{out_dir}")
                    if failed:
                        messagebox.showwarning("处理完成（有失败）", f"已处理 {total - failed} 个，失败 {failed} 个。\n成功的条目已自动从列表移除，失败的条目仍保留在列表中。\n\n输出文件夹：\n{out_dir}")
                    else:
                        messagebox.showinfo("处理完成", f"已处理 {total} 个 O3D 文件，其中解密 {decrypted} 个。\n所有已完成的条目都已自动从列表移除。\n\n输出文件夹：\n{out_dir}")
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)


def main() -> None:
    try:
        if os.name == "nt":
            # 高 DPI 下保持界面清晰（失败也无妨）
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
    except Exception:
        pass
    root = tk.Tk()
    apply_window_icon(root)
    O3DGui(root, sys.argv[1:])
    root.mainloop()


if __name__ == "__main__":
    main()
