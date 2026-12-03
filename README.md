<div align="center">

# 📊 LXSTAT

**See where your disk space went.**

A fast, clean disk usage analyzer for Linux, in the spirit of WinDirStat and Baobab.

![Platform](https://img.shields.io/badge/platform-Linux-6d8dff)
![Python](https://img.shields.io/badge/python-3-3776AB)
![Dependencies](https://img.shields.io/badge/dependencies-none-2ea44f)
![License](https://img.shields.io/badge/license-GPL--3.0-blue)

[Quick start](#quick-start) · [Features](#features) · [Shortcuts](#keyboard-shortcuts) · [FAQ](#faq)

</div>

---

## Why LXSTAT

- **Zero dependencies.** Pure Python standard library plus Tkinter. Nothing to `pip install`.
- **One command.** Clone it and run `./run.sh`.
- **Built for big drives.** It scans over a million files with live progress and stays light on memory.
- **Safe by default.** Every delete asks first, and Move to Trash is always offered.

## Quick start

```bash
git clone https://github.com/narl3yyy-svg/LXSTAT.git
cd LXSTAT
./run.sh
```

To scan one folder straight away, pass its path:

```bash
./run.sh ~/Videos
```

> **Tkinter missing?** On Ubuntu and Debian it is one package:
>
> ```bash
> sudo apt install python3-tk
> ```

## Features

### 🗂 Scan anything
- A drive picker shows every mounted disk with a usage bar, plus Home, any folder, and your Trash
- A live progress view shows files, folders, total size and the current path, and you can stop at any time
- Hard links are counted once
- `/proc`, `/sys` and other mounted filesystems are skipped unless you turn that on

### 📈 Two ways to see it
| View | Best for |
| --- | --- |
| **Sunburst** | Folder structure at a glance, ring by ring |
| **Treemap** | Spotting big files, colored by file type |

Hover over anything for details, click to select it, and double-click to zoom in.
Use **Backspace** or **↑ Up** to go back out.

### 🔎 Three ways to list it
- **Folders**: a tree sorted by size, with % of parent, item count and modified date
- **File types**: space used by each extension. Selecting one highlights those files in the treemap.
- **Largest files**: the 500 biggest files across the whole scan

### 🧹 Clean up in place
Right-click any file or folder to:
- Open it, or show it in your file manager
- Copy its path
- Rescan just that folder
- **Move it to Trash** or **delete it permanently** (both ask first)

**Empty Trash** shows how much space the Trash is using, asks, then empties your home Trash and the Trash folder on every drive.

### ⚙️ Options
- **Apparent size** or **size on disk**
- **Cross filesystem boundaries** to follow other mounts inside a scan

## Keyboard shortcuts

| Key | Action |
| --- | --- |
| <kbd>F5</kbd> / <kbd>Ctrl</kbd>+<kbd>R</kbd> | Rescan |
| <kbd>Ctrl</kbd>+<kbd>O</kbd> | Open a folder |
| <kbd>Backspace</kbd> / <kbd>Alt</kbd>+<kbd>↑</kbd> | Chart up one level |
| <kbd>Delete</kbd> | Move to Trash |
| <kbd>Shift</kbd>+<kbd>Delete</kbd> | Delete permanently |
| <kbd>Esc</kbd> | Stop scan |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd> | Quit |

## FAQ

**Some folders say "permission denied".**
LXSTAT runs as your own user, so it can't read folders that belong to root. These folders are listed and counted in the status bar. Their contents aren't included in the totals.

**The UI is tiny (or huge) on my HiDPI screen.**
Set the scale yourself:

```bash
LXSTAT_SCALE=1.5 ./run.sh
```

**Why are the sizes different from `ls`?**
By default LXSTAT shows *size on disk*, the blocks actually used. Switch to **apparent size** under **Options** to match `ls -l`.

## License

[GPL-3.0](LICENSE)
