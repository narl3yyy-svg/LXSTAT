#!/usr/bin/env python3
"""
LXSTAT - a disk usage analyzer for Linux.

Pure Python 3 standard library (tkinter for the UI). No third-party packages.
Scan drives or folders and see where your storage goes: folder tree,
sunburst and treemap views, file-type breakdown and largest files.
"""

import colorsys
import datetime
import heapq
import math
import operator
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.parse

import tkinter as tk
from tkinter import ttk, font as tkfont, filedialog

APP_NAME = "LXSTAT"
APP_VERSION = "1.2.0"

# --------------------------------------------------------------------------
# Theme
# --------------------------------------------------------------------------
BG = "#0f1116"
SURFACE = "#15181f"
PANEL = "#1a1d25"
PANEL2 = "#21252f"
PANEL3 = "#2a2f3b"
HOVER = "#343a48"
BORDER = "#2a2f3a"
TXT = "#e8eaf0"
MUTED = "#8c95a8"
FAINT = "#5c6578"
ACCENT = "#6d8dff"
ACCENT_HI = "#8aa4ff"
SEL = "#2d4489"
DANGER = "#f0525f"
WARN = "#f5a524"
GOOD = "#3fcf8e"
FOLDER = "#7c9cff"
DIRBG = ("#232836", "#1d212c")
SMALLITEMS = "#3a4152"
MENU_BG = "#1c2029"
MENU_BORDER = "#323847"
ROW_HOVER = "#1f232d"
SEL_BG = "#26325a"
TRACK = "#262b36"
# Branch colors for the sunburst: each top-level slice gets one, its contents get shades.
SUN_PALETTE = ["#6d8dff", "#b07cff", "#ff6f9c", "#ff9466", "#f2c85b", "#5fd39a", "#3cc7c2",
               "#58adff", "#9d8cff", "#e98ad8"]

CATEGORIES = [
    ("Video", "#f2555a", "mp4 mkv avi mov wmv flv webm m4v mpg mpeg ts m2ts mts 3gp vob ogv rmvb"),
    ("Audio", "#ff8c42", "mp3 flac wav ogg opus m4a aac wma aiff aif alac mid midi ape wv mka"),
    ("Images", "#f7c948", "jpg jpeg png gif bmp tiff tif webp svg heic heif cr2 cr3 nef arw dng "
                          "orf rw2 psd xcf kra ico avif exr hdr jxl"),
    ("Archives", "#b66dff", "zip tar gz tgz bz2 xz zst zstd 7z rar lz4 lzma cab tbz2 txz lz z"),
    ("Disk images", "#ff5fa8", "iso img qcow2 vdi vmdk vhd vhdx dmg squashfs snap appimage wim raw"),
    ("Programs & libraries", "#22c3a6", "so a o ko bin exe dll deb rpm msi jar war pyc pyo class "
                                        "elf out dylib lib node wasm flatpak rlib rmeta"),
    ("Code & config", "#4fd17a", "py js mjs cjs ts tsx jsx c h cpp hpp cc hh rs go java kt rb php sh "
                                 "bash zsh fish lua pl swift cs html htm css scss sass less json yaml "
                                 "yml toml xml ini cfg conf md rst sql cmake mk gradle vue svelte ipynb "
                                 "map lock"),
    ("Documents", "#4aa8ff", "pdf doc docx odt rtf txt xls xlsx ods ppt pptx odp csv epub mobi tex "
                             "log djvu"),
    ("Data, games & models", "#8b8dff", "rpf pkg ttpf vpk xnb assets bundle unity3d db sqlite sqlite3 dat bak pak vpk bsa ba2 idx pack mdb parquet arrow "
                                 "h5 hdf5 npy npz pt pth ckpt safetensors gguf ggml onnx tflite "
                                 "cache tmp journal"),
]
OTHER_CAT = ("Other", "#6b7385")
EXT_CAT = {}
for _i, (_n, _c, _exts) in enumerate(CATEGORIES):
    for _e in _exts.split():
        EXT_CAT.setdefault("." + _e, _i)

REAL_FS = {
    "ext2", "ext3", "ext4", "btrfs", "xfs", "vfat", "msdos", "exfat", "ntfs", "ntfs3", "fuseblk",
    "f2fs", "zfs", "jfs", "reiserfs", "hfs", "hfsplus", "apfs", "nfs", "nfs4", "cifs", "smb3",
    "smbfs", "iso9660", "udf", "bcachefs", "nilfs2",
}
PSEUDO_FS = {
    "proc", "sysfs", "devtmpfs", "devpts", "cgroup", "cgroup2", "debugfs", "tracefs",
    "securityfs", "pstore", "bpf", "configfs", "fusectl", "mqueue", "hugetlbfs", "autofs",
    "binfmt_misc", "efivarfs", "rpc_pipefs", "nsfs", "fuse.portal", "fuse.gvfsd-fuse",
    "ramfs", "selinuxfs",
}

# Node flags
F_DIR = 1
F_ERR = 2
F_MOUNT = 4
F_HARDLINK = 8
F_SYMLINK = 16

S = 1.0  # UI scale factor (set at startup)


def px(v):
    return int(round(v * S))


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def human(n):
    n = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or unit == "TiB":
            if unit == "B":
                return "%d B" % n
            return ("%.1f %s" % (n, unit)) if abs(n) < 100 else ("%.0f %s" % (n, unit))
        n /= 1024.0
    return "%.1f PiB" % n


def disp(s):
    """Make a filename safe for Tk (undecodable bytes -> replacement chars)."""
    try:
        s.encode("utf-8")
        return s
    except UnicodeEncodeError:
        return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def ext_of(name):
    i = name.rfind(".")
    if i <= 0 or len(name) - i > 12:
        return ""
    return name[i:].lower()


def cat_of_ext(ext):
    i = EXT_CAT.get(ext)
    return CATEGORIES[i] if i is not None else OTHER_CAT


def fmt_time(t):
    if not t:
        return ""
    d = (time.time() - t) / 86400.0
    if d < 1:
        return "Today"
    if d < 2:
        return "Yesterday"
    if d < 30:
        return "%d days" % int(d)
    try:
        return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError):
        return ""


def trunc_mid(s, n):
    if len(s) <= n:
        return s
    k = (n - 1) // 2
    return s[:k] + "…" + s[-(n - 1 - k):]


def fit_text(font, text, maxw):
    if maxw <= 8:
        return ""
    if font.measure(text) <= maxw:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid] + "…") <= maxw:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + "…") if lo > 0 else ""


def hex_to_rgb(c):
    return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)


def rgb_to_hex(r, g, b):
    return "#%02x%02x%02x" % (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))


def lighten(c, amt):
    r, g, b = hex_to_rgb(c)
    return rgb_to_hex(r + (255 - r) * amt, g + (255 - g) * amt, b + (255 - b) * amt)


def darken(c, amt):
    r, g, b = hex_to_rgb(c)
    return rgb_to_hex(r * (1 - amt), g * (1 - amt), b * (1 - amt))


def mix(c1, c2, t):
    a, b = hex_to_rgb(c1), hex_to_rgb(c2)
    return rgb_to_hex(*(a[i] + (b[i] - a[i]) * t for i in range(3)))


def hls(h, l, s):
    r, g, b = colorsys.hls_to_rgb(h % 1.0, max(0, min(1, l)), max(0, min(1, s)))
    return rgb_to_hex(r * 255, g * 255, b * 255)


def is_light(c):
    r, g, b = hex_to_rgb(c)
    return (0.299 * r + 0.587 * g + 0.114 * b) > 150


def round_rect(canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, **kw)


def popen_detached(args):
    try:
        subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


# --------------------------------------------------------------------------
# Mounts / drives
# --------------------------------------------------------------------------
def _unescape_mount(s):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)


def read_mounts():
    out = []
    try:
        with open("/proc/self/mounts", encoding="utf-8", errors="surrogateescape") as f:
            for line in f:
                p = line.split()
                if len(p) >= 3:
                    out.append((_unescape_mount(p[0]), _unescape_mount(p[1]), p[2]))
    except OSError:
        pass
    return out


def pseudo_mountpoints():
    return {m for d, m, fs in read_mounts() if fs in PSEUDO_FS}


def list_drives():
    labels = {}
    try:
        base = "/dev/disk/by-label"
        for name in os.listdir(base):
            labels[os.path.realpath(os.path.join(base, name))] = re.sub(
                r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), name)
    except OSError:
        pass
    seen = {}
    for dev, mnt, fs in read_mounts():
        if fs not in REAL_FS:
            continue
        if mnt.startswith(("/snap", "/var/snap", "/var/lib/docker", "/run/credentials")):
            continue
        key = dev if dev.startswith("/") else (dev, mnt)
        if key in seen and len(seen[key][1]) <= len(mnt):
            continue
        seen[key] = (dev, mnt, fs)
    drives = []
    for dev, mnt, fs in seen.values():
        try:
            st = os.statvfs(mnt)
        except OSError:
            continue
        total = st.f_blocks * st.f_frsize
        if total <= 0:
            continue
        used = (st.f_blocks - st.f_bfree) * st.f_frsize
        free = st.f_bavail * st.f_frsize
        real = os.path.realpath(dev) if dev.startswith("/") else dev
        label = labels.get(real, "")
        drives.append(dict(dev=dev, mount=mnt, fs=fs, total=total, used=used, free=free,
                           label=label))
    drives.sort(key=lambda d: (d["mount"] != "/", d["mount"]))
    return drives


# --------------------------------------------------------------------------
# Data model + scanner
# --------------------------------------------------------------------------
class Node:
    """Common base. Folders are DirNode, files are the smaller FileNode."""
    __slots__ = ()

    @property
    def is_dir(self):
        return bool(self.flags & F_DIR)

    def path(self):
        parts = []
        n = self
        while n is not None:
            parts.append(n.name)
            n = n.parent
        parts.reverse()
        return os.path.join(*parts)


class DirNode(Node):
    __slots__ = ("name", "parent", "children", "size", "asize", "count", "mtime", "flags")

    def __init__(self, name, parent, size=0, asize=0, mtime=0, flags=F_DIR):
        self.name = name
        self.parent = parent
        self.children = None
        self.size = size      # allocated size on disk (blocks * 512), recursive
        self.asize = asize    # apparent size (st_size), recursive
        self.count = 0        # number of items below (recursive)
        self.mtime = mtime
        self.flags = flags


class FileNode(Node):
    # Files never have children: two fewer slots per file than a folder.
    __slots__ = ("name", "parent", "size", "asize", "mtime", "flags")
    children = None
    count = 0

    def __init__(self, name, parent, size, asize, mtime, flags):
        self.name = name
        self.parent = parent
        self.size = size
        self.asize = asize
        self.mtime = mtime
        self.flags = flags


def teardown(root):
    """Break the parent<->children reference cycles of a tree that is no longer used, so its
    memory is returned right away by reference counting instead of waiting for Python's
    cycle collector (which may not run for a long time with millions of objects)."""
    if root is None:
        return
    stack = [root]
    while stack:
        n = stack.pop()
        kids = n.children
        if kids:
            for c in kids:
                if c.children:
                    stack.append(c)
        if isinstance(n, DirNode):
            n.children = None


def teardown_async(root):
    if root is not None:
        threading.Thread(target=teardown, args=(root,), daemon=True).start()


def is_under(node, anc):
    while node is not None:
        if node is anc:
            return True
        node = node.parent
    return False


def sort_tree(root, apparent, inplace=True):
    """Sort every folder's children largest first. With inplace=False each list is replaced
    by a sorted copy, so another thread reading the live tree never sees a half-sorted
    (temporarily empty) list."""
    key = operator.attrgetter("asize" if apparent else "size")
    stack = [root]
    while stack:
        n = stack.pop()
        kids = n.children
        if kids:
            if inplace:
                kids.sort(key=key, reverse=True)
            else:
                kids = n.children = sorted(kids, key=key, reverse=True)
            for c in kids:
                if c.children:
                    stack.append(c)


def compute_stats(root, apparent, topn=500):
    exts = {}
    heap = []
    cnt = 0
    files = 0
    dirs = 0
    stack = [root]
    while stack:
        n = stack.pop()
        for c in n.children or ():
            if c.flags & F_DIR:
                dirs += 1
                if c.children:
                    stack.append(c)
                continue
            files += 1
            s = c.asize if apparent else c.size
            e = ext_of(c.name)
            r = exts.get(e)
            if r is None:
                exts[e] = [s, 1]
            else:
                r[0] += s
                r[1] += 1
            if len(heap) < topn:
                heapq.heappush(heap, (s, cnt, c))
                cnt += 1
            elif s > heap[0][0]:
                heapq.heapreplace(heap, (s, cnt, c))
                cnt += 1
    largest = [t[2] for t in sorted(heap, key=lambda t: (t[0], t[1]), reverse=True)]
    return {"exts": exts, "largest": largest, "files": files, "dirs": dirs}


class Scanner(threading.Thread):
    def __init__(self, path, cross_fs=False, apparent=False, with_stats=True):
        super().__init__(daemon=True)
        self.path = os.path.abspath(path)
        self.cross_fs = cross_fs
        self.apparent = apparent
        self.with_stats = with_stats
        self.files = 0
        self.dirs = 0
        self.bytes = 0
        self.errors = 0
        self.current = self.path
        self.phase = "Scanning"
        self.cancel = False
        self.cancelled = False
        self.done = False
        self.root = None
        self.stats = None
        self.error = None
        self.t0 = time.time()
        self.elapsed = 0.0

    def run(self):
        try:
            self._scan()
            if self.root is not None:
                self.phase = "Sorting"
                sort_tree(self.root, self.apparent)
                if self.with_stats:
                    self.phase = "Analyzing file types"
                    self.stats = compute_stats(self.root, self.apparent)
        except Exception as e:  # noqa: BLE001 - surface anything to the UI
            self.error = e
        self.elapsed = time.time() - self.t0
        self.done = True

    def _scan(self):
        st = os.lstat(self.path)
        if not stat.S_ISDIR(st.st_mode):
            raise NotADirectoryError(self.path)
        root = DirNode(self.path, None, st.st_blocks * 512, st.st_size, int(st.st_mtime))
        root_dev = st.st_dev
        self.root = root
        pseudo = pseudo_mountpoints() if self.cross_fs else set()
        seen_inodes = set()
        # Most sizes, timestamps and many names repeat across a disk. Sharing one object per
        # distinct value instead of one per file roughly halves memory use.
        ints = {}
        names = {}
        iget = ints.setdefault
        nget = names.setdefault
        S_ISDIR = stat.S_ISDIR
        S_ISLNK = stat.S_ISLNK
        File = FileNode
        Dir = DirNode
        cross = self.cross_fs
        stack = [(root, self.path)]
        while stack:
            if self.cancel:
                self.cancelled = True
                break
            node, p = stack.pop()
            self.current = p
            try:
                it = os.scandir(p)
            except OSError:
                node.flags |= F_ERR
                node.children = []
                self.errors += 1
                continue
            kids = []
            append = kids.append
            lsize = lasize = 0
            nfiles = ndirs = 0
            with it:
                while True:
                    try:
                        e = next(it)
                    except StopIteration:
                        break
                    except OSError:
                        node.flags |= F_ERR
                        self.errors += 1
                        break
                    try:
                        est = e.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    mode = est.st_mode
                    name = e.name
                    name = nget(name, name)
                    mt = int(est.st_mtime)
                    mt = iget(mt, mt)
                    if S_ISDIR(mode):
                        bs = est.st_blocks * 512
                        az = est.st_size
                        n = Dir(name, node, iget(bs, bs), iget(az, az), mt)
                        ndirs += 1
                        if est.st_dev != root_dev:
                            ep = e.path
                            if not cross or ep in pseudo:
                                n.flags |= F_MOUNT
                                n.children = []
                            else:
                                stack.append((n, ep))
                        else:
                            stack.append((n, e.path))
                    else:
                        islnk = S_ISLNK(mode)
                        flags = F_SYMLINK if islnk else 0
                        bs = est.st_blocks * 512
                        az = est.st_size
                        if est.st_nlink > 1 and not islnk:
                            k = (est.st_dev, est.st_ino)
                            if k in seen_inodes:
                                flags |= F_HARDLINK
                                bs = az = 0
                            else:
                                seen_inodes.add(k)
                        n = File(name, node, iget(bs, bs), iget(az, az), mt, flags)
                        nfiles += 1
                    lsize += n.size
                    lasize += n.asize
                    append(n)
            node.children = kids
            cnt = len(kids)
            a = node
            while a is not None:
                a.size += lsize
                a.asize += lasize
                a.count += cnt
                a = a.parent
            self.files += nfiles
            self.dirs += ndirs
            self.bytes += lasize if self.apparent else lsize


# --------------------------------------------------------------------------
# Trash (freedesktop.org spec, same as Dolphin uses)
# --------------------------------------------------------------------------
def _try_trash_dir(trash, path, st):
    files = os.path.join(trash, "files")
    info = os.path.join(trash, "info")
    os.makedirs(files, mode=0o700, exist_ok=True)
    os.makedirs(info, mode=0o700, exist_ok=True)
    if os.stat(files).st_dev != st.st_dev:
        return False
    base = os.path.basename(path.rstrip("/"))
    name = base
    i = 1
    while True:
        info_path = os.path.join(info, name + ".trashinfo")
        try:
            fd = os.open(info_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            i += 1
            stem, ext = os.path.splitext(base)
            name = "%s (%d)%s" % (stem, i, ext)
    date = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    data = "[Trash Info]\nPath=%s\nDeletionDate=%s\n" % (
        urllib.parse.quote(os.fsencode(path), safe=b"/"), date)
    with os.fdopen(fd, "w") as f:
        f.write(data)
    try:
        os.rename(path, os.path.join(files, name))
    except OSError:
        os.unlink(info_path)
        raise
    return True


def move_to_trash(path):
    path = os.path.abspath(path)
    st = os.lstat(path)
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    home_trash = os.path.join(data_home, "Trash")
    try:
        if _try_trash_dir(home_trash, path, st):
            return
    except OSError:
        pass
    # Find top of the mount containing path and use $topdir/.Trash-$uid
    top = os.path.dirname(path)
    while top != "/":
        parent = os.path.dirname(top)
        try:
            if os.lstat(parent).st_dev != st.st_dev:
                break
        except OSError:
            break
        top = parent
    try:
        if _try_trash_dir(os.path.join(top, ".Trash-%d" % os.getuid()), path, st):
            return
    except OSError:
        pass
    for cmd in (["gio", "trash", path], ["kioclient6", "move", path, "trash:/"],
                ["kioclient5", "move", path, "trash:/"]):
        if shutil.which(cmd[0]):
            r = subprocess.run(cmd, capture_output=True)
            if r.returncode == 0 and not os.path.lexists(path):
                return
    raise OSError("Could not move to trash: no writable trash on this filesystem.")


def home_trash_dir():
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(data_home, "Trash")


def trash_dirs():
    """All trash folders of this user: the home trash plus per-drive ones."""
    uid = os.getuid()
    cands = [home_trash_dir()]
    for d in list_drives():
        m = d["mount"]
        cands += [os.path.join(m, ".Trash", str(uid)), os.path.join(m, ".Trash-%d" % uid)]
    out, seen = [], set()
    for c in cands:
        try:
            if not os.path.isdir(c) or os.path.islink(c):
                continue
        except OSError:
            continue
        r = os.path.realpath(c)
        if r not in seen:
            seen.add(r)
            out.append(c)
    return out


def _tree_bytes(path):
    total = 0
    stack = [path]
    while stack:
        p = stack.pop()
        try:
            it = os.scandir(p)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                total += st.st_blocks * 512
                if stat.S_ISDIR(st.st_mode):
                    stack.append(e.path)
    return total


def trash_usage(dirs):
    """(bytes, top-level items) held in the given trash folders."""
    size = items = 0
    for t in dirs:
        files = os.path.join(t, "files")
        try:
            items += len(os.listdir(files))
        except OSError:
            pass
        for sub in ("files", "info", "expunged"):
            size += _tree_bytes(os.path.join(t, sub))
    return size, items


def _force_rmtree(path, errors):
    """rmtree that also handles read-only folders (fixes permissions and retries)."""
    def onexc(func, p, exc):
        if isinstance(exc, PermissionError):
            try:
                os.chmod(os.path.dirname(p), 0o700)
                if func in (os.rmdir, os.unlink, os.remove) or func is getattr(os, "rmdir"):
                    func(p)
                    return
                if os.path.isdir(p):
                    os.chmod(p, 0o700)
                    shutil.rmtree(p, onexc=onexc)
                    return
            except OSError as e2:
                exc = e2
        errors.append("%s: %s" % (p, exc))

    shutil.rmtree(path, onexc=onexc)


def _delete_any(p, errors):
    n = len(errors)
    try:
        if os.path.isdir(p) and not os.path.islink(p):
            try:
                os.chmod(p, 0o700)
            except OSError:
                pass
            _force_rmtree(p, errors)
        else:
            os.unlink(p)
    except OSError as e:
        errors.append("%s: %s" % (p, e))
    return len(errors) == n and not os.path.lexists(p)


def empty_trash(dirs):
    """Permanently delete everything in the given trash folders. Returns error strings.
    A trash entry's .trashinfo is only removed once its file is really gone."""
    errors = []
    for t in dirs:
        files = os.path.join(t, "files")
        info = os.path.join(t, "info")
        try:
            names = os.listdir(files)
        except FileNotFoundError:
            names = []
        except OSError as e:
            errors.append("%s: %s" % (files, e))
            continue
        for name in names:
            if _delete_any(os.path.join(files, name), errors):
                try:
                    os.unlink(os.path.join(info, name + ".trashinfo"))
                except OSError:
                    pass
        # orphaned info entries (no matching file) and KDE's expunged/ leftovers
        try:
            for name in os.listdir(info):
                if name.endswith(".trashinfo") and not os.path.lexists(
                        os.path.join(files, name[:-len(".trashinfo")])):
                    _delete_any(os.path.join(info, name), errors)
        except OSError:
            pass
        exp = os.path.join(t, "expunged")
        try:
            for name in os.listdir(exp):
                _delete_any(os.path.join(exp, name), errors)
        except OSError:
            pass
        try:
            os.unlink(os.path.join(t, "directorysizes"))  # KDE's size cache
        except OSError:
            pass
    return errors


# --------------------------------------------------------------------------
# Widgets
# --------------------------------------------------------------------------
class RoundButton(tk.Canvas):
    def __init__(self, master, text, command=None, kind="default", font=None, padx=14, pady=7,
                 radius=8, bg=None, icon=None):
        self.bgc = bg or master.cget("bg")
        super().__init__(master, highlightthickness=0, bd=0, bg=self.bgc, cursor="hand2")
        self.text = text
        self.icon = icon
        self.command = command
        self.kind = kind
        self.font = font
        self.padx = px(padx)
        self.pady = px(pady)
        self.radius = px(radius)
        self.hover = False
        self.active = False
        self.enabled = True
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonRelease-1>", self._click)
        self._draw()

    def _colors(self):
        if not self.enabled:
            return (PANEL2 if self.kind != "ghost" else self.bgc), FAINT
        k = self.kind
        if k == "primary":
            return (ACCENT_HI if self.hover else ACCENT), "#ffffff"
        if k == "danger":
            return (lighten(DANGER, .12) if self.hover else DANGER), "#ffffff"
        if k == "ghost":
            return (HOVER if self.hover else self.bgc), (TXT if self.hover else MUTED)
        if k == "seg":
            if self.active:
                return ACCENT, "#ffffff"
            return (HOVER if self.hover else self.bgc), (TXT if self.hover else MUTED)
        return (HOVER if self.hover else PANEL3), TXT

    def _draw(self):
        self.delete("all")
        isz = px(16)
        gap = px(8) if self.text else 0
        tw = self.font.measure(self.text) if self.text else 0
        iw = (isz + gap) if self.icon else 0
        w = tw + iw + 2 * self.padx
        h = max(self.font.metrics("linespace"), isz) + 2 * self.pady
        self.configure(width=w, height=h)
        fill, fg = self._colors()
        round_rect(self, 0, 0, w, h, self.radius, fill=fill, outline=fill)
        x = self.padx
        if self.icon:
            draw_icon(self, self.icon, x, (h - isz) / 2.0, isz, fg, bg=fill)
            x += iw
        if self.text:
            self.create_text(x, h / 2, text=self.text, fill=fg, font=self.font, anchor="w")

    def _enter(self, _e):
        self.hover = True
        self._draw()

    def _leave(self, _e):
        self.hover = False
        self._draw()

    def _click(self, e):
        if not self.enabled or self.command is None:
            return
        if 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            self.command()

    def set_active(self, v):
        self.active = v
        self._draw()

    def set_enabled(self, v):
        self.enabled = v
        self.configure(cursor="hand2" if v else "")
        self._draw()

    def set_text(self, t):
        self.text = t
        self._draw()


class Segmented(tk.Frame):
    def __init__(self, master, options, command, font, initial=0):
        super().__init__(master, bg=PANEL3, padx=px(3), pady=px(3))
        self.command = command
        self.btns = []
        for i, o in enumerate(options):
            b = RoundButton(self, o, (lambda i=i: self.set(i, True)), kind="seg", font=font,
                            padx=12, pady=4, radius=6, bg=PANEL3)
            b.pack(side="left", padx=(0 if i == 0 else px(2), 0))
            self.btns.append(b)
        self.index = -1
        self.set(initial, False)

    def set(self, i, fire=True):
        changed = i != self.index
        self.index = i
        for j, b in enumerate(self.btns):
            b.set_active(j == i)
        if fire and changed and self.command:
            self.command(i)


def draw_icon(c, name, x, y, s, color, tags=(), bg=MENU_BG):
    """Small line icons drawn on a canvas. (x, y) is the top-left of an s-by-s box."""
    w = max(1.4, s / 11.0)

    def P(*pts):
        out = []
        for i in range(0, len(pts), 2):
            out.append(x + pts[i] * s)
            out.append(y + pts[i + 1] * s)
        return out

    def line(*pts, **kw):
        c.create_line(*P(*pts), fill=color, width=w, capstyle="round", joinstyle="round",
                      tags=tags, **kw)

    def oval(x0, y0, x1, y1, fill=""):
        c.create_oval(*P(x0, y0, x1, y1), outline=color, width=w, fill=fill, tags=tags)

    if name == "drive":
        line(.14, .30, .86, .30, .86, .72, .14, .72, .14, .30)
        line(.26, .51, .52, .51)
        oval(.68, .47, .76, .55, fill=color)
    elif name == "folder":
        line(.10, .24, .40, .24, .50, .34, .90, .34, .90, .80, .10, .80, .10, .24)
    elif name == "refresh":
        c.create_arc(*P(.18, .18, .82, .82), start=60, extent=270, style="arc", outline=color,
                     width=w, tags=tags)
        line(.56, .08, .68, .24, .50, .33)
    elif name == "trash":
        line(.14, .26, .86, .26)
        line(.38, .26, .40, .13, .60, .13, .62, .26)
        line(.24, .26, .29, .87, .71, .87, .76, .26)
        line(.43, .42, .44, .72)
        line(.57, .42, .56, .72)
    elif name == "sliders":
        for yy, kx in ((.25, .66), (.5, .34), (.75, .58)):
            line(.12, yy, .88, yy)
            oval(kx - .09, yy - .09, kx + .09, yy + .09, fill=bg)
    elif name == "up":
        line(.5, .84, .5, .18)
        line(.24, .43, .5, .17, .76, .43)
    elif name == "open":
        line(.42, .20, .20, .20, .20, .80, .80, .80, .80, .58)
        line(.56, .20, .80, .20, .80, .44)
        line(.80, .20, .46, .54)
    elif name == "chart":
        oval(.14, .14, .86, .86)
        oval(.36, .36, .64, .64)
        line(.5, .14, .5, .36)
    elif name == "copy":
        line(.34, .34, .84, .34, .84, .86, .34, .86, .34, .34)
        line(.20, .66, .16, .66, .16, .14, .66, .14, .66, .20)
    elif name == "x":
        oval(.12, .12, .88, .88)
        line(.36, .36, .64, .64)
        line(.64, .36, .36, .64)
    elif name == "check":
        line(.20, .52, .42, .74, .82, .28)
    elif name == "info":
        oval(.12, .12, .88, .88)
        line(.5, .46, .5, .70)
        oval(.47, .28, .53, .34, fill=color)
    elif name == "home":
        line(.14, .46, .5, .16, .86, .46)
        line(.24, .38, .24, .84, .76, .84, .76, .38)
    elif name == "warn":
        line(.5, .12, .90, .84, .10, .84, .5, .12)
        line(.5, .38, .5, .58)
        oval(.47, .68, .53, .74, fill=color)


class PopupMenu:
    """A dark, canvas-drawn popup menu.

    Tk's own menus use an X11 pointer grab to notice clicks elsewhere. Under Wayland the app
    runs through XWayland, where that grab never sees clicks on Wayland windows, so a Tk menu
    could stay stuck on screen over other apps. This one never takes the focus away from the
    main window and closes as soon as that window loses focus, on any click or scroll in the
    app, on Escape, and when the window moves or is minimized.
    """
    KEYTAG = "LxstatMenuKeys"

    def __init__(self, app):
        self.app = app
        self.root = app.root
        self.win = None
        self.canvas = None
        self.rows = []          # (y0, y1, entry or None for a separator)
        self.active = -1
        self.width = 0
        self._keyw = None
        self._armed = 0.0
        self._poll = None
        self.root.bind_class(self.KEYTAG, "<Key>", self._on_key)
        self.root.bind_all("<ButtonPress>", self._on_any_press, add="+")
        self.root.bind("<FocusOut>", self._on_focus_out, add="+")
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        self.root.bind("<Unmap>", lambda e: self.close(), add="+")
        self._root_geom = None
        self._opening = False
        self.closed_at = 0.0

    def is_open(self):
        return self.win is not None and self.win.winfo_ismapped()

    def _build(self):
        w = tk.Toplevel(self.root)
        w.withdraw()
        w.overrideredirect(True)
        try:
            w.wm_attributes("-type", "popup_menu")   # lets the compositor treat it as a menu
        except tk.TclError:
            pass
        c = tk.Canvas(w, bg=MENU_BG, highlightthickness=1, highlightbackground=MENU_BORDER,
                      highlightcolor=MENU_BORDER, bd=0)
        c.pack(fill="both", expand=True)
        c.bind("<Motion>", self._on_motion)
        c.bind("<Leave>", lambda e: self._set_active(-1))
        c.bind("<ButtonPress>", lambda e: "break")
        c.bind("<ButtonRelease-1>", self._on_release)
        self.win, self.canvas = w, c

    def popup(self, entries, x, y, header=None, anchor_below=None):
        """entries: dicts with label, command, icon, shortcut, danger, check, enabled; or None
        for a separator. (x, y) is the screen position, normally the pointer."""
        self.close()
        if self.win is None:
            self._build()
        c = self.canvas
        f, fs = self.app.f_body, self.app.f_small
        rh, sh, pad = px(32), px(9), px(6)
        has_icons = any(e and (e.get("icon") or e.get("check") is not None) for e in entries)
        tx = px(14) + (px(26) if has_icons else 0)
        wmax = 0
        for e in entries:
            if e:
                wl = f.measure(e["label"])
                ws = fs.measure(e.get("shortcut", "")) + px(28) if e.get("shortcut") else 0
                wmax = max(wmax, wl + ws)
        hw = 0
        if header:
            hw = max(self.app.f_bold.measure(header[0]), fs.measure(header[1]) if len(header) > 1
                     else 0)
        W = max(px(200), tx + wmax + px(18), hw + px(30))
        W = min(W, px(420))
        self.rows = []
        y0 = pad
        if header:
            y0 += px(46) + px(6)
        for e in entries:
            hgt = sh if e is None else rh
            self.rows.append((y0, y0 + hgt, e))
            y0 += hgt
        H = y0 + pad
        self.width, self.height, self.tx = W, H, tx
        self.header = header
        self.active = -1
        self._draw()
        # keep it on the screen
        sw, shh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if anchor_below is not None:
            x, y = anchor_below
        X = x if x + W <= sw - 4 else max(4, x - W)
        Y = y if y + H <= shh - 4 else max(4, y - H)
        self.win.geometry("%dx%d+%d+%d" % (W, H, X, Y))
        self.win.deiconify()
        self.win.lift()
        # read keys without moving the focus (moving it would hide focus loss, see above)
        fw = self.root.focus_get() or self.root
        tags = fw.bindtags()
        if self.KEYTAG not in tags:
            fw.bindtags((self.KEYTAG,) + tags)
        self._keyw = fw
        self._root_geom = (self.root.winfo_rootx(), self.root.winfo_rooty(),
                           self.root.winfo_width(), self.root.winfo_height())
        self._armed = time.time() + 0.15
        # The right-click that opened the menu is still being dispatched and would reach
        # _on_any_press next; ignore presses until that event is done.
        self._opening = True
        self.root.after_idle(self._opened)
        self._poll = self.root.after(250, self._check)

    def _opened(self):
        self._opening = False

    def _draw(self):
        c = self.canvas
        c.delete("all")
        W = self.width
        f, fs = self.app.f_body, self.app.f_small
        if self.header:
            name = fit_text(self.app.f_bold, self.header[0], W - px(28))
            c.create_text(px(14), px(16), text=name, anchor="w", font=self.app.f_bold, fill=TXT)
            if len(self.header) > 1:
                c.create_text(px(14), px(36), text=fit_text(fs, self.header[1], W - px(28)),
                              anchor="w", font=fs, fill=MUTED)
            c.create_line(px(1), px(52), W - px(1), px(52), fill=MENU_BORDER)
        for i, (y0, y1, e) in enumerate(self.rows):
            if e is None:
                m = (y0 + y1) // 2
                c.create_line(px(10), m, W - px(10), m, fill=MENU_BORDER)
                continue
            enabled = e.get("enabled", True)
            danger = e.get("danger")
            hot = i == self.active and enabled
            if hot:
                round_rect(c, px(5), y0 + 1, W - px(5), y1 - 1, px(7),
                           fill=DANGER if danger else ACCENT, outline="")
            fg = "#ffffff" if hot else (FAINT if not enabled else ("#ff8a94" if danger else TXT))
            cy = (y0 + y1) / 2.0
            ic = e.get("icon")
            if e.get("check") is not None:
                if e["check"]:
                    draw_icon(c, "check", px(14), cy - px(8), px(16), fg)
            elif ic:
                draw_icon(c, ic, px(14), cy - px(8), px(16),
                          fg if (hot or danger or not enabled) else MUTED)
            c.create_text(self.tx, cy, text=e["label"], anchor="w", font=f, fill=fg)
            if e.get("shortcut"):
                c.create_text(W - px(14), cy, text=e["shortcut"], anchor="e", font=fs,
                              fill="#dfe5ff" if hot else FAINT)

    def _row_at(self, y):
        for i, (y0, y1, e) in enumerate(self.rows):
            if y0 <= y < y1 and e is not None and e.get("enabled", True):
                return i
        return -1

    def _set_active(self, i):
        if i != self.active:
            self.active = i
            self._draw()

    def _on_motion(self, e):
        self._set_active(self._row_at(e.y))

    def _on_release(self, e):
        i = self._row_at(e.y)
        if i >= 0:
            self._invoke(i)
        return "break"

    def _invoke(self, i):
        entry = self.rows[i][2]
        self.close()
        cmd = entry.get("command")
        if cmd is not None:
            self.root.after_idle(cmd)

    def _on_key(self, e):
        k = e.keysym
        if k == "Escape":
            self.close()
        elif k in ("Down", "Up", "Tab"):
            idx = [i for i, r in enumerate(self.rows) if r[2] is not None and
                   r[2].get("enabled", True)]
            if idx:
                if self.active not in idx:
                    nxt = idx[0] if k != "Up" else idx[-1]
                else:
                    j = idx.index(self.active) + (-1 if k == "Up" else 1)
                    nxt = idx[j % len(idx)]
                self._set_active(nxt)
        elif k in ("Return", "KP_Enter", "space"):
            if self.active >= 0:
                self._invoke(self.active)
        return "break"     # while the menu is open, keys belong to it (Delete must not delete)

    def _on_any_press(self, e):
        if self._opening:
            return
        if self.is_open() and not str(e.widget).startswith(str(self.win)):
            self.close()

    def _on_focus_out(self, _e):
        if self.is_open() and time.time() >= self._armed:
            self.close()

    def _on_root_configure(self, e):
        if e.widget is self.root and self.is_open() and self._root_geom is not None:
            g = (self.root.winfo_rootx(), self.root.winfo_rooty(), self.root.winfo_width(),
                 self.root.winfo_height())
            if g != self._root_geom:
                self.close()

    def _check(self):
        self._poll = None
        if not self.is_open():
            return
        try:
            gone = (self.root.focus_get() is None and time.time() >= self._armed) or \
                self.root.state() != "normal"
        except (tk.TclError, KeyError):
            gone = True
        if gone:
            self.close()
        else:
            self._poll = self.root.after(250, self._check)

    def close(self):
        if self.is_open():
            self.closed_at = time.time()
        if self._poll is not None:
            self.root.after_cancel(self._poll)
            self._poll = None
        kw, self._keyw = self._keyw, None
        if kw is not None:
            try:
                kw.bindtags(tuple(t for t in kw.bindtags() if t != self.KEYTAG))
            except tk.TclError:
                pass
        if self.win is not None:
            try:
                self.win.withdraw()
            except tk.TclError:
                pass
        self.rows = []      # drop the commands, and with them any scan nodes they reference
        self.active = -1

    unpost = close


class SlimScrollbar(tk.Canvas):
    """A thin rounded scrollbar (speaks the same yscrollcommand protocol as Tk's)."""

    def __init__(self, master, command, bg):
        super().__init__(master, width=px(10), bg=bg, highlightthickness=0, bd=0)
        self.command = command
        self.first, self.last = 0.0, 1.0
        self.hover = False
        self._drag = None
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)

    def _hover(self, v):
        self.hover = v
        self._draw()

    def set(self, first, last):
        self.first, self.last = float(first), float(last)
        self._draw()

    def _thumb(self):
        h = self.winfo_height()
        y0, y1 = self.first * h, self.last * h
        if y1 - y0 < px(28):
            y1 = y0 + px(28)
            if y1 > h:
                y0, y1 = h - px(28), h
        return y0, y1

    def _draw(self):
        self.delete("all")
        if self.last - self.first >= 0.999:
            return
        w = self.winfo_width()
        y0, y1 = self._thumb()
        col = "#4a5266" if (self.hover or self._drag) else PANEL3
        p = px(2)
        round_rect(self, p, y0 + p, w - p, y1 - p, (w - 2 * p) / 2.0, fill=col, outline=col)

    def _press(self, e):
        y0, y1 = self._thumb()
        if y0 <= e.y <= y1:
            self._drag = (e.y, self.first)
        else:
            self.command("scroll", 1 if e.y > y1 else -1, "pages")

    def _motion(self, e):
        if self._drag:
            y, f0 = self._drag
            self.command("moveto", f0 + (e.y - y) / max(1, self.winfo_height()))

    def _release(self, _e):
        self._drag = None
        self._draw()


class ListView(tk.Frame):
    """A canvas-drawn list or tree with real size bars, hover rows and a rounded selection.

    It offers the small part of the ttk.Treeview API that LXSTAT uses (insert, delete,
    get_children, item, selection, focus, see, identify_row, heading, column, tag_configure
    and the <<TreeviewSelect>> / <<TreeviewOpen>> events), and only draws the rows on screen.
    """

    def __init__(self, master, app, columns, tree=False):
        super().__init__(master, bg=PANEL)
        self.app = app
        self.is_tree = tree
        self.rh = px(30)
        self.cols = [dict(id="#0", text="", anchor="w", width=px(200), minwidth=px(100),
                          stretch=True, command=None, kind="text", muted=False)]
        for cid in columns:
            self.cols.append(dict(id=cid, text="", anchor="w", width=px(80), minwidth=px(64),
                                  stretch=False, command=None, kind="text", muted=False))
        self.colidx = {c["id"]: i for i, c in enumerate(self.cols)}
        self.items = {"": {"children": [], "open": True, "parent": None, "depth": -1}}
        self.tagfg = {}
        self._flat, self._index = [], {}
        self._dirty = True
        self.top = 0
        self._sel = None
        self._focus = ""
        self._hover = None
        self._hhover = None
        self._bhover = None
        self._cdrag = None
        self._press_col = None
        self.sort_col, self.sort_desc = None, True
        self._see = None
        self._job = None
        self._n = 0
        self._handlers = {}
        self._emit_jobs = set()
        self.head = tk.Canvas(self, height=px(30), bg=PANEL, highlightthickness=0)
        self.head.pack(fill="x", side="top", padx=(0, px(14)))
        wrap = tk.Frame(self, bg=PANEL)
        wrap.pack(fill="both", expand=True)
        self.sb = SlimScrollbar(wrap, self.yview, PANEL)
        self.sb.pack(side="right", fill="y", padx=(px(2), px(2)), pady=(px(2), px(6)))
        self.body = tk.Canvas(wrap, bg=PANEL, highlightthickness=0, takefocus=1)
        self.body.pack(side="left", fill="both", expand=True, pady=(0, px(6)))
        b = self.body
        b.bind("<Configure>", lambda e: self._schedule())
        b.bind("<Motion>", self._on_motion)
        b.bind("<Leave>", lambda e: self._set_hover(None))
        b.bind("<ButtonPress-1>", self._on_click)
        b.bind("<Double-Button-1>", self._on_double)
        b.bind("<Button-4>", lambda e: self.yview("scroll", -3, "units"))
        b.bind("<Button-5>", lambda e: self.yview("scroll", 3, "units"))
        b.bind("<MouseWheel>", lambda e: self.yview("scroll", -3 if e.delta > 0 else 3, "units"))
        for k in ("Up", "Down", "Prior", "Next", "Home", "End", "Left", "Right"):
            b.bind("<%s>" % k, self._on_key)
        h = self.head
        h.bind("<Configure>", lambda e: self._draw_head())
        h.bind("<Motion>", self._on_head_motion)
        h.bind("<Leave>", lambda e: self._cdrag is None and self._set_hhover(None))
        h.bind("<ButtonPress-1>", self._on_head_press)
        h.bind("<B1-Motion>", self._on_head_drag)
        h.bind("<ButtonRelease-1>", self._on_head_release)

    # ---- Treeview-like API
    def bind(self, seq=None, func=None, add=None):
        if seq and seq.startswith("<<"):
            # Virtual events are dispatched here rather than with event_generate: Tk drops
            # those for a window that was only just shown, losing the first selection.
            lst = self._handlers.setdefault(seq, [])
            if not add:
                del lst[:]
            lst.append(func)
            return None
        return self.body.bind(seq, func, "+")

    def _emit(self, seq, now=False):
        ev = tk.Event()
        ev.widget = self

        def fire():
            self._emit_jobs.discard(seq)
            for f in list(self._handlers.get(seq, ())):
                f(ev)

        if now:
            fire()
        elif seq not in self._emit_jobs:       # coalesce, like Treeview does
            self._emit_jobs.add(seq)
            self.after_idle(fire)

    def heading(self, col, text=None, anchor=None, command=None):
        c = self.cols[self.colidx[col]]
        if text is not None:
            c["text"] = text
        if anchor is not None:
            c["anchor"] = anchor
        if command is not None:
            c["command"] = command
        self._draw_head()

    def column(self, col, width=None, minwidth=None, anchor=None, stretch=None, kind=None,
               muted=None):
        c = self.cols[self.colidx[col]]
        for k, v in (("width", width), ("minwidth", minwidth), ("anchor", anchor),
                     ("stretch", stretch), ("kind", kind), ("muted", muted)):
            if v is not None:
                c[k] = v
        if kind == "bar" and minwidth is None:
            c["minwidth"] = max(c["minwidth"], px(110))   # bar + percentage need room
        self._schedule()

    def tag_configure(self, tag, foreground=None):
        self.tagfg[tag] = foreground

    def insert(self, parent, index, iid=None, text="", image=None, values=(), tags=(),
               open=False):
        if iid is None:
            self._n += 1
            iid = "I%d" % self._n
        if isinstance(tags, str):
            tags = (tags,)
        self.items[iid] = {"parent": parent, "children": [], "text": text, "image": image,
                           "values": tuple(values), "tags": tuple(tags), "open": bool(open),
                           "depth": 0}
        sib = self.items[parent]["children"]
        if index == "end":
            sib.append(iid)
        else:
            sib.insert(int(index), iid)
        self._changed()
        return iid

    def delete(self, *iids):
        gone = set()
        parents = set()
        for iid in iids:
            if iid in gone or iid == "" or iid not in self.items:
                continue
            parents.add(self.items[iid]["parent"])
            stack = [iid]
            while stack:
                i = stack.pop()
                gone.add(i)
                stack.extend(self.items[i]["children"])
        if not gone:
            return
        for p in parents:
            if p in self.items and p not in gone:
                self.items[p]["children"] = [c for c in self.items[p]["children"]
                                             if c not in gone]
        for i in gone:
            del self.items[i]
        if self._sel in gone:
            self._sel = None
        if self._focus in gone:
            self._focus = ""
        if self._hover in gone:
            self._hover = None
        self._changed()

    def get_children(self, iid=""):
        return tuple(self.items[iid]["children"])

    def exists(self, iid):
        return iid != "" and iid in self.items

    def item(self, iid, **kw):
        it = self.items[iid]
        if not kw:
            return {"text": it["text"], "values": list(it["values"]), "open": it["open"],
                    "tags": list(it["tags"])}
        if "open" in kw:
            it["open"] = bool(kw["open"])
            self._dirty = True
        if "values" in kw:
            it["values"] = tuple(kw["values"])
        if "text" in kw:
            it["text"] = kw["text"]
        self._schedule()

    def selection(self):
        return (self._sel,) if self._sel else ()

    def selection_set(self, iid, notify=True):
        if isinstance(iid, (list, tuple)):
            iid = iid[0] if iid else None
        if iid is not None and iid not in self.items:
            return
        if iid != self._sel:
            self._sel = iid
            self._schedule()
            if notify:
                self._emit("<<TreeviewSelect>>")

    def selection_remove(self, *iids):
        flat = []
        for i in iids:
            flat.extend(i if isinstance(i, (list, tuple)) else (i,))
        if self._sel in flat:
            self._sel = None
            self._schedule()
            self._emit("<<TreeviewSelect>>")

    def focus(self, iid=None):
        if iid is None:
            return self._focus
        self._focus = iid

    def see(self, iid):
        if iid not in self.items:
            return
        p = self.items[iid]["parent"]
        while p:
            if not self.items[p]["open"]:
                self.items[p]["open"] = True
                self._dirty = True
            p = self.items[p]["parent"]
        self._see = iid
        self._schedule()

    def identify_row(self, y):
        self._ensure_flat()
        i = self.top + int(y // self.rh)
        return self._flat[i] if 0 <= i < len(self._flat) and y >= 0 else ""

    def bbox(self, iid):
        self._ensure_flat()
        i = self._index.get(iid)
        if i is None or i < self.top or (i - self.top) * self.rh > self.body.winfo_height():
            return ""
        return (0, (i - self.top) * self.rh, self.body.winfo_width(), self.rh)

    def yview(self, *args):
        self._ensure_flat()
        n = len(self._flat)
        vis = self._visible()
        if not args:
            return (self.top / n, min(1.0, (self.top + vis) / n)) if n else (0.0, 1.0)
        if args[0] == "moveto":
            self.top = int(round(float(args[1]) * n))
        elif args[0] == "scroll":
            step = int(args[1]) * (max(1, vis - 1) if args[2] == "pages" else 1)
            self.top += step
        self._clamp()
        self._redraw()

    # ---- internals
    def _changed(self):
        self._dirty = True
        self._schedule()

    def _schedule(self):
        if self._job is None:
            self._job = self.after_idle(self._redraw)

    def _visible(self):
        return max(1, self.body.winfo_height() // self.rh)

    def _clamp(self):
        n, vis = len(self._flat), self._visible()
        self.top = max(0, min(self.top, n - vis))

    def _ensure_flat(self):
        if not self._dirty:
            return
        out = []
        items = self.items
        stack = [(c, 0) for c in reversed(items[""]["children"])]
        while stack:
            iid, d = stack.pop()
            it = items[iid]
            it["depth"] = d
            out.append(iid)
            if it["open"] and it["children"]:
                stack.extend((c, d + 1) for c in reversed(it["children"]))
        self._flat = out
        self._index = {iid: i for i, iid in enumerate(out)}
        self._dirty = False

    def _col_x(self, W):
        fixed = sum(c["width"] for c in self.cols if not c["stretch"])
        out, x = [], 0
        for c in self.cols:
            w = c["width"] if not c["stretch"] else max(c["minwidth"], W - fixed)
            out.append((x, x + w))
            x += w
        return out

    def _indent(self, it):
        return px(8) + (it["depth"] * px(18) + px(18) if self.is_tree else 0)

    def _redraw(self):
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        self._ensure_flat()
        c = self.body
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        rh = self.rh
        vis = self._visible()
        if self._see is not None:
            i = self._index.get(self._see)
            self._see = None
            if i is not None and H > 1:
                if i < self.top:
                    self.top = max(0, i - 2)
                elif i >= self.top + vis:
                    self.top = i - vis + 3
        self._clamp()
        xs = self._col_x(W)
        f = self.app.f_body
        fs = self.app.f_small
        items = self._flat
        for r in range(vis + 1):
            i = self.top + r
            if i >= len(items):
                break
            iid = items[i]
            it = self.items[iid]
            y = r * rh
            cy = y + rh / 2.0
            if iid == self._sel:
                round_rect(c, px(4), y + 1, W - px(4), y + rh - 1, px(8), fill=SEL_BG,
                           outline="")
                round_rect(c, px(4), y + px(8), px(7), y + rh - px(8), px(1), fill=ACCENT,
                           outline="")
            elif iid == self._hover:
                round_rect(c, px(4), y + 1, W - px(4), y + rh - 1, px(8), fill=ROW_HOVER,
                           outline="")
            x0, x1 = xs[0]
            ind = x0 + self._indent(it)
            if self.is_tree and it["children"]:
                ax = ind - px(10)
                col = TXT if iid == self._hover else MUTED
                if it["open"]:
                    c.create_line(ax - px(4), cy - px(2), ax, cy + px(2), ax + px(4), cy - px(2),
                                  fill=col, width=max(1.5, px(1.6)), capstyle="round",
                                  joinstyle="round")
                else:
                    c.create_line(ax - px(2), cy - px(4), ax + px(2), cy, ax - px(2), cy + px(4),
                                  fill=col, width=max(1.5, px(1.6)), capstyle="round",
                                  joinstyle="round")
            tx = ind
            img = it["image"]
            if img:
                c.create_image(tx, cy, image=img, anchor="w")
                tx += img.width() + px(8)
            fg = TXT
            for t in it["tags"]:
                if self.tagfg.get(t):
                    fg = self.tagfg[t]
            text = it["text"].lstrip()
            c.create_text(tx, cy, text=fit_text(f, text, x1 - tx - px(8)), anchor="w", font=f,
                          fill=fg)
            vals = it["values"]
            for j in range(1, len(self.cols)):
                col = self.cols[j]
                v = vals[j - 1] if j - 1 < len(vals) else ""
                a, b = xs[j]
                if col["kind"] == "bar":
                    if v == "" or v is None:
                        continue
                    frac, bc = v if isinstance(v, tuple) else (v, ACCENT)
                    frac = max(0.0, min(1.0, frac))
                    bx0, bx1 = a + px(10), b - px(56)
                    if bx1 - bx0 > px(20):
                        round_rect(c, bx0, cy - px(3), bx1, cy + px(3), px(3), fill=TRACK,
                                   outline="")
                        if frac > 0:
                            round_rect(c, bx0, cy - px(3), bx0 + max(px(4), (bx1 - bx0) * frac),
                                       cy + px(3), px(3), fill=bc, outline="")
                    c.create_text(b - px(8), cy, text="%.1f%%" % (frac * 100), anchor="e",
                                  font=fs, fill=MUTED)
                    continue
                if v == "" or v is None:
                    continue
                t = fit_text(f, str(v), b - a - px(16))
                cf = MUTED if col["muted"] else fg
                if col["anchor"] == "e":
                    c.create_text(b - px(10), cy, text=t, anchor="e", font=f, fill=cf)
                else:
                    c.create_text(a + px(10), cy, text=t, anchor="w", font=f, fill=cf)
        if not items:
            c.create_text(W / 2, px(40), text="Nothing here", font=fs, fill=FAINT)
        self.sb.set(*self.yview())
        self._draw_head()

    def set_sort(self, col, desc):
        """Show the sort arrow on column `col` (None for no arrow)."""
        self.sort_col, self.sort_desc = col, desc
        self._draw_head()

    def _draw_head(self):
        h = self.head
        h.delete("all")
        W = self.body.winfo_width()
        if W <= 1:
            return
        xs = self._col_x(W)
        cy = px(15)
        fs = self.app.f_small
        aw = px(8)          # room for the sort arrow
        for j, (col, (a, b)) in enumerate(zip(self.cols, xs)):
            sorted_here = col["id"] == self.sort_col
            fg = TXT if (sorted_here or (self._hhover == j and col["command"])) else MUTED
            text = fit_text(fs, col["text"], max(0, b - a - px(28)))
            tw = fs.measure(text)
            if j == 0:
                x = a + (px(8) + px(18) if self.is_tree else px(8))
                h.create_text(x, cy, text=text, anchor="w", font=fs, fill=fg)
                ax = x + tw + px(7) + aw / 2
            elif col["anchor"] == "e" and col["kind"] != "bar":
                h.create_text(b - px(10), cy, text=text, anchor="e", font=fs, fill=fg)
                ax = b - px(10) - tw - px(7) - aw / 2
            else:
                h.create_text(a + px(10), cy, text=text, anchor="w", font=fs, fill=fg)
                ax = a + px(10) + tw + px(7) + aw / 2
            if sorted_here and text:
                d = aw / 2
                if self.sort_desc:
                    pts = (ax - d, cy - d / 2, ax, cy + d / 2, ax + d, cy - d / 2)
                else:
                    pts = (ax - d, cy + d / 2, ax, cy - d / 2, ax + d, cy + d / 2)
                h.create_line(*pts, fill=ACCENT_HI, width=max(1.5, px(1.6)), capstyle="round",
                              joinstyle="round")
        # column separators: drag them to resize
        for j in range(len(self.cols) - 1):
            bx = xs[j][1]
            hot = self._bhover == j or (self._cdrag is not None and self._cdrag[0] == j)
            h.create_line(bx, px(7), bx, px(23), fill=ACCENT if hot else "#323847",
                          width=2 if hot else 1)
        h.create_line(px(4), px(29), W - px(4), px(29), fill=BORDER)

    def _head_col(self, x):
        W = max(1, self.body.winfo_width())
        for j, (a, b) in enumerate(self._col_x(W)):
            if a <= x < b:
                return j
        return None

    def _boundary_at(self, x):
        W = max(1, self.body.winfo_width())
        xs = self._col_x(W)
        for j in range(len(self.cols) - 1):
            if abs(x - xs[j][1]) <= px(5):
                return j
        return None

    def _set_hhover(self, j, bj=None):
        if j != self._hhover or bj != self._bhover:
            self._hhover, self._bhover = j, bj
            self._draw_head()

    def _on_head_motion(self, e):
        if self._cdrag is not None:
            return
        bj = self._boundary_at(e.x)
        j = None if bj is not None else self._head_col(e.x)
        self._set_hhover(j, bj)
        if bj is not None:
            cur = "sb_h_double_arrow"
        else:
            cur = "hand2" if (j is not None and self.cols[j]["command"]) else ""
        self.head.configure(cursor=cur)

    def _on_head_press(self, e):
        bj = self._boundary_at(e.x)
        if bj is not None:
            self._cdrag = (bj, e.x, [c["width"] for c in self.cols],
                           max(1, self.body.winfo_width()))
            self._press_col = None
        else:
            self._press_col = self._head_col(e.x)

    def _on_head_drag(self, e):
        if self._cdrag is None:
            return
        j, x0, widths, W = self._cdrag
        dx = e.x - x0
        cols = self.cols
        stretch = [i for i, c in enumerate(cols) if c["stretch"]]
        smin = cols[stretch[0]]["minwidth"] if stretch else 0
        if cols[j]["stretch"]:
            # Name column fills the rest: moving its edge resizes the column to its right.
            k = j + 1
            others = sum(w for i, w in enumerate(widths) if i != k and not cols[i]["stretch"])
            hi = max(cols[k]["minwidth"], W - others - smin)
            cols[k]["width"] = int(min(hi, max(cols[k]["minwidth"], widths[k] - dx)))
        else:
            others = sum(w for i, w in enumerate(widths) if i != j and not cols[i]["stretch"])
            hi = max(cols[j]["minwidth"], W - others - smin) if stretch else 10 ** 6
            cols[j]["width"] = int(min(hi, max(cols[j]["minwidth"], widths[j] + dx)))
        self._redraw()

    def _on_head_release(self, e):
        if self._cdrag is not None:
            self._cdrag = None
            self._on_head_motion(e)
            self._draw_head()
            return
        j = self._head_col(e.x)
        if j is not None and j == self._press_col:
            self._on_head_click(e)

    def _on_head_click(self, e):
        j = self._head_col(e.x)
        if j is not None and self.cols[j]["command"]:
            self.cols[j]["command"]()

    def _set_hover(self, iid):
        if iid != self._hover:
            self._hover = iid
            self._redraw()

    def _on_motion(self, e):
        self._set_hover(self.identify_row(e.y) or None)

    def _toggle(self, iid):
        it = self.items[iid]
        if not it["children"]:
            return
        if not it["open"]:
            self._focus = iid
            self._emit("<<TreeviewOpen>>", now=True)
            if iid in self.items:
                self.items[iid]["open"] = True
        else:
            it["open"] = False
        self._changed()

    def _on_click(self, e):
        self.body.focus_set()
        iid = self.identify_row(e.y)
        if not iid:
            return
        it = self.items[iid]
        if self.is_tree and it["children"]:
            ax = self._col_x(self.body.winfo_width())[0][0] + self._indent(it) - px(10)
            if abs(e.x - ax) <= px(10):
                self._toggle(iid)
                return
        self._focus = iid
        self.selection_set(iid)

    def _on_double(self, e):
        iid = self.identify_row(e.y)
        if iid and self.is_tree:
            self._toggle(iid)

    def _on_key(self, e):
        self._ensure_flat()
        if not self._flat:
            return "break"
        k = e.keysym
        cur = self._index.get(self._sel, -1)
        n = len(self._flat)
        vis = self._visible()
        nxt = None
        if k == "Down":
            nxt = min(n - 1, cur + 1)
        elif k == "Up":
            nxt = max(0, cur - 1)
        elif k == "Next":
            nxt = min(n - 1, max(0, cur) + vis - 1)
        elif k == "Prior":
            nxt = max(0, cur - vis + 1)
        elif k == "Home":
            nxt = 0
        elif k == "End":
            nxt = n - 1
        elif k in ("Right", "Left") and self._sel:
            it = self.items[self._sel]
            if k == "Right":
                if it["children"] and not it["open"]:
                    self._toggle(self._sel)
                elif it["children"]:
                    self._ensure_flat()
                    nxt = self._index.get(self._sel, cur) + 1
            else:
                if it["children"] and it["open"]:
                    self._toggle(self._sel)
                elif it["parent"]:
                    nxt = self._index.get(it["parent"])
        if nxt is not None and 0 <= nxt < len(self._flat):
            iid = self._flat[nxt]
            self._focus = iid
            self.selection_set(iid)
            self.see(iid)
        return "break"


class RoundPanel(tk.Canvas):
    """A panel with rounded corners. Put content in .inner."""

    def __init__(self, master, bg_outer=BG, fill=PANEL, radius=14):
        super().__init__(master, bg=bg_outer, highlightthickness=0, bd=0)
        self.fill = fill
        self.r = px(radius)
        self.inset = max(px(5), int(self.r * 0.42))
        self.inner = tk.Frame(self, bg=fill)
        self._win = self.create_window(self.inset, self.inset, window=self.inner, anchor="nw")
        self.bind("<Configure>", self._layout)

    def _layout(self, e):
        self.delete("shape")
        round_rect(self, 0, 0, e.width, e.height, self.r, fill=self.fill, outline=self.fill,
                   tags="shape")
        self.tag_lower("shape")
        self.itemconfigure(self._win, width=max(1, e.width - 2 * self.inset),
                           height=max(1, e.height - 2 * self.inset))


# --------------------------------------------------------------------------
# Treemap layout
# --------------------------------------------------------------------------
def squarify(sizes, x, y, w, h):
    out = []
    i = 0
    n = len(sizes)
    while i < n:
        short = min(w, h)
        if short <= 0:
            out.extend([(x, y, 0, 0)] * (n - i))
            break
        s = sizes[i]
        row_max = row_min = s
        ss = short * short
        worst = max(ss * row_max / (s * s), (s * s) / (ss * row_min)) if s > 0 else float("inf")
        j = i + 1
        while j < n:
            a = sizes[j]
            if a <= 0:
                break
            s2 = s + a
            mx = max(row_max, a)
            mn = min(row_min, a)
            w2 = max(ss * mx / (s2 * s2), (s2 * s2) / (ss * mn))
            if w2 > worst:
                break
            s, row_max, row_min, worst = s2, mx, mn, w2
            j += 1
        if w >= h:
            rw = s / h if h > 0 else 0
            yy = y
            for k in range(i, j):
                rh = sizes[k] / rw if rw > 0 else 0
                out.append((x, yy, rw, rh))
                yy += rh
            x += rw
            w -= rw
        else:
            rh = s / w if w > 0 else 0
            xx = x
            for k in range(i, j):
                rw = sizes[k] / rh if rh > 0 else 0
                out.append((xx, y, rw, rh))
                xx += rw
            y += rh
            h -= rh
        i = j
    return out


# --------------------------------------------------------------------------
# Application
# --------------------------------------------------------------------------
class App:
    TREE_LIMIT = 400

    def __init__(self, start_path=None):
        global S
        self.root = tk.Tk(className="lxstat")
        self.root.title("LXSTAT — Disk Usage Analyzer")
        env_scale = os.environ.get("LXSTAT_SCALE")
        try:
            S = float(env_scale) if env_scale else max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        except (ValueError, tk.TclError):
            S = 1.0
        self.root.configure(bg=BG)
        self.root.report_callback_exception = self._on_tk_error
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        w, h = min(px(1440), int(sw * 0.9)), min(px(900), int(sh * 0.88))
        self.root.geometry("%dx%d+%d+%d" % (w, h, (sw - w) // 2, (sh - h) // 3))
        self.root.minsize(px(900), px(560))

        self._init_fonts()
        self._init_style()
        self._icons = {}
        self.menu = PopupMenu(self)
        self.app_icon = self._make_logo(64)
        self.logo_small = self._make_logo(px(30))
        try:
            self.root.iconphoto(True, self.app_icon)
        except tk.TclError:
            pass

        # state
        self.scan_root = None
        self.chart_root = None
        self.selected = None
        self.stats = None
        self.scanner = None
        self.scan_info = {}
        self.mode = 0                 # 0 sunburst, 1 treemap
        self.apparent = tk.BooleanVar(value=False)
        # Fast size accessor; swapped together with the tree's sort order (never read the
        # Tk variable in hot loops: each .get() is a round trip into Tcl).
        self._apparent = False
        self.sz = operator.attrgetter("size")
        self._ctx_node = None
        self._trash_measuring = False
        self.cross_fs = tk.BooleanVar(value=False)
        self.sort_key = "size"
        self.sort_desc = True
        self.list_sort = {"types": ("size", True), "largest": ("size", True)}
        self.iid2node = {}
        self.item2node = {}
        self.node2item = {}
        self.item_fill = {}
        self.hover_item = None
        self.hl_ext = None
        self._redraw_job = None
        self.busy = False
        self.spin = 0
        self.current_screen = None
        self.center_item = None
        self.ctx_menu = self.menu

        self._build_header()
        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True)
        self._build_status()
        self._build_home()
        self._build_scanning()
        self._build_results()
        self._bind_keys()

        self.show_home()
        if start_path:
            self.root.after(150, lambda: self.start_scan(start_path))

    # ---------------------------------------------------------------- setup
    def _init_fonts(self):
        fams = set(tkfont.families(self.root))
        fam = next((f for f in ("Inter", "Noto Sans", "Cantarell", "Ubuntu", "DejaVu Sans")
                    if f in fams), "TkDefaultFont")
        mono = next((f for f in ("JetBrains Mono", "Hack", "Noto Sans Mono", "DejaVu Sans Mono")
                     if f in fams), "TkFixedFont")
        self.f_body = tkfont.Font(family=fam, size=10)
        self.f_small = tkfont.Font(family=fam, size=9)
        self.f_tiny = tkfont.Font(family=fam, size=8)
        self.f_bold = tkfont.Font(family=fam, size=10, weight="bold")
        self.f_h2 = tkfont.Font(family=fam, size=13, weight="bold")
        self.f_h1 = tkfont.Font(family=fam, size=22, weight="bold")
        self.f_big = tkfont.Font(family=fam, size=17, weight="bold")
        self.f_mono = tkfont.Font(family=mono, size=9)

    def _init_style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background=BG, foreground=TXT, fieldbackground=PANEL,
                     bordercolor=BORDER, lightcolor=PANEL, darkcolor=PANEL, troughcolor=PANEL,
                     focuscolor=ACCENT, selectbackground=SEL, selectforeground="#ffffff",
                     font=self.f_body)
        st.configure("TPanedwindow", background=BG)
        st.configure("Sash", sashthickness=px(8), background=BG, lightcolor=BG, bordercolor=BG,
                     gripcount=0)

    def _make_logo(self, size):
        img = tk.PhotoImage(width=size, height=size)
        cols = ["#6d8dff", "#b66dff", "#3fcf8e", "#f7c948", "#ff8c42"]
        stops = [0.0, 0.42, 0.64, 0.80, 0.92, 1.0]
        c = (size - 1) / 2.0
        ro, ri = size / 2.0, size * 0.22
        for y in range(size):
            row_start = None
            row = []
            for x in range(size):
                dx, dy = x - c, y - c
                r = math.hypot(dx, dy)
                if ri <= r <= ro:
                    a = (math.degrees(math.atan2(dx, -dy)) % 360) / 360.0
                    idx = 0
                    for k in range(len(cols)):
                        if stops[k] <= a < stops[k + 1]:
                            idx = k
                    col = cols[idx]
                    if r > ro * 0.72 and idx in (0, 1):
                        col = lighten(col, 0.15)
                    if row_start is None:
                        row_start = x
                    row.append(col)
                elif row_start is not None:
                    img.put("{" + " ".join(row) + "}", to=(row_start, y))
                    row_start, row = None, []
            if row_start is not None:
                img.put("{" + " ".join(row) + "}", to=(row_start, y))
        return img

    def icon(self, kind, color):
        key = (kind, color)
        im = self._icons.get(key)
        if im is not None:
            return im
        im = tk.PhotoImage(width=16, height=16)
        if kind == "folder":
            back = darken(color, .28)
            im.put(back, to=(1, 2, 7, 4))            # tab
            im.put(back, to=(1, 3, 15, 13))          # back sheet
            im.put(color, to=(1, 5, 15, 14))         # front
            im.put(lighten(color, .22), to=(1, 5, 15, 6))
            for xy in ((1, 2), (6, 2), (1, 13), (14, 13)):
                im.transparency_set(xy[0], xy[1], True)
        elif kind == "chip":
            im.put(color, to=(3, 3, 13, 13))
            for xy in ((3, 3), (12, 3), (3, 12), (12, 12)):
                im.transparency_set(xy[0], xy[1], True)
        else:  # file: a page with a folded corner
            im.put(darken(color, .05), to=(3, 1, 13, 15))
            fold = lighten(color, .45)
            for i in range(4):                       # cut the corner, draw the fold
                for j in range(4 - i):
                    im.transparency_set(12 - j, 1 + i, True)
            for i in range(3):
                im.put(fold, to=(9 + i, 1 + i, 10 + i, 5))
            im.transparency_set(3, 1, True)
            im.transparency_set(3, 14, True)
            im.transparency_set(12, 14, True)
        z = int(round(S))
        if z >= 2:
            im = im.zoom(z)
        self._icons[key] = im
        return im

    # --------------------------------------------------------------- header
    def _build_header(self):
        h = tk.Frame(self.root, bg=SURFACE, height=px(58))
        h.pack(fill="x", side="top")
        h.pack_propagate(False)
        inner = tk.Frame(h, bg=SURFACE)
        inner.pack(fill="both", expand=True, padx=px(14))
        logo = tk.Label(inner, image=self.logo_small, bg=SURFACE)
        logo.pack(side="left", pady=px(12))
        t = tk.Frame(inner, bg=SURFACE)
        t.pack(side="left", padx=(px(10), px(24)))
        tk.Label(t, text=APP_NAME, font=self.f_h2, fg=TXT, bg=SURFACE).pack(anchor="w")
        tk.Label(t, text="Disk usage analyzer", font=self.f_tiny, fg=MUTED,
                 bg=SURFACE).pack(anchor="w")

        tk.Frame(inner, bg=BORDER, width=1).pack(side="left", fill="y", pady=px(16),
                                                 padx=(0, px(14)))
        nav = dict(kind="ghost", font=self.f_body, bg=SURFACE, padx=12, pady=7)
        self.btn_home = RoundButton(inner, "Drives", self.show_home, icon="drive", **nav)
        self.btn_home.pack(side="left", padx=(0, px(2)))
        self.btn_open = RoundButton(inner, "Open folder", self.choose_folder, icon="folder", **nav)
        self.btn_open.pack(side="left", padx=px(2))
        self.btn_rescan = RoundButton(inner, "Rescan", self.rescan_all, icon="refresh", **nav)
        self.btn_rescan.pack(side="left", padx=px(2))
        self.btn_trash = RoundButton(inner, "Empty Trash", self.empty_trash_flow, icon="trash",
                                     **nav)
        self.btn_trash.pack(side="left", padx=px(2))

        self.btn_opts = RoundButton(inner, "Options", self._show_options, icon="sliders", **nav)
        self.btn_opts.pack(side="right")
        tk.Frame(self.root, bg=BORDER, height=1).pack(fill="x", side="top")

    def _show_options(self):
        b = self.btn_opts
        if self.menu.is_open() or time.time() - self.menu.closed_at < 0.35:
            self.menu.close()     # a click on the button while open closes it
            return

        def toggle(var, cb=None):
            var.set(not var.get())
            if cb:
                cb()

        entries = [
            dict(label="Show apparent size", check=self.apparent.get(),
                 command=lambda: toggle(self.apparent, self._apparent_changed)),
            dict(label="Cross filesystem boundaries", check=self.cross_fs.get(),
                 command=lambda: toggle(self.cross_fs)),
            None,
            dict(label="About LXSTAT", icon="info", command=self._about),
        ]
        self.menu.popup(entries, 0, 0, anchor_below=(
            b.winfo_rootx() + b.winfo_width() - px(250), b.winfo_rooty() + b.winfo_height() + px(6)))

    def _build_status(self):
        sb = tk.Frame(self.root, bg=SURFACE, height=px(30))
        sb.pack(fill="x", side="bottom", before=self.body)
        tk.Frame(self.root, bg=BORDER, height=1).pack(fill="x", side="bottom", before=self.body)
        sb.pack_propagate(False)
        self.status_l = tk.Label(sb, text="", font=self.f_small, fg=MUTED, bg=SURFACE, anchor="w")
        self.status_l.pack(side="left", fill="x", expand=True, padx=px(14))
        self.status_r = tk.Label(sb, text="", font=self.f_small, fg=FAINT, bg=SURFACE, anchor="e")
        self.status_r.pack(side="right", padx=px(14))

    # ----------------------------------------------------------------- home
    def _build_home(self):
        self.home = tk.Frame(self.body, bg=BG)
        wrap = tk.Frame(self.home, bg=BG)
        wrap.pack(fill="both", expand=True, padx=px(40), pady=px(30))
        tk.Label(wrap, text="Where is my storage going?", font=self.f_h1, fg=TXT,
                 bg=BG).pack(anchor="w")
        tk.Label(wrap, text="Pick a drive or folder to scan. Results show every folder and "
                            "file by the space it takes.", font=self.f_body, fg=MUTED,
                 bg=BG).pack(anchor="w", pady=(px(4), px(22)))
        hdr = tk.Frame(wrap, bg=BG)
        hdr.pack(fill="x")
        tk.Label(hdr, text="DRIVES", font=self.f_tiny, fg=FAINT, bg=BG).pack(side="left")
        RoundButton(hdr, "Refresh", self.refresh_drives, kind="ghost", font=self.f_small,
                    padx=8, pady=3, bg=BG, icon="refresh").pack(side="left", padx=(px(10), 0))
        self.cards = tk.Frame(wrap, bg=BG)
        self.cards.pack(fill="x", pady=(px(10), px(26)))
        tk.Label(wrap, text="FOLDERS", font=self.f_tiny, fg=FAINT, bg=BG).pack(anchor="w")
        self.cards2 = tk.Frame(wrap, bg=BG)
        self.cards2.pack(fill="x", pady=(px(10), 0))
        self._card_widgets = []
        self._card_widgets2 = []
        self.home.bind("<Configure>", lambda e: self._reflow_cards())

    def refresh_drives(self):
        for w in self._card_widgets + self._card_widgets2:
            w.destroy()
        self._card_widgets = []
        self._card_widgets2 = []
        for d in list_drives():
            self._card_widgets.append(self._drive_card(self.cards, d))
        home = os.path.expanduser("~")
        self._card_widgets2.append(self._simple_card(
            self.cards2, "Home folder", disp(home), "home", lambda: self.start_scan(home)))
        self._card_widgets2.append(self._simple_card(
            self.cards2, "Choose a folder…", "Scan any directory", "folder", self.choose_folder))
        self.trash_card = self._simple_card(self.cards2, "Trash", "Calculating size…", "trash",
                                            self.empty_trash_flow)
        self._card_widgets2.append(self.trash_card)
        self._reflow_cards()
        self.refresh_trash_card()

    def refresh_trash_card(self):
        card = self.trash_card
        if self._trash_measuring:
            return
        self._trash_measuring = True

        def done(res, err):
            self._trash_measuring = False
            if not card.winfo_exists():
                return
            if err is not None:
                text = "Could not read the Trash"
            elif res[1] == 0:
                text = "Empty"
            else:
                text = "%s · %s items — click to empty" % (human(res[0]), "{:,}".format(res[1]))
            card.itemconfigure("sub", text=text)

        self.run_bg(lambda: trash_usage(trash_dirs()), done)

    def _reflow_cards(self):
        width = max(1, self.home.winfo_width() - px(80))
        cw = px(316) + px(14)
        cols = max(1, width // cw)
        for lst in (self._card_widgets, self._card_widgets2):
            for i, w in enumerate(lst):
                w.grid(row=i // cols, column=i % cols, padx=(0, px(14)), pady=(0, px(14)),
                       sticky="nw")

    def _card_base(self, parent, height, onclick):
        W, H = px(316), px(height)
        c = tk.Canvas(parent, width=W, height=H, bg=BG, highlightthickness=0, cursor="hand2")
        c._hover = False

        def redraw():
            c.delete("bgshape")
            round_rect(c, 1, 1, W - 1, H - 1, px(14), fill=PANEL2 if c._hover else PANEL,
                       outline=ACCENT if c._hover else BORDER, width=1, tags="bgshape")
            c.tag_lower("bgshape")

        def enter(_e):
            c._hover = True
            redraw()

        def leave(_e):
            c._hover = False
            redraw()

        c.bind("<Enter>", enter)
        c.bind("<Leave>", leave)
        c.bind("<ButtonRelease-1>", lambda e: onclick())
        redraw()
        return c, W, H

    def _draw_glyph(self, c, kind, x, y):
        """A line icon on a tinted rounded badge, 40x40 at (x, y)."""
        col = {"trash": "#a3acbf", "home": GOOD}.get(kind, ACCENT)
        bg = mix(col, PANEL, 0.82)
        round_rect(c, x, y, x + px(40), y + px(40), px(10), fill=bg, outline="")
        draw_icon(c, kind, x + px(9), y + px(9), px(22), col, bg=bg)

    def _drive_card(self, parent, d):
        c, W, H = self._card_base(parent, 150, lambda: self.start_scan(d["mount"]))
        self._draw_glyph(c, "drive", px(18), px(16))
        mnt = d["mount"]
        title = d["label"] or ("System" if mnt == "/" else (os.path.basename(mnt) or mnt))
        pct = d["used"] / d["total"] if d["total"] else 0
        c.create_text(W - px(18), px(22), text="%d%%" % round(pct * 100), anchor="ne",
                      font=self.f_h2, fill=TXT)
        c.create_text(px(70), px(20), text=fit_text(self.f_h2, disp(title), W - px(150)),
                      anchor="nw", font=self.f_h2, fill=TXT)
        sub = "%s · %s · %s" % (disp(mnt), d["fs"], disp(os.path.basename(d["dev"]) or d["dev"]))
        c.create_text(px(70), px(44), text=fit_text(self.f_small, sub, W - px(90)), anchor="nw",
                      font=self.f_small, fill=MUTED)
        bx0, bx1, by = px(18), W - px(18), px(86)
        round_rect(c, bx0, by, bx1, by + px(10), px(5), fill=PANEL3, outline="")
        col = DANGER if pct > 0.95 else WARN if pct > 0.85 else ACCENT
        if pct > 0:
            round_rect(c, bx0, by, bx0 + max(px(10), (bx1 - bx0) * pct), by + px(10), px(5),
                       fill=col, outline="")
        c.create_text(bx0, px(110), text="%s used of %s" % (human(d["used"]), human(d["total"])),
                      anchor="nw", font=self.f_small, fill=TXT)
        c.create_text(bx1, px(110), text="%s free" % human(d["free"]), anchor="ne",
                      font=self.f_small, fill=MUTED)
        return c

    def _simple_card(self, parent, title, sub, glyph, cmd):
        c, W, H = self._card_base(parent, 84, cmd)
        self._draw_glyph(c, glyph, px(18), px(22))
        c.create_text(px(70), px(22), text=title, anchor="nw", font=self.f_h2, fill=TXT)
        c.create_text(px(70), px(46), text=fit_text(self.f_small, sub, W - px(90)), anchor="nw",
                      font=self.f_small, fill=MUTED, tags="sub")
        return c

    # ------------------------------------------------------------- scanning
    def _build_scanning(self):
        self.scanf = tk.Frame(self.body, bg=BG)
        self.scan_canvas = tk.Canvas(self.scanf, bg=BG, highlightthickness=0)
        self.scan_canvas.pack(fill="both", expand=True)
        self.btn_stop = RoundButton(self.scan_canvas, "Stop scan", self.stop_scan, kind="default",
                                    font=self.f_body, bg=PANEL)

    def _draw_scanning(self):
        c = self.scan_canvas
        sc = self.scanner
        if sc is None:
            return
        c.delete("all")
        W, H = c.winfo_width(), c.winfo_height()
        cw, ch = min(px(620), W - px(40)), px(360)
        x0, y0 = (W - cw) / 2, max(px(20), (H - ch) / 2 - px(30))
        round_rect(c, x0, y0, x0 + cw, y0 + ch, px(18), fill=PANEL, outline=BORDER)
        cx = W / 2
        r = px(26)
        sy = y0 + px(56)
        c.create_oval(cx - r, sy - r, cx + r, sy + r, outline=PANEL3, width=px(5))
        self.spin = (self.spin + 9) % 360
        c.create_arc(cx - r, sy - r, cx + r, sy + r, start=-self.spin, extent=110, style="arc",
                     outline=ACCENT, width=px(5))
        c.create_text(cx, y0 + px(108), text=sc.phase + "…", font=self.f_h2, fill=TXT)
        c.create_text(cx, y0 + px(132), text=fit_text(self.f_small, disp(sc.path), cw - px(60)),
                      font=self.f_small, fill=MUTED)
        el = time.time() - sc.t0
        stats = [("FILES", "{:,}".format(sc.files)), ("FOLDERS", "{:,}".format(sc.dirs)),
                 ("SIZE", human(sc.bytes)), ("TIME", "%.1fs" % el)]
        colw = (cw - px(40)) / len(stats)
        for i, (k, v) in enumerate(stats):
            x = x0 + px(20) + colw * (i + 0.5)
            c.create_text(x, y0 + px(178), text=v, font=self.f_big, fill=TXT)
            c.create_text(x, y0 + px(204), text=k, font=self.f_tiny, fill=FAINT)
        cur = sc.current
        if cur.startswith(sc.path):
            cur = cur[len(sc.path):].lstrip("/") or "."
        c.create_text(cx, y0 + px(250), text=fit_text(self.f_mono, disp(cur), cw - px(60)),
                      font=self.f_mono, fill=FAINT)
        c.create_window(cx, y0 + px(310), window=self.btn_stop)

    def _poll_scan(self):
        sc = self.scanner
        if sc is None:
            return
        if not sc.done:
            self._draw_scanning()
            self.root.after(40, self._poll_scan)
            return
        self.scanner = None
        self.busy = False
        self._set_buttons()
        if sc.root is None:
            self.alert("Scan failed", "Could not scan %s:\n%s" % (disp(sc.path), sc.error))
            self.show_home()
            return
        if sc.error:
            self.alert("Scan incomplete", "The scan stopped with an error:\n%s" % sc.error)
        old = self.scan_root
        self._set_size_mode(sc.apparent)
        self.scan_root = sc.root
        self.chart_root = sc.root
        self.selected = sc.root
        self.hl_ext = None
        self._ctx_node = None
        self.stats = sc.stats or compute_stats(sc.root, sc.apparent)
        self.scan_info = dict(path=sc.path, elapsed=sc.elapsed, errors=sc.errors,
                              cancelled=sc.cancelled)
        self._set_buttons()
        self.show_results()
        self.tree_reset()
        self.fill_types()
        self.fill_largest()
        self.update_breadcrumb()
        self.redraw_chart()
        self.update_status()
        if old is not None and old is not sc.root:
            teardown_async(old)

    def start_scan(self, path):
        if self.busy:
            return
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            self.alert("Not a folder", "%s is not a readable folder." % disp(path))
            return
        self.scanner = Scanner(path, cross_fs=self.cross_fs.get(), apparent=self._apparent)
        self.busy = True
        self._set_buttons()
        self._show(self.scanf)
        self.btn_stop.set_text("Stop scan")
        self.btn_stop.set_enabled(True)
        self.status_l.configure(text="Scanning %s" % disp(path))
        self.status_r.configure(text="")
        self.scanner.start()
        self._poll_scan()

    def stop_scan(self):
        if self.scanner:
            self.scanner.cancel = True
            self.btn_stop.set_text("Stopping…")
            self.btn_stop.set_enabled(False)

    def rescan_all(self):
        if self.scan_root is not None and not self.busy:
            self.start_scan(self.scan_root.path())

    def choose_folder(self):
        if self.busy:
            return
        start = self.scan_root.path() if self.scan_root else os.path.expanduser("~")

        def tk_dialog():
            p = filedialog.askdirectory(parent=self.root, initialdir=start,
                                        title="Choose a folder to scan", mustexist=True)
            if p:
                self.start_scan(p)

        if shutil.which("kdialog"):
            def fn():
                r = subprocess.run(["kdialog", "--getexistingdirectory", start, "--title",
                                    "Choose a folder to scan"], capture_output=True, text=True)
                return r.returncode, r.stdout.strip()

            def done(res, err):
                if err is not None:
                    tk_dialog()
                elif res[0] == 0 and res[1]:
                    self.start_scan(res[1])

            self.run_bg(fn, done)
        else:
            tk_dialog()

    # -------------------------------------------------------------- results
    def _build_results(self):
        self.res = tk.Frame(self.body, bg=BG)
        pw = ttk.PanedWindow(self.res, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=px(10), pady=px(10))
        self.paned = pw
        leftp, rightp = RoundPanel(pw), RoundPanel(pw)
        pw.add(leftp, weight=5)
        pw.add(rightp, weight=6)
        left, right = leftp.inner, rightp.inner

        # ---- left panel
        lt = tk.Frame(left, bg=PANEL)
        lt.pack(fill="x", padx=px(6), pady=(px(4), px(8)))
        self.tabs = Segmented(lt, ["Folders", "File types", "Largest files"], self._tab_changed,
                              self.f_small)
        self.tabs.pack(side="left")
        self.left_info = tk.Label(lt, text="", font=self.f_small, fg=MUTED, bg=PANEL)
        self.left_info.pack(side="right")
        stack = tk.Frame(left, bg=PANEL)
        stack.pack(fill="both", expand=True)

        f1, self.tree = self._make_tree(stack, ("size", "pct", "items", "mtime"), tree=True)
        t = self.tree
        t.heading("#0", text="Name", anchor="w", command=lambda: self.sort_by("name"))
        t.heading("size", text="Size", anchor="e", command=lambda: self.sort_by("size"))
        t.heading("pct", text="% of parent", anchor="w", command=lambda: self.sort_by("pct"))
        t.heading("items", text="Items", anchor="e", command=lambda: self.sort_by("count"))
        t.heading("mtime", text="Modified", anchor="e", command=lambda: self.sort_by("mtime"))
        t.column("#0", width=px(300), minwidth=px(150), stretch=True)
        t.column("size", width=px(86), anchor="e")
        t.column("pct", width=px(150), kind="bar")
        t.column("items", width=px(92), anchor="e", muted=True)
        t.column("mtime", width=px(96), anchor="e", muted=True)
        t.tag_configure("err", foreground="#ff8a94")
        t.tag_configure("mount", foreground=MUTED)
        t.tag_configure("more", foreground=FAINT)
        t.tag_configure("link", foreground=MUTED)
        t.bind("<<TreeviewOpen>>", self._on_tree_open)
        t.bind("<<TreeviewSelect>>", self._on_tree_select)
        t.bind("<Double-1>", self._on_tree_double)
        t.bind("<Return>", self._on_tree_double)
        t.bind("<Button-3>", lambda e: self._on_list_rclick(e, self.tree))

        f2, self.types = self._make_tree(stack, ("cat", "size", "pct", "files"))
        ty = self.types
        srt = self.sort_list
        ty.heading("#0", text="Extension", anchor="w", command=lambda: srt("types", "#0"))
        ty.heading("cat", text="Type", anchor="w", command=lambda: srt("types", "cat"))
        ty.heading("size", text="Size", anchor="e", command=lambda: srt("types", "size"))
        ty.heading("pct", text="% of total", anchor="w", command=lambda: srt("types", "pct"))
        ty.heading("files", text="Files", anchor="e", command=lambda: srt("types", "files"))
        ty.column("#0", width=px(130), minwidth=px(110), stretch=True)
        ty.column("cat", width=px(170), muted=True)
        ty.column("size", width=px(86), anchor="e")
        ty.column("pct", width=px(150), kind="bar")
        ty.column("files", width=px(80), anchor="e", muted=True)
        ty.bind("<<TreeviewSelect>>", self._on_type_select)

        f3, self.largest = self._make_tree(stack, ("size", "where", "mtime"))
        lg = self.largest
        lg.heading("#0", text="File", anchor="w", command=lambda: srt("largest", "#0"))
        lg.heading("size", text="Size", anchor="e", command=lambda: srt("largest", "size"))
        lg.heading("where", text="Folder", anchor="w", command=lambda: srt("largest", "where"))
        lg.heading("mtime", text="Modified", anchor="e", command=lambda: srt("largest", "mtime"))
        lg.column("#0", width=px(230), minwidth=px(160), stretch=True)
        lg.column("size", width=px(86), anchor="e")
        lg.column("where", width=px(230), muted=True)
        lg.column("mtime", width=px(96), anchor="e", muted=True)
        lg.bind("<<TreeviewSelect>>", self._on_largest_select)
        lg.bind("<Button-3>", lambda e: self._on_list_rclick(e, self.largest))
        lg.bind("<Double-1>", lambda e: self._open_selected_largest())
        self.tab_frames = [f1, f2, f3]
        self.lg_iid = {}
        self.ty_iid = {}
        f1.pack(fill="both", expand=True)

        # ---- right panel
        rt = tk.Frame(right, bg=PANEL)
        rt.pack(fill="x", padx=px(6), pady=(px(4), px(8)))
        self.btn_up = RoundButton(rt, "Up", self.chart_up, kind="default", font=self.f_small,
                                  padx=10, pady=4, bg=PANEL, icon="up")
        self.btn_up.pack(side="left")
        self.crumbs = tk.Frame(rt, bg=PANEL)
        self.crumbs.pack(side="left", fill="x", expand=True, padx=px(10))
        self.view_seg = Segmented(rt, ["Sunburst", "Treemap"], self._mode_changed, self.f_small)
        self.view_seg.pack(side="right")
        self.canvas = tk.Canvas(right, bg=PANEL, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=px(4))
        self.legend = tk.Canvas(right, bg=PANEL, highlightthickness=0, height=px(34))
        self.canvas.bind("<Configure>", lambda e: self.schedule_redraw())
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<Leave>", self._on_canvas_leave)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Double-Button-1>", self._on_canvas_double)
        self.canvas.bind("<Button-3>", self._on_canvas_rclick)
        self.legend.bind("<Configure>", lambda e: self.draw_legend())

    def _make_tree(self, parent, cols, tree=False):
        t = ListView(parent, self, cols, tree=tree)
        return t, t

    def _tab_changed(self, i):
        for j, f in enumerate(self.tab_frames):
            if j == i:
                f.pack(fill="both", expand=True)
            else:
                f.pack_forget()
        if i != 1 and self.hl_ext is not None:
            self.hl_ext = None
            self.types.selection_remove(self.types.selection())
            self.draw_highlight()

    def _mode_changed(self, i):
        self.mode = i
        self.redraw_chart()

    def _show(self, frame):
        for f in (self.home, self.scanf, self.res):
            if f is not frame:
                f.pack_forget()
        frame.pack(fill="both", expand=True)
        self.current_screen = frame

    def show_home(self):
        if self.busy:
            return
        self._show(self.home)
        self.refresh_drives()
        self.status_l.configure(text="Ready")
        if self.scan_root is not None:
            self.status_r.configure(text="Last scan: %s" % disp(self.scan_root.path()))
        self._set_buttons()

    def show_results(self):
        self._show(self.res)
        self.root.update_idletasks()
        try:
            total = self.paned.winfo_width()
            if total > 100 and not getattr(self, "_sash_set", False):
                self.paned.sashpos(0, int(total * 0.47))
                self._sash_set = True
        except tk.TclError:
            pass

    def _set_buttons(self):
        self.btn_rescan.set_enabled(self.scan_root is not None and not self.busy)
        self.btn_open.set_enabled(not self.busy)
        self.btn_home.set_enabled(not self.busy)
        self.btn_trash.set_enabled(not self.busy)

    # ---------------------------------------------------------- folder tree
    def row_values(self, node):
        s = self.sz(node)
        p = self.sz(node.parent) if node.parent is not None else s
        frac = (float(s) / p) if p > 0 else 0.0
        if node.is_dir:
            col = ACCENT if not node.flags & (F_ERR | F_MOUNT) else FAINT
        else:
            col = cat_of_ext(ext_of(node.name))[1]
        items = "{:,}".format(node.count) if node.is_dir else ""
        return (human(s), (frac, col), items, fmt_time(node.mtime))

    def node_icon(self, node):
        if node.is_dir:
            if node.flags & F_ERR:
                return self.icon("folder", "#ff6b78")
            if node.flags & F_MOUNT:
                return self.icon("folder", "#6b7385")
            return self.icon("folder", FOLDER)
        return self.icon("file", cat_of_ext(ext_of(node.name))[1])

    def node_label(self, node, full=False):
        name = disp(node.path() if full else node.name)
        if node.flags & F_MOUNT:
            name += "  (separate mount)"
        elif node.flags & F_ERR:
            name += "  (no access)"
        elif node.flags & F_HARDLINK:
            name += "  (hard link)"
        elif node.flags & F_SYMLINK:
            name += "   →"
        return " " + name

    def _tags(self, node):
        if node.flags & F_ERR:
            return ("err",)
        if node.flags & F_MOUNT:
            return ("mount",)
        if node.flags & (F_HARDLINK | F_SYMLINK):
            return ("link",)
        return ()

    def tree_insert(self, parent_iid, node, index="end"):
        iid = str(id(node))
        self.iid2node[iid] = node
        self.tree.insert(parent_iid, index, iid=iid, text=self.node_label(node, not parent_iid),
                         image=self.node_icon(node), values=self.row_values(node),
                         tags=self._tags(node))
        if node.is_dir and node.children:
            self.tree.insert(iid, "end", iid=iid + "_d", text="")
        return iid

    def sorted_children(self, node):
        kids = node.children or []
        k = self.sort_key
        if k in ("size", "pct"):   # % of parent orders the same way as size
            if self.sort_desc:
                return kids
            return list(reversed(kids))
        if k == "name":
            return sorted(kids, key=lambda n: (not n.is_dir, n.name.lower()),
                          reverse=self.sort_desc)
        if k == "count":
            return sorted(kids, key=lambda n: n.count, reverse=self.sort_desc)
        return sorted(kids, key=lambda n: n.mtime, reverse=self.sort_desc)

    def tree_populate(self, iid):
        node = self.iid2node.get(iid)
        if node is None:
            return
        kids = self.tree.get_children(iid)
        if len(kids) == 1 and kids[0].endswith("_d"):
            self.tree.delete(kids[0])
        elif kids:
            return
        children = self.sorted_children(node)
        for c in children[:self.TREE_LIMIT]:
            self.tree_insert(iid, c)
        if len(children) > self.TREE_LIMIT:
            rest = children[self.TREE_LIMIT:]
            rs = sum(self.sz(c) for c in rest)
            self.tree.insert(iid, "end", iid=iid + "_more",
                             text="  … %s more smaller items" % "{:,}".format(len(rest)),
                             values=(human(rs), "", "", ""), tags=("more",))

    def tree_reset(self):
        self.tree.delete(*self.tree.get_children())
        self.iid2node.clear()
        if self.scan_root is None:
            return
        iid = self.tree_insert("", self.scan_root)
        self.tree_populate(iid)
        self.tree.item(iid, open=True)
        self._update_headings()
        if self.selected is not None:
            self.reveal(self.selected)

    def _update_headings(self):
        col = {"name": "#0", "size": "size", "pct": "pct", "count": "items",
               "mtime": "mtime"}[self.sort_key]
        self.tree.set_sort(col, self.sort_desc)

    # Sort state of the two flat lists: (column, descending).
    LIST_SORT_DEFAULT = {"#0": False, "cat": False, "where": False}

    def sort_list(self, which, col):
        cur, desc = self.list_sort[which]
        if cur == col:
            desc = not desc
        else:
            desc = self.LIST_SORT_DEFAULT.get(col, True)
        self.list_sort[which] = (col, desc)
        (self.fill_types if which == "types" else self.fill_largest)(keep=True)

    def sort_by(self, key):
        if self.sort_key == key:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_key = key
            self.sort_desc = key != "name"
        self.tree_reset()

    def reveal(self, node):
        chain = []
        n = node
        while n is not None:
            chain.append(n)
            n = n.parent
        chain.reverse()
        if not chain or chain[0] is not self.scan_root:
            return False
        for a in chain[:-1]:
            iid = str(id(a))
            if not self.tree.exists(iid):
                return False
            self.tree_populate(iid)
            self.tree.item(iid, open=True)
        iid = str(id(node))
        if not self.tree.exists(iid):
            return False
        self.tree.selection_set(iid)
        self.tree.focus(iid)
        self.tree.see(iid)
        return True

    def _on_tree_open(self, _e):
        iid = self.tree.focus()
        if iid:
            self.tree_populate(iid)

    def _on_tree_select(self, _e):
        sel = self.tree.selection()
        if not sel:
            return
        node = self.iid2node.get(sel[0])
        if node is None or node is self.selected:
            return
        self.selected = node
        if not is_under(node, self.chart_root):
            self.set_chart_root(node if node.is_dir else node.parent)
        else:
            self.draw_highlight()
        self.update_status()

    def _on_tree_double(self, _e=None):
        sel = self.tree.selection()
        node = self.iid2node.get(sel[0]) if sel else None
        if node is not None and node.is_dir and node.children:
            self.set_chart_root(node)

    def select_node(self, node, reveal=True):
        self.selected = node
        if reveal:
            self.reveal(node)
        self.draw_highlight()
        self.update_status()

    # ----------------------------------------------------- types & largest
    def fill_types(self, keep=False):
        t = self.types
        sel = t.selection()[0] if (keep and t.selection()) else None
        t.delete(*t.get_children())
        self.ty_iid.clear()
        col, desc = self.list_sort["types"]
        t.set_sort(col, desc)
        if not self.stats:
            return
        exts = self.stats["exts"]
        total = sum(v[0] for v in exts.values()) or 1
        # the 600 biggest types (row ids follow that rank), shown in the chosen order
        rows = list(enumerate(sorted(exts.items(), key=lambda kv: kv[1][0], reverse=True)[:600]))
        key = {"#0": lambda r: r[1][0].lower(), "cat": lambda r: (cat_of_ext(r[1][0])[0],
                                                                  -r[1][1][0]),
               "files": lambda r: r[1][1][1]}.get(col, lambda r: r[1][1][0])
        rows.sort(key=key, reverse=desc)
        for i, (e, (s, n)) in rows:
            cat = cat_of_ext(e)
            iid = "t%d" % i
            self.ty_iid[iid] = e
            t.insert("", "end", iid=iid, text=" " + (disp(e) if e else "(none)"),
                     image=self.icon("chip", cat[1]),
                     values=(cat[0], human(s), (float(s) / total, cat[1]), "{:,}".format(n)))
        if sel in self.ty_iid:
            t.selection_set(sel, notify=False)
            t.see(sel)

    def fill_largest(self, keep=False):
        t = self.largest
        sel = t.selection()[0] if (keep and t.selection()) else None
        t.delete(*t.get_children())
        self.lg_iid.clear()
        col, desc = self.list_sort["largest"]
        t.set_sort(col, desc)
        if not self.stats:
            return
        root_path = self.scan_root.path()
        rows = []
        for i, n in enumerate(self.stats["largest"]):
            if self.sz(n) <= 0:
                break
            where = n.parent.path() if n.parent else ""
            if where.startswith(root_path):
                where = "." + where[len(root_path):] if root_path != "/" else where
            rows.append((i, n, where))
        key = {"#0": lambda r: r[1].name.lower(), "where": lambda r: r[2].lower(),
               "mtime": lambda r: r[1].mtime}.get(col, lambda r: self.sz(r[1]))
        rows.sort(key=key, reverse=desc)
        for i, n, where in rows:
            iid = "l%d" % i
            self.lg_iid[iid] = n
            t.insert("", "end", iid=iid, text=" " + disp(n.name), image=self.node_icon(n),
                     values=(human(self.sz(n)), disp(where), fmt_time(n.mtime)))
        if sel in self.lg_iid:
            t.selection_set(sel, notify=False)
            t.see(sel)
        self._update_left_info()

    def _update_left_info(self):
        if self.stats:
            self.left_info.configure(text="{:,} files · {:,} folders".format(
                self.stats["files"], self.stats["dirs"]))

    def _on_type_select(self, _e):
        sel = self.types.selection()
        if not sel:
            return
        self.hl_ext = self.ty_iid.get(sel[0])
        self.draw_highlight()
        if self.hl_ext is not None and self.stats:
            s, n = self.stats["exts"].get(self.hl_ext, (0, 0))
            self.status_l.configure(text="%s files: %s in %s files — highlighted in the treemap" % (
                disp(self.hl_ext) or "(no extension)", human(s), "{:,}".format(n)))
            if self.mode != 1:
                self.view_seg.set(1, True)

    def _on_largest_select(self, _e):
        sel = self.largest.selection()
        if not sel:
            return
        n = self.lg_iid.get(sel[0])
        if n is None or n.parent is None or not is_under(n, self.scan_root):
            return
        self.selected = n
        if not is_under(n, self.chart_root):
            self.set_chart_root(n.parent)
        else:
            self.draw_highlight()
        self.update_status()

    def _open_selected_largest(self):
        sel = self.largest.selection()
        n = self.lg_iid.get(sel[0]) if sel else None
        if n is not None:
            self.show_in_fm(n)

    # ---------------------------------------------------------------- chart
    def set_chart_root(self, node):
        if node is None:
            return
        self.chart_root = node
        self.update_breadcrumb()
        self.redraw_chart()

    def chart_up(self):
        if self.chart_root is not None and self.chart_root.parent is not None:
            self.set_chart_root(self.chart_root.parent)

    def update_breadcrumb(self):
        for w in self.crumbs.winfo_children():
            w.destroy()
        if self.chart_root is None:
            return
        chain = []
        n = self.chart_root
        while n is not None:
            chain.append(n)
            n = n.parent
        chain.reverse()
        if len(chain) > 5:
            chain = chain[:1] + [None] + chain[-3:]
        for i, n in enumerate(chain):
            if i:
                tk.Label(self.crumbs, text="›", fg=FAINT, bg=PANEL,
                         font=self.f_small).pack(side="left", padx=px(3))
            if n is None:
                tk.Label(self.crumbs, text="…", fg=FAINT, bg=PANEL,
                         font=self.f_small).pack(side="left")
                continue
            last = i == len(chain) - 1
            name = disp(n.name if n.parent is not None else n.path())
            lbl = tk.Label(self.crumbs, text=trunc_mid(name, 28), bg=PANEL,
                           fg=TXT if last else MUTED,
                           font=self.f_bold if last else self.f_small,
                           cursor="" if last else "hand2")
            lbl.pack(side="left")
            if not last:
                lbl.bind("<Button-1>", lambda e, n=n: self.set_chart_root(n))
                lbl.bind("<Enter>", lambda e, l=lbl: l.configure(fg=ACCENT_HI))
                lbl.bind("<Leave>", lambda e, l=lbl: l.configure(fg=MUTED))
        self.btn_up.set_enabled(self.chart_root.parent is not None)

    def schedule_redraw(self):
        if self._redraw_job is not None:
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(90, self.redraw_chart)

    def redraw_chart(self):
        self._redraw_job = None
        c = self.canvas
        c.delete("all")
        self.item2node.clear()
        self.node2item.clear()
        self.item_fill.clear()
        self.hover_item = None
        if self.chart_root is None or self.current_screen is not self.res:
            return
        if self.mode == 1:
            if not self.legend.winfo_ismapped():
                self.legend.pack(fill="x", side="bottom", padx=px(8), pady=(0, px(8)),
                                 before=self.canvas)
            self.draw_treemap()
        else:
            if self.legend.winfo_ismapped():
                self.legend.pack_forget()
            self.draw_sunburst()
        self.draw_highlight()

    def _register(self, item, node, fill):
        self.item2node[item] = node
        self.item_fill[item] = fill
        if node is not None and id(node) not in self.node2item:
            self.node2item[id(node)] = item

    def _empty(self, W, H):
        self.canvas.create_text(W / 2, H / 2, text="This folder is empty", fill=FAINT,
                                font=self.f_h2)

    # ---- sunburst
    def sun_color(self, base, depth, idx, is_dir):
        """Shade of the top-level branch color: deeper rings fade toward the panel, siblings
        alternate slightly so neighbours stay apart, and files are greyed out."""
        c = mix(base, PANEL, min(0.55, 0.09 * depth))
        if idx % 2:
            c = lighten(c, 0.07)
        if not is_dir:
            c = mix(c, "#9aa3b5", 0.55)
        return c

    def draw_sunburst(self):
        c = self.canvas
        W, H = c.winfo_width(), c.winfo_height()
        cx, cy = W / 2.0, H / 2.0
        R = min(W, H) / 2.0 - px(18)
        if R < 60:
            return
        root = self.chart_root
        total = self.sz(root)
        maxd = 7
        r0 = R * 0.23
        ring = (R - r0) / maxd
        if total <= 0 or not root.children:
            self._empty(W, H)
            return
        min_span = 0.45
        drawn = 0
        stack = [(root, 0, 0.0, 360.0, None)]
        sin, cos, rad = math.sin, math.cos, math.radians
        pal = SUN_PALETTE
        while stack and drawn < 14000:
            node, d, a0, a1, base = stack.pop()
            ns = self.sz(node)
            if ns <= 0 or not node.children:
                continue
            scale = (a1 - a0) / ns
            ri, ro = r0 + d * ring, r0 + (d + 1) * ring
            a = a0
            for idx, k in enumerate(node.children):
                span = self.sz(k) * scale
                if span < min_span:
                    break
                b = a + span
                steps = max(2, int(span / 2.0) + 1)
                pts = []
                for i in range(steps + 1):
                    t = rad(a + span * i / steps)
                    pts.append(cx + ro * sin(t))
                    pts.append(cy - ro * cos(t))
                for i in range(steps, -1, -1):
                    t = rad(a + span * i / steps)
                    pts.append(cx + ri * sin(t))
                    pts.append(cy - ri * cos(t))
                kb = base if base is not None else pal[idx % len(pal)]
                col = self.sun_color(kb, d, idx, k.is_dir)
                item = c.create_polygon(pts, fill=col, outline=PANEL, width=max(1, px(1.2)))
                self._register(item, k, col)
                drawn += 1
                if k.is_dir and k.children and d + 1 < maxd:
                    stack.append((k, d + 1, a, b, kb))
                a = b
        # center
        cr = r0 - px(5)
        item = c.create_oval(cx - cr, cy - cr, cx + cr, cy + cr, fill=PANEL2, outline=BORDER)
        self.item2node[item] = None
        self.item_fill[item] = PANEL2
        self.center_item = item
        name = disp(root.name if root.parent is not None else root.path())
        c.create_text(cx, cy - px(10), text=fit_text(self.f_bold, name, cr * 1.7),
                      fill=TXT, font=self.f_bold, state="disabled")
        c.create_text(cx, cy + px(10), text=human(total), fill=MUTED, font=self.f_small,
                      state="disabled")
        if root.parent is not None:
            c.create_text(cx, cy + px(28), text="click to go up", fill=FAINT, font=self.f_tiny,
                          state="disabled")

    # ---- treemap
    def file_color(self, node):
        if node.is_dir:
            return "#56607a"
        return cat_of_ext(ext_of(node.name))[1]

    def draw_treemap(self):
        c = self.canvas
        W, H = c.winfo_width(), c.winfo_height()
        if W < 40 or H < 40:
            return
        root = self.chart_root
        if self.sz(root) <= 0 or not root.children:
            self._empty(W, H)
            self.draw_legend()
            return
        self._tm_count = 0
        self._tm_labels = 0
        pad = px(6)
        self._tm(root, pad, 0, W - pad, H - pad, 0)
        self.draw_legend()

    def _tm(self, node, x0, y0, x1, y1, depth):
        c = self.canvas
        w, h = x1 - x0, y1 - y0
        if w < 1 or h < 1 or not node.children:
            return
        sz = self.sz
        kids = node.children
        total = float(sum(map(sz, kids)))
        if total <= 0:
            return
        area = w * h
        scale = area / total
        minarea = 6.0
        items, sizes = [], []
        acc = 0.0
        for k in kids:
            a = sz(k) * scale
            if a < minarea or len(items) >= 4000:
                break
            items.append(k)
            sizes.append(a)
            acc += a
        rest = area - acc
        if rest >= minarea:
            items.append(None)
            sizes.append(rest)
        if not items:
            return
        rects = squarify(sizes, x0, y0, w, h)
        hdr_h = px(18)
        for k, (rx, ry, rw, rh) in zip(items, rects):
            if self._tm_count > 30000:
                return
            self._tm_count += 1
            if k is None:
                if rw >= 1 and rh >= 1:
                    item = c.create_rectangle(rx, ry, rx + rw, ry + rh, fill=SMALLITEMS,
                                              outline=PANEL, width=1)
                    self._register(item, node, SMALLITEMS)
                continue
            if k.is_dir and k.children and rw >= 8 and rh >= 8:
                fill = DIRBG[depth % 2]
                item = c.create_rectangle(rx, ry, rx + rw, ry + rh, fill=fill, outline=PANEL,
                                          width=1)
                self._register(item, k, fill)
                hdr = hdr_h if (rw >= px(70) and rh >= px(46)) else 0
                if hdr:
                    label = "%s  ·  %s" % (disp(k.name), human(self.sz(k)))
                    c.create_text(rx + px(6), ry + hdr / 2.0 + 1,
                                  text=fit_text(self.f_tiny, label, rw - px(12)),
                                  fill=MUTED, font=self.f_tiny, anchor="w", state="disabled")
                self._tm(k, rx + 2, ry + 2 + hdr, rx + rw - 2, ry + rh - 2, depth + 1)
            else:
                fill = self.file_color(k)
                item = c.create_rectangle(rx, ry, rx + rw, ry + rh, fill=fill, outline=PANEL,
                                          width=1)
                self._register(item, k, fill)
                if rw >= px(64) and rh >= px(20) and self._tm_labels < 400:
                    self._tm_labels += 1
                    t = fit_text(self.f_tiny, disp(k.name), rw - px(10))
                    if t:
                        c.create_text(rx + px(5), ry + px(4), text=t, anchor="nw",
                                      font=self.f_tiny, state="disabled",
                                      fill="#14161c" if is_light(fill) else "#f2f3f7")
                        if rh >= px(36):
                            c.create_text(rx + px(5), ry + px(18), text=human(self.sz(k)),
                                          anchor="nw", font=self.f_tiny, state="disabled",
                                          fill="#2a2d36" if is_light(fill) else "#c9ccd6")

    def draw_legend(self):
        lc = self.legend
        lc.delete("all")
        if self.mode != 1:
            return
        x = px(6)
        y = px(17)
        W = lc.winfo_width()
        for name, col in [(n, c) for n, c, _ in CATEGORIES] + [OTHER_CAT, ("Folder (small)",
                                                                           "#56607a")]:
            tw = self.f_tiny.measure(name)
            if x + tw + px(30) > W:
                break
            round_rect(lc, x, y - px(5), x + px(10), y + px(5), px(3), fill=col, outline="")
            lc.create_text(x + px(15), y, text=name, anchor="w", font=self.f_tiny, fill=MUTED)
            x += tw + px(30)

    # ---- interaction
    def draw_highlight(self):
        c = self.canvas
        c.delete("hl")
        if self.mode == 1 and self.hl_ext is not None:
            cnt = 0
            for item, n in self.item2node.items():
                if n is not None and not n.is_dir and ext_of(n.name) == self.hl_ext:
                    co = c.coords(item)
                    if len(co) == 4:
                        c.create_rectangle(*co, outline="#ffffff", width=2, tags="hl",
                                           state="disabled")
                        cnt += 1
                        if cnt > 5000:
                            break
        n = self.selected
        item = None
        while n is not None:
            item = self.node2item.get(id(n))
            if item is not None:
                break
            if n is self.chart_root:
                break
            n = n.parent
        if item is not None:
            co = c.coords(item)
            if self.mode == 1 and len(co) == 4:
                c.create_rectangle(co[0] + 1, co[1] + 1, co[2] - 1, co[3] - 1, outline="#ffffff",
                                   width=3, tags="hl", state="disabled")
            elif len(co) > 4:
                c.create_polygon(*co, fill="", outline="#ffffff", width=2, tags="hl",
                                 state="disabled")
        c.tag_raise("hl")
        c.tag_raise("tip")

    def _node_at_current(self):
        cur = self.canvas.find_withtag("current")
        if not cur:
            return None, None
        item = cur[0]
        if item not in self.item_fill:
            return None, None
        return item, self.item2node.get(item)

    def _on_canvas_motion(self, e):
        item, node = self._node_at_current()
        c = self.canvas
        if item != self.hover_item:
            if self.hover_item is not None and self.hover_item in self.item_fill:
                try:
                    c.itemconfigure(self.hover_item, fill=self.item_fill[self.hover_item])
                except tk.TclError:
                    pass
            self.hover_item = item
            if item is not None:
                c.itemconfigure(item, fill=lighten(self.item_fill[item], 0.22))
        if item is None:
            c.delete("tip")
            c.configure(cursor="")
            return
        c.configure(cursor="hand2")
        if node is None:
            self._tip(e.x, e.y, ["Go up one level"] if self.chart_root.parent else
                      [disp(self.chart_root.path()), human(self.sz(self.chart_root))])
            return
        tot = self.sz(self.chart_root) or 1
        s = self.sz(node)
        small = self.mode == 1 and self.item_fill.get(item) == SMALLITEMS
        if small:
            lines = ["Many small items", "in " + disp(node.name)]
        else:
            lines = [disp(node.name),
                     "%s   ·   %.1f%% of view" % (human(s), 100.0 * s / tot)]
            if node.is_dir:
                lines.append("{:,} items".format(node.count))
            else:
                lines.append(cat_of_ext(ext_of(node.name))[0])
            rel = []
            n = node.parent
            while n is not None and n is not self.chart_root:
                rel.append(n.name)
                n = n.parent
            if rel:
                lines.append(trunc_mid(disp("/".join(reversed(rel))), 60))
        self._tip(e.x, e.y, lines)

    def _tip(self, x, y, lines):
        c = self.canvas
        c.delete("tip")
        W, H = c.winfo_width(), c.winfo_height()
        t1 = c.create_text(0, 0, text=lines[0], fill=TXT, font=self.f_bold, anchor="nw",
                           state="disabled", tags="tip")
        t2 = None
        if len(lines) > 1:
            t2 = c.create_text(0, 0, text="\n".join(lines[1:]), fill=MUTED, font=self.f_small,
                               anchor="nw", state="disabled", tags="tip")
        b1 = c.bbox(t1)
        w = b1[2] - b1[0]
        h = b1[3] - b1[1]
        if t2:
            b2 = c.bbox(t2)
            w = max(w, b2[2] - b2[0])
            h += (b2[3] - b2[1]) + px(2)
        bw, bh = w + px(20), h + px(14)
        X, Y = x + px(16), y + px(16)
        if X + bw > W - 4:
            X = x - bw - px(12)
        if Y + bh > H - 4:
            Y = y - bh - px(12)
        X, Y = max(4, X), max(4, Y)
        c.coords(t1, X + px(10), Y + px(7))
        if t2:
            c.coords(t2, X + px(10), Y + px(7) + (b1[3] - b1[1]) + px(2))
        bgi = round_rect(c, X, Y, X + bw, Y + bh, px(8), fill="#0b0d12", outline=BORDER,
                         state="disabled", tags="tip")
        c.tag_lower(bgi, t1)
        c.tag_raise("tip")

    def _on_canvas_leave(self, _e):
        if self.hover_item is not None and self.hover_item in self.item_fill:
            try:
                self.canvas.itemconfigure(self.hover_item, fill=self.item_fill[self.hover_item])
            except tk.TclError:
                pass
        self.hover_item = None
        self.canvas.delete("tip")

    def _on_canvas_click(self, _e):
        item, node = self._node_at_current()
        if item is None:
            return
        if node is None:
            self.chart_up()
            return
        self.select_node(node)

    def _on_canvas_double(self, _e):
        item, node = self._node_at_current()
        if node is None:
            return
        target = node if (node.is_dir and node.children) else node.parent
        if target is not None and target is not self.chart_root:
            self.set_chart_root(target)

    def _on_canvas_rclick(self, e):
        item, node = self._node_at_current()
        if node is None:
            return
        self.select_node(node)
        self.context_menu(node, e.x_root, e.y_root)

    def _on_list_rclick(self, e, tree):
        iid = tree.identify_row(e.y)
        if not iid:
            return
        tree.selection_set(iid)
        node = self.iid2node.get(iid) if tree is self.tree else self.lg_iid.get(iid)
        if node is None:
            return
        self.root.update_idletasks()
        self.context_menu(node, e.x_root, e.y_root)

    # --------------------------------------------------------- file actions
    def context_menu(self, node, x, y):
        # The entries only name an action; the node itself is kept in self._ctx_node, so a
        # closed menu holds no reference to the scan tree.
        self._ctx_node = node
        act = self._ctx_action
        busy = self.busy
        e = []
        if node.is_dir:
            e.append(dict(label="Open in file manager", icon="open", command=lambda: act("open")))
            if node.children:
                e.append(dict(label="Show in chart", icon="chart", command=lambda: act("chart")))
            e.append(dict(label="Rescan this folder", icon="refresh", enabled=not busy,
                          command=lambda: act("rescan")))
        else:
            e.append(dict(label="Open file", icon="open", command=lambda: act("open")))
            e.append(dict(label="Show in file manager", icon="folder",
                          command=lambda: act("reveal")))
        e.append(dict(label="Copy path", icon="copy", command=lambda: act("copy")))
        if node is not self.scan_root:
            e.append(None)
            e.append(dict(label="Move to Trash", icon="trash", shortcut="Del", enabled=not busy,
                          command=lambda: act("trash")))
            e.append(dict(label="Delete permanently…", icon="x", shortcut="Shift+Del",
                          danger=True, enabled=not busy, command=lambda: act("delete")))
        name = disp(node.name if node.parent is not None else node.path())
        if node.is_dir:
            sub = "Folder · %s · %s items" % (human(self.sz(node)), "{:,}".format(node.count))
        else:
            sub = "%s · %s" % (cat_of_ext(ext_of(node.name))[0], human(self.sz(node)))
        self.menu.popup(e, x + 2, y + 2, header=(name, sub))

    def _ctx_action(self, what):
        node, self._ctx_node = self._ctx_node, None
        if node is None or self.scan_root is None or not is_under(node, self.scan_root):
            return
        {"open": self.open_path, "reveal": self.show_in_fm, "copy": self.copy_path,
         "chart": self.set_chart_root, "rescan": self.rescan_node,
         "trash": lambda n: self.delete_node(n, False),
         "delete": lambda n: self.delete_node(n, True)}[what](node)

    def _exists_or_warn(self, node):
        p = node.path()
        if os.path.lexists(p):
            return True
        self.alert("No longer exists", "%s\n\nwas moved or deleted since the scan. Rescan to "
                   "update the results." % disp(p))
        return False

    def open_path(self, node):
        if not self._exists_or_warn(node):
            return
        if not popen_detached(["xdg-open", node.path()]):
            self.alert("Could not open", "xdg-open is not available.")

    def show_in_fm(self, node):
        if not self._exists_or_warn(node):
            return
        p = node.path()
        if shutil.which("dolphin"):
            popen_detached(["dolphin", "--select", p])
        else:
            popen_detached(["xdg-open", os.path.dirname(p) if not node.is_dir else p])

    def copy_path(self, node):
        self.root.clipboard_clear()
        self.root.clipboard_append(disp(node.path()))
        self.status_l.configure(text="Copied: %s" % disp(node.path()))

    def delete_node(self, node, permanent):
        if self.busy or node is self.scan_root or node.parent is None:
            return
        path = node.path()
        what = "folder" if node.is_dir else "file"
        if permanent:
            ok = self.confirm(
                "Delete permanently?",
                "%s\n\nThis %s (%s%s) will be deleted forever. This cannot be undone." % (
                    disp(path), what, human(self.sz(node)),
                    (", {:,} items".format(node.count) if node.is_dir else "")),
                "Delete forever", danger=True)
        else:
            ok = self.confirm(
                "Move to Trash?",
                "%s\n\nThis %s (%s) will be moved to the Trash. You can restore it from the "
                "Trash in Dolphin." % (disp(path), what, human(self.sz(node))),
                "Move to Trash", danger=False)
        if not ok:
            return

        def fn():
            if permanent:
                if node.is_dir and not os.path.islink(path):
                    errs = []
                    shutil.rmtree(path, onexc=lambda f, p, e: errs.append(e))
                    if errs:
                        raise errs[0]
                else:
                    os.remove(path)
            else:
                move_to_trash(path)

        def done(_r, err):
            self.busy = False
            self._set_buttons()
            if err is not None:
                self.alert("Could not delete", "%s\n\n%s" % (disp(path), err))
                if os.path.lexists(path) and node.is_dir:
                    self.rescan_node(node)
                return
            self.remove_node(node)
            self.status_l.configure(text="%s: %s" % ("Deleted" if permanent else "Moved to Trash",
                                                     disp(path)))

        self.busy = True
        self._set_buttons()
        self.status_l.configure(text="%s %s…" % ("Deleting" if permanent else "Moving to Trash",
                                                 disp(path)))
        self.run_bg(fn, done)

    def remove_node(self, node):
        p = node.parent
        try:
            p.children.remove(node)
        except ValueError:
            return
        node.parent = None   # detached: no longer part of the scan
        ds, da, dc = node.size, node.asize, node.count + 1
        a = p
        while a is not None:
            a.size -= ds
            a.asize -= da
            a.count -= dc
            a = a.parent
        self._tree_forget(str(id(node)))
        self._refresh_rows(p)
        if is_under(self.selected, node):
            self.selected = p
        if is_under(self.chart_root, node):
            self.chart_root = p
        self.update_breadcrumb()
        self.redraw_chart()
        self.update_status()
        self.recompute_stats(free=node)

    def _tree_forget(self, iid):
        """Delete a tree row and drop the row->node entries of it and everything under it."""
        if not self.tree.exists(iid):
            return
        stack = [iid]
        while stack:
            i = stack.pop()
            self.iid2node.pop(i, None)
            stack.extend(self.tree.get_children(i))
        self.tree.delete(iid)

    def _refresh_rows(self, p):
        a = p
        while a is not None:
            iid = str(id(a))
            if self.tree.exists(iid):
                self.tree.item(iid, values=self.row_values(a))
            a = a.parent
        piid = str(id(p))
        if self.tree.exists(piid):
            for ciid in self.tree.get_children(piid):
                n = self.iid2node.get(ciid)
                if n is not None and n.parent is p:
                    self.tree.item(ciid, values=self.row_values(n))

    def rescan_node(self, node):
        if self.busy:
            return
        if node is self.scan_root:
            self.rescan_all()
            return
        path = node.path()
        sc = Scanner(path, cross_fs=self.cross_fs.get(), apparent=self._apparent,
                     with_stats=False)
        self.busy = True
        self._set_buttons()
        sc.start()

        def poll():
            if not sc.done:
                self.status_l.configure(text="Rescanning %s — %s files, %s" % (
                    disp(path), "{:,}".format(sc.files), human(sc.bytes)))
                self.root.after(80, poll)
                return
            self.busy = False
            self._set_buttons()
            if sc.root is None:
                self.alert("Rescan failed", str(sc.error))
                return
            new, old = sc.root, node
            p = old.parent
            if p is None or not any(c is old for c in p.children):
                return
            new.name = old.name
            new.parent = p
            for i, c in enumerate(p.children):
                if c is old:
                    p.children[i] = new
                    break
            old.parent = None   # detached: no longer part of the scan
            ds, da, dc = new.size - old.size, new.asize - old.asize, new.count - old.count
            key = self.sz
            a = p
            while a is not None:
                a.size += ds
                a.asize += da
                a.count += dc
                a.children.sort(key=key, reverse=True)
                a = a.parent
            if is_under(self.selected, old):
                self.selected = new
            if is_under(self.chart_root, old):
                self.chart_root = new
            self.tree_reset()
            self.update_breadcrumb()
            self.redraw_chart()
            self.update_status()
            self.recompute_stats(free=old)

        poll()

    def empty_trash_flow(self):
        if self.busy:
            return
        self.busy = True
        self._set_buttons()
        self.status_l.configure(text="Measuring the Trash…")

        def measured(res, err):
            self.busy = False
            self._set_buttons()
            self.status_l.configure(text="")
            if err is not None:
                self.alert("Could not read the Trash", str(err))
                return
            dirs, size, items = res
            if items == 0 and size < 64 * 1024:
                self.alert("Trash is empty", "There is nothing in the Trash.")
                return
            where = "\n".join("  " + disp(d) for d in dirs)
            if not self.confirm(
                    "Empty Trash?",
                    "%s items (%s) will be deleted forever. This cannot be undone.\n\n"
                    "Trash folders:\n%s" % ("{:,}".format(items), human(size), where),
                    "Empty Trash", danger=True):
                return
            self.busy = True
            self._set_buttons()
            self.status_l.configure(text="Emptying the Trash (%s)…" % human(size))

            def emptied(errs, err2):
                self.busy = False
                self._set_buttons()
                errs = list(errs or []) + ([str(err2)] if err2 is not None else [])
                if errs:
                    self.alert("Some items could not be deleted",
                               "\n".join(errs[:8]) + ("\n…" if len(errs) > 8 else ""))
                self.status_l.configure(text="Trash emptied — freed up to %s" % human(size))
                if self.current_screen is self.home:
                    self.refresh_drives()
                self._refresh_after_trash(dirs)

            self.run_bg(lambda: empty_trash(dirs), emptied)

        def measure():
            dirs = trash_dirs()
            size, items = trash_usage(dirs)
            return dirs, size, items

        self.run_bg(measure, measured)

    def find_node(self, path):
        root = self.scan_root
        if root is None:
            return None
        rp = root.path()
        try:
            rel = os.path.relpath(path, rp)
        except ValueError:
            return None
        if rel == ".":
            return root
        if rel.startswith(".."):
            return None
        n = root
        for part in rel.split(os.sep):
            n = next((c for c in (n.children or ()) if c.name == part), None)
            if n is None:
                return None
        return n

    def _refresh_after_trash(self, dirs):
        """Rescan the trash folders inside the current scan so the views drop the freed space."""
        if self.scan_root is None:
            return
        nodes = [n for n in (self.find_node(d) for d in dirs) if n is not None]
        if not nodes:
            return

        def step():
            if self.busy:
                self.root.after(100, step)
                return
            if nodes:
                n = nodes.pop(0)
                if is_under(n, self.scan_root):
                    self.rescan_node(n)
                self.root.after(100, step)

        step()

    def recompute_stats(self, free=None):
        """Refresh the file-type and largest-file lists in the background. `free` is a
        subtree that was removed from the scan; it is torn down once the lists (which may
        still point into it) have been rebuilt."""
        root = self.scan_root
        app = self._apparent
        if root is None:
            teardown_async(free)
            return

        def done(res, err):
            if err is None and root is self.scan_root:
                self.stats = res
                self.fill_types()
                self.fill_largest()
                self.update_status()
            if free is not None and not is_under(self.selected, free) and \
                    not is_under(self.chart_root, free):
                teardown_async(free)

        self.run_bg(lambda: compute_stats(root, app), done)

    def _set_size_mode(self, apparent):
        self._apparent = bool(apparent)
        self.sz = operator.attrgetter("asize" if apparent else "size")
        if self.apparent.get() != self._apparent:
            self.apparent.set(self._apparent)

    def _apparent_changed(self):
        want = self.apparent.get()
        if self.busy:
            # Can't re-sort while a scan or another job is running; undo the click.
            self.apparent.set(self._apparent)
            self.status_l.configure(text="Busy — try again when the current task finishes")
            return
        if self.scan_root is None:
            self._set_size_mode(want)
            return
        root = self.scan_root

        def fn():
            sort_tree(root, want, inplace=False)
            return compute_stats(root, want)

        def done(res, err):
            self.busy = False
            self._set_buttons()
            if err is not None or root is not self.scan_root:
                self.apparent.set(self._apparent)
                return
            self._set_size_mode(want)
            self.stats = res
            self.tree_reset()
            self.fill_types()
            self.fill_largest()
            self.redraw_chart()
            self.update_status()

        self.busy = True
        self._set_buttons()
        self.status_l.configure(text="Re-sorting by %s…" % ("apparent size" if want else
                                                            "size on disk"))
        self.run_bg(fn, done)

    # -------------------------------------------------------------- utility
    def _on_tk_error(self, exc, val, tb):
        """Keep the app alive if a UI callback fails: log it and say so in the status bar."""
        import traceback
        traceback.print_exception(exc, val, tb, file=sys.stderr)
        try:
            self.status_l.configure(text="Something went wrong: %s (details in terminal)" % val,
                                    fg="#ff8a94")
            self.root.after(6000, lambda: self.status_l.configure(fg=MUTED))
        except tk.TclError:
            pass

    def run_bg(self, fn, done):
        box = {}

        def work():
            try:
                box["r"] = fn()
            except BaseException as e:  # noqa: BLE001
                box["e"] = e

        th = threading.Thread(target=work, daemon=True)
        th.start()

        def poll():
            if th.is_alive():
                self.root.after(40, poll)
            else:
                done(box.get("r"), box.get("e"))

        self.root.after(40, poll)

    def update_status(self):
        n = self.selected
        if n is not None:
            parts = [disp(n.path()), human(self.sz(n))]
            if n.is_dir:
                parts.append("{:,} items".format(n.count))
            self.status_l.configure(text="   ·   ".join(parts))
        r = self.scan_root
        if r is not None:
            info = self.scan_info
            txt = "%s %s in %.1fs" % ("Partial scan:" if info.get("cancelled") else "Scanned",
                                     human(self.sz(r)), info.get("elapsed", 0))
            if info.get("errors"):
                txt += "   ·   %s unreadable folders" % "{:,}".format(info["errors"])
            txt += "   ·   " + ("apparent size" if self._apparent else "size on disk")
            self.status_r.configure(text=txt)

    def _dialog(self, title, message, buttons, icon="info"):
        self.menu.close()
        top = tk.Toplevel(self.root, bg=PANEL)
        top.title(title)
        top.transient(self.root)
        top.resizable(False, False)
        result = [None]
        box = tk.Frame(top, bg=PANEL)
        box.pack(fill="both", expand=True, padx=px(24), pady=(px(22), px(18)))
        top_row = tk.Frame(box, bg=PANEL)
        top_row.pack(fill="x")
        col = DANGER if icon == "warn" else ACCENT
        badge = tk.Canvas(top_row, width=px(40), height=px(40), bg=PANEL, highlightthickness=0)
        badge.pack(side="left", anchor="n", padx=(0, px(16)))
        badge.create_oval(0, 0, px(40), px(40), fill=mix(col, PANEL, 0.78), outline="")
        draw_icon(badge, icon, px(10), px(10), px(20), col, bg=mix(col, PANEL, 0.78))
        text = tk.Frame(top_row, bg=PANEL)
        text.pack(side="left", fill="x", expand=True)
        tk.Label(text, text=title, font=self.f_h2, fg=TXT, bg=PANEL).pack(anchor="w")
        tk.Label(text, text=message, font=self.f_body, fg=MUTED, bg=PANEL, justify="left",
                 wraplength=px(420)).pack(anchor="w", pady=(px(6), 0))
        tk.Frame(box, bg=BORDER, height=1).pack(fill="x", pady=(px(20), px(14)))
        row = tk.Frame(box, bg=PANEL)
        row.pack(fill="x")

        def close(v):
            result[0] = v
            top.destroy()

        for text, kind, value in reversed(buttons):
            RoundButton(row, text, (lambda v=value: close(v)), kind=kind, font=self.f_body,
                        bg=PANEL).pack(side="right", padx=(px(8), 0))
        top.bind("<Escape>", lambda e: close(None))
        top.bind("<Return>", lambda e: close(buttons[-1][2]))
        top.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - top.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - top.winfo_reqheight()) // 3
        top.geometry("+%d+%d" % (max(0, x), max(0, y)))
        try:
            top.wait_visibility()
            top.grab_set()
        except tk.TclError:
            pass
        top.focus_set()
        self.root.wait_window(top)
        return result[0]

    def confirm(self, title, message, ok_text, danger=False):
        return bool(self._dialog(title, message, [("Cancel", "default", False),
                                                  (ok_text, "danger" if danger else "primary",
                                                   True)], icon="warn" if danger else "info"))

    def alert(self, title, message):
        self._dialog(title, message, [("OK", "primary", True)])

    def _about(self):
        self.alert("About LXSTAT", "LXSTAT %s\nA disk usage analyzer for Linux.\n\n"
                   "Built with Python %s and Tk %s — no third-party dependencies.\n\n"
                   "Sizes are 'size on disk' (allocated blocks) by default; hard-linked files "
                   "are counted once. Scans stay on one filesystem unless enabled in Options."
                   % (APP_VERSION, sys.version.split()[0], tk.TkVersion))

    def _bind_keys(self):
        r = self.root
        r.bind("<F5>", lambda e: self.rescan_all())
        r.bind("<Control-r>", lambda e: self.rescan_all())
        r.bind("<Control-o>", lambda e: self.choose_folder())
        r.bind("<Control-q>", lambda e: r.destroy())
        r.bind("<Alt-Up>", lambda e: self.chart_up())
        r.bind("<BackSpace>", lambda e: self.chart_up())
        r.bind("<Delete>", lambda e: self._key_delete(False))
        r.bind("<Shift-Delete>", lambda e: self._key_delete(True))
        r.bind("<Escape>", lambda e: self.stop_scan() if self.scanner else None)

    def _key_delete(self, permanent):
        if self.current_screen is self.res and self.selected is not None:
            self.delete_node(self.selected, permanent)

    def run(self):
        self.root.mainloop()


def main():
    path = None
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if "-h" in sys.argv or "--help" in sys.argv:
        print("Usage: lxstat [FOLDER]   (or ./run.sh [FOLDER])\n\nLXSTAT %s, disk usage analyzer. "
              "Optionally pass a folder to scan right away.\n\n"
              "  -h, --help     show this help\n  -V, --version  show the version\n\n"
              "Env: LXSTAT_SCALE=1.5 to force UI scaling." % APP_VERSION)
        return
    if "-V" in sys.argv or "--version" in sys.argv:
        print("LXSTAT %s" % APP_VERSION)
        return
    if args:
        path = args[0]
    try:
        app = App(path)
    except tk.TclError as e:
        print("LXSTAT could not open a window: %s\n(Is a graphical session running?)" % e,
              file=sys.stderr)
        sys.exit(1)
    app.run()


if __name__ == "__main__":
    main()
