# LXSTAT

A disk usage analyzer for Linux (in the spirit of WinDirStat / Baobab).
Written in plain Python 3 + Tkinter: standard library only, no packages to install.

## Run

```bash
./run.sh            # opens the drive picker
./run.sh ~/Videos   # scans a folder straight away
```

## Features

- Drive picker with usage bars for every mounted disk, plus Home / any folder
- Fast scan with live progress (files, folders, size, current path), can be stopped
- **Folders** tree sorted by size with % of parent, item counts and modified date
- **Sunburst** (Baobab style) and **Treemap** (WinDirStat style, colored by file type) views;
  hover for details, click to select, double-click to zoom in, Backspace / ↑ Up to go back
- **File types** tab: space per extension; selecting one outlines those files in the treemap
- **Largest files** tab: top 500 files across the scan
- Right-click: open, show in Dolphin, copy path, rescan folder, Move to Trash, delete permanently
- **Empty Trash** button (header and home screen): shows the Trash size, asks, then empties
  your home Trash and any per-drive `.Trash-UID` folders, same as Dolphin's Empty Trash
- Options: apparent size vs. size on disk, cross filesystem boundaries
- Hard links are counted once; other mounted filesystems (and /proc, /sys) are skipped by default

## Keys

| Key | Action |
| --- | --- |
| F5 / Ctrl+R | Rescan |
| Ctrl+O | Open folder |
| Backspace / Alt+Up | Chart up one level |
| Delete / Shift+Delete | Move to Trash / delete permanently (asks first) |
| Esc | Stop scan |

Folders you can't read show as "permission denied" and are counted in the status bar.
Set `LXSTAT_SCALE=1.5 ./run.sh` to force a UI scale on HiDPI screens.
