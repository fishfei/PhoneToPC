# -*- coding: utf-8 -*-
"""手机传电脑 · 跨平台精简桌面端（Windows / macOS）。

打开即单窗口：选择保存文件夹、显示手机访问地址与二维码、查看传输记录。
全部在局域网本地完成，不连接任何外部服务器。
"""
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, _HERE)
if not getattr(sys, "frozen", False):
    for _extra in (os.path.join(_ROOT, ".build_deps"), os.path.join(_ROOT, "deps")):
        if os.path.isdir(_extra) and _extra not in sys.path:
            sys.path.insert(0, _extra)
from server import TransferServer, format_size, get_lan_ips  # noqa: E402
import heic_convert  # noqa: E402

APP_NAME = "手机传电脑"
if sys.platform == "darwin":
    CONFIG_DIR = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "PhoneToPC")
elif sys.platform.startswith("win"):
    CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PhoneToPC")
else:
    CONFIG_DIR = os.path.join(
        os.environ.get("XDG_CONFIG_HOME", os.path.join(os.path.expanduser("~"), ".config")),
        "PhoneToPC")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "app.log")

BLUE = "#2563eb"
BLUE_DARK = "#1d4ed8"
INK = "#16243b"
MUTED = "#64748b"
LINE = "#e2e8f0"
BG = "#f1f5f9"
GREEN = "#16a34a"
RED = "#dc2626"

def ui_font(size=10, bold=False):
    """按操作系统选择中文字体。"""
    if sys.platform == "darwin":
        family = "PingFang SC"
    elif sys.platform.startswith("win"):
        family = "Microsoft YaHei UI"
    else:
        family = "DejaVu Sans"
    return (family, size, "bold") if bold else (family, size)


FONT = ui_font(10)
FONT_BOLD = ui_font(10, True)


def log_error(msg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def resource_path(rel):
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, rel)


def default_save_dir():
    desktop = os.path.join(os.path.expanduser("~"), "Desktop")
    if os.path.isdir(desktop):
        return os.path.join(desktop, "手机传来的文件")
    return os.path.join(os.path.expanduser("~"), "手机传来的文件")


def load_config():
    cfg = {"save_dir": default_save_dir(), "download_dir": "", "port": 8899}
    try:
        if os.path.isfile(CONFIG_PATH):
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("save_dir"), str) and data["save_dir"].strip():
                cfg["save_dir"] = data["save_dir"].strip()
            if isinstance(data.get("download_dir"), str) and data["download_dir"].strip():
                cfg["download_dir"] = data["download_dir"].strip()
            if str(data.get("port", "")).isdigit():
                port = int(data["port"])
                if 1 <= port <= 65535:
                    cfg["port"] = port
    except Exception as e:
        log_error("读取配置失败: %s" % e)
    if not cfg["download_dir"]:
        cfg["download_dir"] = cfg["save_dir"]
    return cfg


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_error("保存配置失败: %s" % e)


def make_qr_image(text, size=165):
    """按整数像素逐模块绘制高对比度二维码，避免缩放模糊导致无法扫码。"""
    try:
        import qrcode
        from PIL import Image, ImageDraw, ImageTk
        qr = qrcode.QRCode(version=None, box_size=1, border=4,
                           error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(text)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        n = len(matrix)
        scale = max(3, size // n)
        pixel_size = n * scale
        img = Image.new("RGB", (pixel_size, pixel_size), (255, 255, 255))
        draw = ImageDraw.Draw(img)
        for y in range(n):
            row = matrix[y]
            for x in range(n):
                if row[x]:
                    x0, y0 = x * scale, y * scale
                    draw.rectangle((x0, y0, x0 + scale - 1, y0 + scale - 1), fill=(0, 0, 0))
        return ImageTk.PhotoImage(img)
    except Exception as e:
        log_error("生成二维码失败: %s" % e)
        return None


class App(object):
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.server = None
        self.events = queue.Queue()
        self.qr_photo = None
        self.qr_text = ""
        self.current_address = ""
        self.records = []
        self.active_rows = {}

        root.title(APP_NAME)
        root.geometry("600x886")
        root.minsize(560, 750)
        root.configure(bg=BG)

        self._style()
        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(180, self._poll_events)
        self.root.after(120, self._auto_start)

    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("TEntry", padding=(8, 6), relief="flat", fieldbackground="#ffffff")
        st.configure("Treeview", rowheight=26, font=FONT, background="#ffffff",
                     fieldbackground="#ffffff", borderwidth=0)
        st.configure("Treeview.Heading", font=FONT_BOLD, background="#f8fafc",
                     foreground=MUTED, relief="flat", padding=(6, 6))
        st.map("Treeview.Heading", background=[("active", "#f1f5f9")])

    def _card(self, parent, padx=16, pady=(0, 12)):
        frame = tk.Frame(parent, bg="#ffffff", highlightbackground=LINE,
                         highlightthickness=1, bd=0)
        frame.pack(fill="x", padx=padx, pady=pady)
        return frame

    def _build_ui(self):
        # 底部状态栏先.pack，保证任何窗口尺寸下都不会被挤掉
        bottom = tk.Frame(self.root, bg="#ffffff", highlightbackground=LINE,
                          highlightthickness=1, height=38)
        bottom.pack(fill="x", side="bottom")
        bottom.pack_propagate(False)
        self.hint_var = tk.StringVar(value="首次运行如弹出防火墙提示，请选择「允许访问」")
        tk.Label(bottom, textvariable=self.hint_var, bg="#ffffff", fg=MUTED,
                 font=ui_font(9), anchor="w").pack(
            side="left", padx=14, fill="x", expand=True)

        # 顶部蓝色标题区
        header = tk.Frame(self.root, bg=BLUE, height=104)
        header.pack(fill="x")
        header.pack_propagate(False)
        inner = tk.Frame(header, bg=BLUE)
        inner.pack(fill="both", expand=True, padx=18, pady=16)

        top = tk.Frame(inner, bg=BLUE)
        top.pack(fill="x")
        tk.Label(top, text=APP_NAME, bg=BLUE, fg="#ffffff",
                 font=ui_font(16, True)).pack(side="left")
        self.status_lbl = tk.Label(top, text="● 准备中", bg=BLUE, fg="#dbeafe", font=FONT_BOLD)
        self.status_lbl.pack(side="right")
        tk.Label(inner, text="手机与电脑连接同一 Wi-Fi，用手机浏览器打开下方地址即可传文件",
                 bg=BLUE, fg="#e0ecff", font=ui_font(9)).pack(anchor="w", pady=(8, 0))

        # 顶部操作栏：关键按钮统一放在这里，和「清空记录」同一排，始终可见
        toolbar = tk.Frame(self.root, bg="#ffffff", highlightbackground=LINE,
                           highlightthickness=1, height=50)
        toolbar.pack(fill="x", pady=(10, 0))
        toolbar.pack_propagate(False)
        tbtns = tk.Frame(toolbar, bg="#ffffff")
        tbtns.pack(side="left", padx=14)
        self.toggle_btn = tk.Button(tbtns, text="停止服务", command=self.toggle_service,
                                    font=FONT_BOLD, bg=BLUE, fg="#ffffff",
                                    activebackground=BLUE_DARK, activeforeground="#ffffff",
                                    relief="flat", cursor="hand2", padx=16, pady=6)
        self.toggle_btn.pack(side="left")
        self.heic_btn = tk.Button(tbtns, text="HEIC 转 JPG", command=self.heic_convert_action,
                                  font=FONT_BOLD, bg="#eff6ff", fg=BLUE_DARK,
                                  activebackground="#dbeafe", activeforeground=BLUE_DARK,
                                  relief="flat", cursor="hand2", padx=14, pady=6)
        self.heic_btn.pack(side="left", padx=(8, 0))
        tk.Button(tbtns, text="清空记录", command=self.clear_records, font=FONT,
                  bg="#f1f5f9", fg=INK, activebackground="#e2e8f0", activeforeground=INK,
                  relief="flat", cursor="hand2", padx=14, pady=6).pack(side="left", padx=(8, 0))
        tk.Label(toolbar, text="HEIC 转 JPG 后自动删除原 HEIC", bg="#ffffff", fg=MUTED,
                 font=ui_font(9), anchor="e").pack(
            side="right", padx=14, fill="x", expand=True)

        # 设置卡片
        card1 = self._card(self.root, pady=(14, 10))
        tk.Label(card1, text="上传文件保存在", bg="#ffffff", fg=INK, font=FONT_BOLD).pack(anchor="w", padx=14, pady=(12, 6))
        row = tk.Frame(card1, bg="#ffffff")
        row.pack(fill="x", padx=14)
        self.dir_var = tk.StringVar(value=self.cfg["save_dir"])
        self.dir_entry = ttk.Entry(row, textvariable=self.dir_var, font=FONT)
        self.dir_entry.pack(side="left", fill="x", expand=True, ipady=2)
        tk.Button(row, text="浏览…", command=self.choose_dir, font=FONT, bg="#eff6ff",
                  fg=BLUE_DARK, activebackground="#dbeafe", activeforeground=BLUE_DARK,
                  relief="flat", cursor="hand2", padx=12, pady=5).pack(side="right", padx=(8, 0))
        tk.Button(row, text="打开文件夹", command=self.open_folder, font=FONT, bg="#f1f5f9",
                  fg=INK, activebackground="#e2e8f0", activeforeground=INK,
                  relief="flat", cursor="hand2", padx=10, pady=5).pack(side="right", padx=(8, 0))

        # 手机端可浏览并下载文件的根目录（例如剪辑输出文件夹）
        drow = tk.Frame(card1, bg="#ffffff")
        drow.pack(fill="x", padx=14, pady=(10, 0))
        tk.Label(drow, text="手机可下载", bg="#ffffff", fg=INK, font=FONT_BOLD,
                 width=9, anchor="w").pack(side="left")
        self.download_dir_var = tk.StringVar(value=self.cfg["download_dir"])
        dentry = ttk.Entry(drow, textvariable=self.download_dir_var, font=FONT)
        dentry.pack(side="left", fill="x", expand=True, padx=(6, 0), ipady=2)
        tk.Button(drow, text="浏览…", command=self.choose_download_dir, font=FONT,
                  bg="#eff6ff", fg=BLUE_DARK, activebackground="#dbeafe",
                  activeforeground=BLUE_DARK, relief="flat", cursor="hand2",
                  padx=10, pady=4).pack(side="right", padx=(8, 0))
        tk.Button(drow, text="同保存目录", command=self.download_dir_follows_save,
                  font=ui_font(9), bg="#f1f5f9", fg=INK, activebackground="#e2e8f0",
                  relief="flat", cursor="hand2", padx=8, pady=4).pack(side="right")

        prow = tk.Frame(card1, bg="#ffffff")
        prow.pack(fill="x", padx=14, pady=(10, 12))
        tk.Label(prow, text="访问端口", bg="#ffffff", fg=MUTED, font=FONT).pack(side="left")
        vcmd = (self.root.register(self._validate_port), "%P")
        self.port_var = tk.StringVar(value=str(self.cfg["port"]))
        self.port_entry = ttk.Entry(prow, textvariable=self.port_var, width=7,
                                    font=FONT, validate="key", validatecommand=vcmd)
        self.port_entry.pack(side="left", padx=(10, 8), ipady=1)
        self.port_entry.bind("<FocusOut>", lambda e: self._port_changed())
        self.port_entry.bind("<Return>", lambda e: self._port_changed())
        tk.Label(prow, text="配置自动保存；手机仅能访问下载目录及子文件夹", bg="#ffffff", fg=MUTED,
                 font=ui_font(9)).pack(side="left")

        # 访问地址卡片
        card2 = self._card(self.root, pady=(0, 10))
        tk.Label(card2, text="手机访问地址（扫码或手动输入）", bg="#ffffff", fg=INK,
                 font=FONT_BOLD).pack(anchor="w", padx=14, pady=(12, 8))
        addr_row = tk.Frame(card2, bg="#ffffff")
        addr_row.pack(fill="x", padx=14, pady=(0, 12))

        qr_box = tk.Frame(addr_row, bg="#ffffff", highlightbackground=LINE,
                          highlightthickness=1, padx=6, pady=6)
        qr_box.pack(side="left", padx=(0, 14))
        self.qr_label = tk.Label(qr_box, text="二维码", bg="#ffffff", fg=MUTED,
                                 cursor="hand2", relief="flat")
        self.qr_label.pack()
        self.qr_label.bind("<Button-1>", lambda e: self.show_qr_zoom())

        right = tk.Frame(addr_row, bg="#ffffff")
        right.pack(side="left", fill="both", expand=True)
        self.addr_var = tk.StringVar(value="服务未启动")
        self.addr_lbl = tk.Label(right, textvariable=self.addr_var, bg="#ffffff", fg=BLUE_DARK,
                                 font=ui_font(12, True), anchor="w")
        self.addr_lbl.pack(fill="x", anchor="w")
        self.other_var = tk.StringVar(value="")
        tk.Label(right, textvariable=self.other_var, bg="#ffffff", fg=MUTED,
                 font=ui_font(8), anchor="w", justify="left",
                 wraplength=340).pack(fill="x", anchor="w", pady=(3, 8))
        btns = tk.Frame(right, bg="#ffffff")
        btns.pack(anchor="w")
        tk.Button(btns, text="复制地址", command=self.copy_address, font=FONT,
                  bg="#eff6ff", fg=BLUE_DARK, activebackground="#dbeafe",
                  relief="flat", cursor="hand2", padx=11, pady=4).pack(side="left")
        tk.Button(btns, text="在电脑打开", command=self.open_page, font=FONT,
                  bg="#f1f5f9", fg=INK, activebackground="#e2e8f0",
                  relief="flat", cursor="hand2", padx=11, pady=4).pack(side="left", padx=(8, 0))

        # 传输记录卡片
        card3 = self._card(self.root, pady=(0, 10))
        rec_top = tk.Frame(card3, bg="#ffffff")
        rec_top.pack(fill="x", padx=14, pady=(10, 6))
        tk.Label(rec_top, text="传输记录", bg="#ffffff", fg=INK, font=FONT_BOLD).pack(side="left")
        tk.Label(rec_top, text="最新在上", bg="#ffffff", fg=MUTED,
                 font=ui_font(9)).pack(side="right")

        tree_frame = tk.Frame(card3, bg="#ffffff")
        tree_frame.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.tree = ttk.Treeview(tree_frame, columns=("time", "name", "size", "status"),
                                 show="headings", height=6)
        for col, title, width, anchor in [
            ("time", "时间", 64, "center"),
            ("name", "文件名", 240, "w"),
            ("size", "大小", 76, "e"),
            ("status", "状态", 100, "center"),
        ]:
            self.tree.heading(col, text=title)
            self.tree.column(col, width=width, anchor=anchor,
                             stretch=(col == "name"), minwidth=50)
        self.tree.tag_configure("active", foreground=BLUE_DARK)
        self.tree.tag_configure("done", foreground=GREEN)
        sb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    def _validate_port(self, value):
        return value == "" or (value.isdigit() and len(value) <= 5)

    def _auto_start(self):
        self.start_service()

    def choose_dir(self):
        chosen = filedialog.askdirectory(title="选择文件保存文件夹",
                                         initialdir=self.dir_var.get() or default_save_dir())
        if not chosen:
            return
        self.dir_var.set(os.path.normpath(chosen))
        self.cfg["save_dir"] = os.path.normpath(chosen)
        save_config(self.cfg)
        if self.server and self.server.running:
            self.start_service()

    def choose_download_dir(self):
        chosen = filedialog.askdirectory(title="选择手机可浏览/下载的文件夹",
                                         initialdir=self.download_dir_var.get()
                                         or self.cfg["save_dir"])
        if not chosen:
            return
        self.download_dir_var.set(os.path.normpath(chosen))
        self.cfg["download_dir"] = os.path.normpath(chosen)
        save_config(self.cfg)
        if self.server and self.server.running:
            self.start_service()

    def download_dir_follows_save(self):
        folder = os.path.normpath(self.dir_var.get().strip() or self.cfg["save_dir"])
        self.download_dir_var.set(folder)
        self.cfg["download_dir"] = folder
        save_config(self.cfg)
        if self.server and self.server.running:
            self.start_service()
        self.hint_var.set("手机可下载目录已同步为：" + folder)

    def open_folder(self):
        folder = os.path.normpath(self.dir_var.get().strip() or self.cfg["save_dir"])
        try:
            os.makedirs(folder, exist_ok=True)
            if sys.platform.startswith("win"):
                os.startfile(folder)  # Windows 资源管理器
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])  # macOS Finder
            else:
                subprocess.Popen(["xdg-open", folder])
        except Exception as e:
            messagebox.showerror(APP_NAME, "无法打开文件夹：%s" % e)

    def _port_changed(self):
        raw = self.port_var.get().strip()
        if not raw.isdigit() or not (1 <= int(raw) <= 65535):
            self.port_var.set(str(self.cfg["port"]))
            return
        port = int(raw)
        if port == self.cfg["port"]:
            return
        self.cfg["port"] = port
        save_config(self.cfg)
        if self.server and self.server.running:
            self.start_service()

    def _set_status(self, running, text=""):
        if running:
            self.status_lbl.config(text="● 服务运行中", fg="#dcfce7")
            self.toggle_btn.config(text="停止服务", bg="#475569", activebackground="#334155")
        else:
            self.status_lbl.config(text="● 服务已停止", fg="#fecaca")
            self.toggle_btn.config(text="启动服务", bg=BLUE, activebackground=BLUE_DARK)
        if text:
            self.hint_var.set(text)

    def _update_address(self):
        if not (self.server and self.server.running):
            self.addr_var.set("服务未启动")
            self.other_var.set("点击右下角「启动服务」后显示访问地址")
            self.qr_label.config(image="", text="二维码", bg="#ffffff", fg=MUTED)
            self.qr_photo = None
            self.qr_text = ""
            self.current_address = ""
            return
        addrs = self.server.addresses()
        if not addrs:
            self.addr_var.set("未检测到局域网地址")
            self.other_var.set("请确认电脑已连接 Wi-Fi 或网线")
            self.qr_label.config(image="", text="无网络", bg="#ffffff", fg=MUTED)
            self.qr_photo = None
            self.qr_text = ""
            self.current_address = ""
            return
        self.current_address = addrs[0]
        self.qr_text = addrs[0]
        self.addr_var.set(addrs[0])
        self.other_var.set(("其他地址：" + "  ".join(addrs[1:])) if len(addrs) > 1 else "手机浏览器输入此地址即可访问")
        photo = make_qr_image(addrs[0])
        if photo:
            self.qr_photo = photo
            self.qr_label.config(image=photo, text="", bg="#ffffff")
        else:
            self.qr_label.config(image="", text="扫码不可用", bg="#ffffff", fg=MUTED)

    def start_service(self):
        folder = os.path.normpath(self.dir_var.get().strip())
        if not folder:
            messagebox.showwarning(APP_NAME, "请先选择文件保存文件夹")
            return
        self.cfg["save_dir"] = folder
        download_dir = os.path.normpath(self.download_dir_var.get().strip() or folder)
        self.download_dir_var.set(download_dir)
        self.cfg["download_dir"] = download_dir
        raw_port = self.port_var.get().strip()
        port = int(raw_port) if raw_port.isdigit() else self.cfg["port"]
        self.cfg["port"] = port
        save_config(self.cfg)

        if self.server:
            self.server.stop()
            self.server = None

        html = resource_path(os.path.join("web", "index.html"))
        srv = TransferServer(folder, port, on_event=self.events.put, html_path=html,
                             browse_dir=download_dir)
        ok, msg = srv.start()
        if not ok and "端口" in msg:
            for delta in range(1, 11):
                srv = TransferServer(folder, port + delta, on_event=self.events.put,
                                     html_path=html, browse_dir=download_dir)
                ok, msg = srv.start()
                if ok:
                    self.port_var.set(str(srv.port))
                    self.cfg["port"] = srv.port
                    save_config(self.cfg)
                    msg = "端口 %d 被占用，已自动使用 %d" % (port, srv.port)
                    break
        if ok:
            self.server = srv
            self._set_status(True, msg + " · 保存目录：" + folder + " · 下载目录：" + download_dir)
            self._update_address()
        else:
            self._set_status(False, msg)
            self._update_address()
            messagebox.showerror(APP_NAME, msg)

    def stop_service(self):
        if self.server:
            self.server.stop()
            self.server = None
        self._set_status(False, "服务已停止，配置已保存")
        self._update_address()

    def toggle_service(self):
        if self.server and self.server.running:
            self.stop_service()
        else:
            self.start_service()

    def copy_address(self):
        if not self.current_address:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.current_address)
        self.hint_var.set("已复制地址：" + self.current_address)

    def open_page(self):
        if not self.current_address:
            return
        webbrowser.open(self.current_address + "/")

    def show_qr_zoom(self):
        """弹出大尺寸二维码，便于手机相机远距离扫码。"""
        if not self.qr_text:
            return
        photo = make_qr_image(self.qr_text, size=380)
        if not photo:
            return
        win = tk.Toplevel(self.root)
        win.title("扫码访问")
        win.configure(bg=BG)
        win.geometry("460x530")
        win.resizable(False, False)
        win.transient(self.root)
        tk.Label(win, text="用手机相机扫描此二维码", bg=BG, fg=INK,
                 font=FONT_BOLD).pack(pady=(18, 10))
        box = tk.Frame(win, bg="#ffffff", highlightbackground=LINE,
                       highlightthickness=1, padx=10, pady=10)
        box.pack()
        lbl = tk.Label(box, image=photo, bg="#ffffff", cursor="hand2")
        lbl.pack()
        lbl.bind("<Button-1>", lambda e: win.destroy())
        tk.Label(win, text=self.qr_text, bg=BG, fg=BLUE_DARK,
                 font=FONT_BOLD).pack(fill="x", pady=(14, 0), padx=24)
        tk.Label(win, text="点击二维码或按 Esc 关闭", bg=BG, fg=MUTED,
                 font=ui_font(9)).pack(fill="x", padx=24, pady=(4, 16))
        win.bind("<Escape>", lambda e: win.destroy())
        win._qr_photo = photo  # 保持引用，防止被垃圾回收

    def heic_convert_action(self):
        """一键把保存文件夹中的 HEIC/HEIF 转成 JPG，供剪映导入。"""
        folder = os.path.normpath(self.dir_var.get().strip() or self.cfg["save_dir"])
        files = heic_convert.find_heic_files(folder)
        if not files:
            messagebox.showinfo(APP_NAME, "当前保存文件夹中没有找到 HEIC / HEIF 图片")
            return
        self.heic_btn.config(state="disabled")
        self.hint_var.set("正在转换 %d 张 HEIC 图片…" % len(files))

        def work():
            def progress(idx, total, status, src):
                self.events.put({"type": "heic_progress", "idx": idx,
                                 "total": total, "status": status,
                                 "name": os.path.basename(src)})
            try:
                total, converted, deleted, failures = heic_convert.convert_folder(
                    folder, progress=progress)
                self.events.put({"type": "heic_done", "total": total,
                                 "converted": converted, "deleted": deleted,
                                 "failures": failures})
            except Exception:
                log_error("HEIC 转换失败:\n%s" % traceback.format_exc())
                self.events.put({"type": "heic_done", "error": "内部错误，详情见日志"})

        threading.Thread(target=work, daemon=True).start()

    def clear_records(self):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self.records = []

    def _poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                self._handle_event(ev)
        except queue.Empty:
            pass
        self.root.after(180, self._poll_events)

    def _handle_event(self, ev):
        kind = ev.get("type")
        now = time.strftime("%H:%M:%S")
        if kind == "start":
            iid = self.tree.insert("", 0, values=(
                now, ev["name"], format_size(ev["size"]), "接收中…"))
            self.tree.item(iid, tags=("active",))
            self.active_rows[ev.get("uploadId")] = iid
            self.records.append(iid)
            if len(self.records) > 80:
                old = self.records.pop(0)
                if self.tree.exists(old):
                    self.tree.delete(old)
        elif kind == "done":
            found = self.active_rows.pop(ev.get("uploadId"), None)
            if found and self.tree.exists(found):
                self.tree.item(found, values=(now, ev["name"], format_size(ev["size"]), "已保存"),
                               tags=("done",))
            self.hint_var.set("已保存：%s（%s）" % (ev["name"], format_size(ev["size"])))
        elif kind == "download":
            size = ev.get("size") or 0
            self.tree.insert("", 0, values=(
                now, ev.get("name", "未命名文件"), format_size(size), "已发到手机"))
            self.hint_var.set("已发到手机：%s（%s）" % (ev.get("name", ""), format_size(size)))
        elif kind == "error":
            self.hint_var.set(ev.get("message", "传输出错"))
        elif kind == "heic_progress":
            self.hint_var.set("HEIC 转换 %d/%d：%s（%s）" % (
                ev["idx"], ev["total"], ev["status"], ev["name"]))
        elif kind == "heic_done":
            self.heic_btn.config(state="normal")
            if ev.get("error"):
                self.hint_var.set("HEIC 转换出错：" + ev["error"])
                messagebox.showerror(APP_NAME, "转换出错：" + ev["error"])
                return
            total, converted, deleted = ev["total"], ev["converted"], ev["deleted"]
            failures = ev["failures"]
            msg = ("共 %d 张 HEIC：成功转成 JPG %d 张，已删除原 HEIC %d 个，失败 %d 张。"
                   ) % (total, converted, deleted, len(failures))
            if failures:
                detail = "\n".join("%s：%s" % (n, e) for n, e in failures[:5])
                msg += "\n\n失败示例（原文件已保留）：\n" + detail
            self.hint_var.set("HEIC 转换完成：成功 %d，已删除原文件 %d，失败 %d" % (
                converted, deleted, len(failures)))
            if failures:
                messagebox.showwarning(APP_NAME, msg)
            else:
                messagebox.showinfo(APP_NAME, msg)

    def on_close(self):
        try:
            if self.server:
                self.server.stop()
            save_config(self.cfg)
        finally:
            self.root.destroy()


def main():
    if "--selftest-heic" in sys.argv:
        try:
            sys.exit(0 if heic_convert.selftest() else 1)
        except Exception:
            log_error("HEIC 自检失败:\n%s" % traceback.format_exc())
            sys.exit(1)
    try:
        root = tk.Tk()
        app = App(root)
        root.mainloop()
    except Exception:
        log_error(traceback.format_exc())
        try:
            messagebox.showerror(APP_NAME, "程序启动失败，详情见日志：\n%s" % LOG_PATH)
        except Exception:
            pass


if __name__ == "__main__":
    main()
