# DVD/VOB to MP4

A small GUI and CLI tool to merge DVD `VOB` files into a single easy-to-play `MP4`.

It was made especially for ** DVDs transferred from cassette tapes **: wedding videos, VHS/camcorder tapes, Hi8/Digital8, miniDV, and other home videos that were recorded to DVD and now exist as `VTS_*.VOB` files. The result is one MP4 per event that can be played directly from USB on a TV, without swapping discs or navigating DVD menus.

If you are searching for a way to convert **cassette to DVD to MP4**, **VHS DVD to MP4**, **camcorder DVD VOB to MP4**, or **old wedding DVD to USB**, this tool is for that workflow.

> Note: cassette-to-DVD recordings often have odd VOB timestamps or menu files. This tool reads the VOB parts in order and feeds them directly to `ffmpeg`, which avoids many of the problems caused by imperfect DVD authoring.

## Features

- Converts VOB files to one MP4 per disc/folder
- H.264 video + AAC stereo audio via `ffmpeg`
- Automatic VOB ordering by filename/number (`VTS_01_1.VOB`, `VTS_01_2.VOB`, ...)
- Manual ordering mode in the GUI: scan, then move/remove VOB parts before converting
- Live progress monitor: percent, GB read/total, ffmpeg time/speed, and log output
- Batch mode: select a parent folder (e.g. a USB drive) and convert every subfolder containing VOBs
- Works on Linux and Windows

## Files

- `dvd-to-mp4-gui.py` — main GUI app (Linux/Windows)
- `dvd-to-mp4-gui-windows.bat` — Windows launcher
- `dvd-to-mp4.sh` — Linux CLI converter
- `DVD-to-MP4.desktop.example` — example Linux desktop launcher

## Requirements

### Both platforms

- Python 3 (GUI only)
- `ffmpeg` available in `PATH`, or `ffmpeg.exe` placed next to the GUI script on Windows

The GUI uses Python's built-in `tkinter`. Most Python 3 installs include it.

### Linux

Install ffmpeg if needed:

```bash
# Arch / SteamOS
sudo pacman -S ffmpeg

# Debian / Ubuntu
sudo apt install ffmpeg
```

For reading from a mounted DVD with restricted permissions, the tools use passwordless `sudo -n` where available. If your user cannot use `sudo -n`, run the script/GUI from a terminal with appropriate permissions or copy the VOB files to a readable folder first.

### Windows

Install Python 3 and ffmpeg, for example:

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
```

Then put `dvd-to-mp4-gui.py` and `dvd-to-mp4-gui-windows.bat` in the same folder and run the `.bat` file.

## GUI usage

```bash
python3 dvd-to-mp4-gui.py
```

1. Select a source:
   - a DVD mount/drive containing `VIDEO_TS`, or
   - a folder containing `.VOB` files
2. Click **Scan VOBs**.
3. Choose the merge order:
   - **Auto** — sort by filename/number
   - **Manual** — use **Up**, **Down**, and **Remove** to choose exact order
4. Choose the output `.mp4` path.
5. Click **Start Convert**.

For batch conversion:

1. Click **Batch Convert Folders...**
2. Select the parent folder containing multiple VOB folders.
3. Confirm the list.

Each subfolder with VOB files is converted into its own `<folder name>.mp4` in that folder. Batch mode uses automatic numeric/filename ordering.

## CLI usage (Linux)

Single folder:

```bash
./dvd-to-mp4.sh "Output.mp4" "/path/to/VOB-folder"
```

From DVD drive (auto-detect/mount `/dev/sr0` where possible):

```bash
./dvd-to-mp4.sh "/path/to/Output.mp4"
```

The CLI selects the largest `VTS_XX_*` title set and merges its VOB parts in filename order.

## Notes

- This tool is for VOB files/DVDs you are allowed to read and copy. It does not bypass DVD encryption/CSS.
- The default quality is CRF 20. Lower CRF means better quality and larger files; higher CRF means smaller files.
- Re-encoding to H.264 often produces a much smaller MP4 than the original MPEG-2 VOBs while keeping similar visual quality.

## Contributors

See [CREDITS.md](CREDITS.md).

## License

No license file is included by default. Add one if you want to define reuse terms.
