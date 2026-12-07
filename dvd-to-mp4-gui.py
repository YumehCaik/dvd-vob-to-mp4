#!/usr/bin/env python3
"""
DVD/VOB -> MP4 converter (GUI)
- Works on Linux, Windows, and macOS (needs Python 3 + ffmpeg in PATH)
- Merges VOB parts in correct filename order into a single MP4
- Shows live progress
"""
import os
import re
import subprocess
import threading
import queue
import sys
import shutil
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP_TITLE = "DVD/VOB to MP4"


def is_windows():
    return os.name == 'nt'


def is_mac():
    return sys.platform == 'darwin'


def is_linux():
    return not is_windows() and not is_mac()


def stat_size(path):
    try:
        return os.path.getsize(path)
    except Exception:
        if is_windows():
            return 0
        fmt = '-f%z' if is_mac() else '-c%s'
        r = subprocess.run(['sudo', '-n', 'stat', fmt, path], capture_output=True, text=True)
        if r.returncode == 0:
            try:
                return int(r.stdout.strip())
            except Exception:
                pass
    return 0


def which_ffmpeg():
    name = 'ffmpeg.exe' if is_windows() else 'ffmpeg'
    p = shutil.which(name) or shutil.which('ffmpeg')
    if p:
        return p
    # common Windows locations next to script
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in [os.path.join(here, name), os.path.join(here, 'ffmpeg', 'bin', name)]:
        if os.path.isfile(cand):
            return cand
    return 'ffmpeg'


def listdir_safe(path):
    try:
        return os.listdir(path)
    except PermissionError:
        r = subprocess.run(['sudo', '-n', 'ls', path], capture_output=True, text=True)
        if r.returncode == 0:
            return [x for x in r.stdout.splitlines() if x.strip()]
        raise
    except Exception:
        raise


def find_vobs(source):
    """Return (selected_vobs, vts_dir)."""
    src = source
    for sub in ("VIDEO_TS", "video_ts"):
        p = os.path.join(src, sub)
        if os.path.isdir(p):
            src = p
            break
        # sudo check
        if not is_windows():
            r = subprocess.run(['sudo', '-n', 'test', '-d', p])
            if r.returncode == 0:
                src = p
                break

    # list vobs
    names = []
    try:
        names = listdir_safe(src)
    except Exception:
        pass
    vobs = [os.path.join(src, n) for n in names if n.lower().endswith('.vob')]

    if not vobs and not is_windows():
        r = subprocess.run(['sudo', '-n', 'find', src, '-maxdepth', '1', '-type', 'f'], capture_output=True, text=True)
        for line in r.stdout.splitlines():
            line = line.strip()
            if line.lower().endswith('.vob'):
                vobs.append(line)

    vobs.sort(key=lambda p: os.path.basename(p).lower())
    if not vobs:
        return [], src

    # group by VTS title
    groups = {}
    for p in vobs:
        m = re.search(r'VTS_(\d\d)_(\d+)\.VOB$', os.path.basename(p), re.I)
        if m:
            title = m.group(1)
            if title == '00':
                continue
            groups.setdefault(title, []).append(p)

    if groups:
        def group_size(t):
            total = 0
            for fp in groups[t]:
                try:
                    total += os.path.getsize(fp)
                except Exception:
                    total += stat_size(fp)
            return total
        main = max(groups.keys(), key=group_size)
        selected = sorted(groups[main], key=lambda p: os.path.basename(p).lower())
        selected = [p for p in selected if not re.search(r'_0+\.VOB$', os.path.basename(p), re.I)] or selected
        return selected, src

    return vobs, src


def get_size(path):
    return stat_size(path)


def detect_dvd():
    if is_mac():
        # macOS mounts discs/USB drives under /Volumes
        volumes = '/Volumes'
        try:
            names = os.listdir(volumes)
        except Exception:
            names = []
        for name in names:
            if not name or name.startswith('.'):
                continue
            root = os.path.join(volumes, name)
            for marker in ('VIDEO_TS', 'video_ts'):
                if os.path.isdir(os.path.join(root, marker)):
                    return root
            try:
                for entry in os.listdir(root):
                    if entry.lower().endswith('.vob'):
                        return root
            except Exception:
                pass
        return ''

    if is_windows():
        # return first drive that has VIDEO_TS
        import string
        for letter in string.ascii_uppercase:
            root = f"{letter}:\\"
            if os.path.exists(os.path.join(root, 'VIDEO_TS')):
                return root
        return ''
    try:
        r = subprocess.run(['lsblk', '-ndo', 'MOUNTPOINT', '/dev/sr0'], capture_output=True, text=True)
        mp = r.stdout.strip().splitlines()[0].strip() if r.stdout.strip() else ''
        if mp:
            return mp
    except Exception:
        pass
    try:
        r = subprocess.run(['udisksctl', 'mount', '-b', '/dev/sr0'], capture_output=True, text=True)
        out = (r.stdout or '') + (r.stderr or '')
        m = re.search(r'at (.+)\.?$', out.strip(), re.M)
        if m:
            return m.group(1).strip().rstrip('.')
        r2 = subprocess.run(['lsblk', '-ndo', 'MOUNTPOINT', '/dev/sr0'], capture_output=True, text=True)
        mp = r2.stdout.strip().splitlines()[0].strip() if r2.stdout.strip() else ''
        if mp:
            return mp
    except Exception:
        pass
    return ''


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry('860x600')
        self.proc = None
        self.stop_requested = False
        self.q = queue.Queue()
        self._build()
        self.after(100, self._poll)

    def _build(self):
        pad = {'padx': 8, 'pady': 5}
        frm = ttk.Frame(self)
        frm.pack(fill='both', expand=True, padx=10, pady=10)

        ttk.Label(frm, text="Source (DVD drive/mount OR folder with VOB files):").grid(row=0, column=0, sticky='w', **pad)
        src_row = ttk.Frame(frm)
        src_row.grid(row=1, column=0, sticky='ew', **pad)
        src_row.columnconfigure(0, weight=1)
        self.src_var = tk.StringVar()
        ttk.Entry(src_row, textvariable=self.src_var).grid(row=0, column=0, sticky='ew')
        ttk.Button(src_row, text="Browse...", command=self.browse_src).grid(row=0, column=1, padx=6)
        ttk.Button(src_row, text="Detect DVD", command=self.detect_dvd).grid(row=0, column=2)

        ttk.Label(frm, text="Output MP4 file:").grid(row=2, column=0, sticky='w', **pad)
        out_row = ttk.Frame(frm)
        out_row.grid(row=3, column=0, sticky='ew', **pad)
        out_row.columnconfigure(0, weight=1)
        self.out_var = tk.StringVar()
        ttk.Entry(out_row, textvariable=self.out_var).grid(row=0, column=0, sticky='ew')
        ttk.Button(out_row, text="Save as...", command=self.browse_out).grid(row=0, column=1, padx=6)

        opts = ttk.Frame(frm)
        opts.grid(row=4, column=0, sticky='w', **pad)
        ttk.Label(opts, text="Quality (CRF, lower=better/bigger):").pack(side='left')
        self.crf_var = tk.StringVar(value='20')
        ttk.Spinbox(opts, from_=16, to=30, width=5, textvariable=self.crf_var).pack(side='left', padx=6)
        ttk.Label(opts, text="  (18-20 good for DVD/wedding videos)").pack(side='left')

        orderfrm = ttk.LabelFrame(frm, text="VOB merge order")
        orderfrm.grid(row=5, column=0, sticky='ew', **pad)
        orderfrm.columnconfigure(0, weight=1)
        self.order_mode = tk.StringVar(value='auto')
        orow = ttk.Frame(orderfrm)
        orow.grid(row=0, column=0, sticky='w', padx=6, pady=4)
        ttk.Radiobutton(orow, text="Auto (sort by filename/number)", variable=self.order_mode, value='auto', command=self._on_order_mode).pack(side='left')
        ttk.Radiobutton(orow, text="Manual (select/reorder below)", variable=self.order_mode, value='manual', command=self._on_order_mode).pack(side='left', padx=10)
        ttk.Button(orow, text="Scan VOBs", command=self.scan_vobs).pack(side='left', padx=10)

        listrow = ttk.Frame(orderfrm)
        listrow.grid(row=1, column=0, sticky='ew', padx=6, pady=4)
        listrow.columnconfigure(0, weight=1)
        self.vob_list = tk.Listbox(listrow, height=5, selectmode=tk.EXTENDED, exportselection=False)
        self.vob_list.grid(row=0, column=0, sticky='ew')
        vscroll = ttk.Scrollbar(listrow, orient='vertical', command=self.vob_list.yview)
        vscroll.grid(row=0, column=1, sticky='ns')
        self.vob_list.config(yscrollcommand=vscroll.set)
        obtns = ttk.Frame(listrow)
        obtns.grid(row=0, column=2, sticky='ns', padx=6)
        ttk.Button(obtns, text="Up", command=self.move_up).pack(fill='x', pady=2)
        ttk.Button(obtns, text="Down", command=self.move_down).pack(fill='x', pady=2)
        ttk.Button(obtns, text="Remove", command=self.remove_selected).pack(fill='x', pady=2)
        self.vob_paths = []  # full paths matching listbox entries

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, sticky='w', **pad)
        self.start_btn = ttk.Button(btns, text="Start Convert", command=self.start)
        self.start_btn.pack(side='left')
        self.batch_btn = ttk.Button(btns, text="Batch Convert Folders...", command=self.batch_convert)
        self.batch_btn.pack(side='left', padx=6)
        self.stop_btn = ttk.Button(btns, text="Stop", command=self.stop, state='disabled')
        self.stop_btn.pack(side='left', padx=6)

        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(frm, textvariable=self.status_var).grid(row=7, column=0, sticky='w', **pad)

        self.prog = ttk.Progressbar(frm, mode='determinate', maximum=100)
        self.prog.grid(row=8, column=0, sticky='ew', **pad)

        self.detail_var = tk.StringVar(value="")
        ttk.Label(frm, textvariable=self.detail_var).grid(row=9, column=0, sticky='w', **pad)

        ttk.Label(frm, text="Log:").grid(row=10, column=0, sticky='w', **pad)
        self.log = tk.Text(frm, height=12, wrap='none')
        self.log.grid(row=11, column=0, sticky='nsew', **pad)
        frm.rowconfigure(11, weight=1)
        frm.columnconfigure(0, weight=1)

    def append_log(self, text):
        self.log.insert('end', text)
        self.log.see('end')

    def browse_src(self):
        d = filedialog.askdirectory(title="Select source folder (VOB folder or DVD mount)")
        if d:
            self.src_var.set(d)

    def detect_dvd(self):
        mp = detect_dvd()
        if mp:
            self.src_var.set(mp)
            self.status_var.set(f"DVD detected: {mp}")
        else:
            messagebox.showerror(APP_TITLE, "No DVD detected. On Windows pick the DVD drive (e.g. D:\\), on macOS pick the /Volumes disc folder, and on Linux insert/mount the disc.")

    def browse_out(self):
        f = filedialog.asksaveasfilename(title="Save MP4 as", defaultextension='.mp4',
                                         filetypes=[('MP4 video', '*.mp4'), ('All files', '*.*')])
        if f:
            self.out_var.set(f)

    def _on_order_mode(self):
        mode = self.order_mode.get()
        if mode == 'auto' and self.vob_paths:
            self._sort_vob_list()

    def _sort_vob_list(self):
        pairs = list(self.vob_paths)
        pairs.sort(key=lambda p: os.path.basename(p).lower())
        self._set_vob_list(pairs)

    def _set_vob_list(self, paths):
        self.vob_paths = list(paths)
        self.vob_list.delete(0, 'end')
        for p in self.vob_paths:
            sz = get_size(p)
            self.vob_list.insert('end', f"{os.path.basename(p)}  ({sz/1024/1024:.1f} MB)")

    def scan_vobs(self):
        src = self.src_var.get().strip()
        if not src:
            messagebox.showerror(APP_TITLE, "Choose a source folder or detect DVD first.")
            return
        try:
            vobs, vts_dir = find_vobs(src)
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Failed to scan source: {e}")
            return
        if not vobs:
            messagebox.showerror(APP_TITLE, f"No VOB files found in: {src}")
            return
        self._set_vob_list(vobs)
        if self.order_mode.get() == 'auto':
            self._sort_vob_list()
        self.status_var.set(f"Found {len(self.vob_paths)} VOB part(s) in {vts_dir}")
        # auto-fill output name if empty
        if not self.out_var.get().strip():
            base = os.path.basename(os.path.normpath(src))
            if base.upper() == 'VIDEO_TS':
                base = os.path.basename(os.path.dirname(os.path.normpath(src)))
            if base:
                self.out_var.set(os.path.join(src, base + '.mp4'))

    def move_up(self):
        sel = list(self.vob_list.curselection())
        if not sel or sel[0] == 0:
            return
        for i in sel:
            self.vob_paths[i-1], self.vob_paths[i] = self.vob_paths[i], self.vob_paths[i-1]
        self._set_vob_list(self.vob_paths)
        for i in sel:
            self.vob_list.selection_set(i-1)
        self.order_mode.set('manual')

    def move_down(self):
        sel = list(self.vob_list.curselection())
        if not sel or sel[-1] >= len(self.vob_paths) - 1:
            return
        for i in reversed(sel):
            self.vob_paths[i+1], self.vob_paths[i] = self.vob_paths[i], self.vob_paths[i+1]
        self._set_vob_list(self.vob_paths)
        for i in sel:
            self.vob_list.selection_set(i+1)
        self.order_mode.set('manual')

    def remove_selected(self):
        sel = list(self.vob_list.curselection())
        if not sel:
            return
        for i in reversed(sel):
            del self.vob_paths[i]
        self._set_vob_list(self.vob_paths)
        self.order_mode.set('manual')

    def start(self):
        src = self.src_var.get().strip()
        out = self.out_var.get().strip()
        if not src:
            messagebox.showerror(APP_TITLE, "Choose a source folder or detect DVD.")
            return
        if not out:
            messagebox.showerror(APP_TITLE, "Choose an output MP4 file.")
            return
        if not out.lower().endswith('.mp4'):
            out += '.mp4'
            self.out_var.set(out)

        # Use listbox order if scanned; otherwise scan now
        if self.vob_paths:
            vobs = list(self.vob_paths)
            if self.order_mode.get() == 'auto':
                vobs.sort(key=lambda p: os.path.basename(p).lower())
            vts_dir = os.path.dirname(vobs[0]) if vobs else src
        else:
            try:
                vobs, vts_dir = find_vobs(src)
            except Exception as e:
                messagebox.showerror(APP_TITLE, f"Failed to scan source: {e}")
                return
        if not vobs:
            messagebox.showerror(APP_TITLE, f"No VOB files found in: {src}")
            return
        os.makedirs(os.path.dirname(os.path.abspath(out)) or '.', exist_ok=True)

        self.log.delete('1.0', 'end')
        self.append_log(f"Source: {vts_dir}\n")
        self.append_log(f"VOB parts in merge order ({len(vobs)}):\n")
        total_bytes = 0
        for n, v in enumerate(vobs, 1):
            sz = get_size(v)
            total_bytes += sz
            self.append_log(f"  {n}. {os.path.basename(v)} ({sz/1024/1024:.1f} MB)\n")
        self.append_log(f"Total source: {total_bytes/1024/1024/1024:.2f} GB\n")
        self.append_log(f"Output: {out}\n\n")

        self.start_btn.config(state='disabled')
        self.batch_btn.config(state='disabled')
        self.stop_btn.config(state='normal')
        self.prog['value'] = 0
        self.stop_requested = False
        self.status_var.set("Converting...")

        t = threading.Thread(target=self._run_one, args=(vobs, out, total_bytes, True), daemon=True)
        t.start()

    def _ffmpeg_cmd(self, out):
        ff = which_ffmpeg()
        return [ff, '-hide_banner', '-y', '-fflags', '+genpts',
                '-i', 'pipe:0',
                '-map', '0:v:0', '-map', '0:a?',
                '-c:v', 'libx264', '-crf', str(self.crf_var.get().strip() or '20'), '-preset', 'medium',
                '-c:a', 'aac', '-b:a', '192k',
                '-movflags', '+faststart',
                out]

    def _run_one(self, vobs, out, total_bytes, notify_done):
        rc = 1
        try:
            cmd = self._ffmpeg_cmd(out)
            # If files aren't readable on Linux, use sudo cat | ffmpeg
            need_sudo = (not is_windows()) and (not os.access(vobs[0], os.R_OK))
            if need_sudo:
                cat_cmd = ['sudo', '-n', 'cat'] + vobs
                cat = subprocess.Popen(cat_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                ff = subprocess.Popen(cmd, stdin=cat.stdout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, bufsize=1)
                assert cat.stdout is not None
                cat.stdout.close()
                self.proc = ff
                self._read_ffmpeg_output(ff, total_bytes=0, bytes_reader=None)
                ff.wait()
                cat.wait()
                rc = ff.returncode
            else:
                ff = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, bufsize=1)
                self.proc = ff
                reader = threading.Thread(target=self._read_ffmpeg_output, args=(ff,), kwargs={'total_bytes': total_bytes, 'bytes_reader': None}, daemon=True)
                reader.start()
                # feed input and track bytes
                written = 0
                try:
                    assert ff.stdin is not None
                    for vp in vobs:
                        if self.stop_requested:
                            break
                        with open(vp, 'rb') as f:
                            while True:
                                if self.stop_requested:
                                    break
                                chunk = f.read(1024 * 1024)
                                if not chunk:
                                    break
                                ff.stdin.write(chunk)
                                written += len(chunk)
                                pct = (written / total_bytes * 100) if total_bytes else 0
                                self.q.put(('progress', (pct, written, total_bytes)))
                except BrokenPipeError:
                    pass
                except Exception as e:
                    self.q.put(('log', f"\nInput error: {e}\n"))
                finally:
                    try:
                        if ff.stdin:
                            ff.stdin.close()
                    except Exception:
                        pass
                ff.wait()
                reader.join(timeout=2)
                rc = ff.returncode

            if self.stop_requested:
                self.q.put(('error', 'Stopped.'))
            elif rc == 0:
                # fix ownership if root wrote it
                try:
                    if (not is_windows()) and os.path.exists(out) and os.stat(out).st_uid != os.getuid():
                        subprocess.run(['sudo', '-n', 'chown', f'{os.getuid()}:{os.getgid()}', out], check=False)
                except Exception:
                    pass
                size = os.path.getsize(out) if os.path.exists(out) else 0
                msg = f"Done. Output: {out} ({size/1024/1024:.1f} MB)"
                if notify_done:
                    self.q.put(('done', msg))
                else:
                    self.q.put(('log', "\n" + msg + "\n"))
            else:
                self.q.put(('error', f"ffmpeg exited with code {rc}. See log."))
        except FileNotFoundError:
            self.q.put(('error', "ffmpeg not found. Install ffmpeg and make sure it is in PATH."))
        except Exception as e:
            self.q.put(('error', f"Error: {e}"))
        finally:
            self.q.put(('finished', None))
        return rc

    def _read_ffmpeg_output(self, ff, total_bytes=0, bytes_reader=None):
        try:
            for line in ff.stdout:
                for part in re.split(r'[\r\n]+', line):
                    part = part.strip()
                    if part:
                        self.q.put(('log', part))
        except Exception:
            pass

    def stop(self):
        self.stop_requested = True
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        self.status_var.set("Stopping...")

    def batch_convert(self):
        parent = filedialog.askdirectory(title="Select parent folder containing VOB folders (e.g. USB drive)")
        if not parent:
            return
        jobs = []
        try:
            entries = sorted(os.listdir(parent))
        except Exception as e:
            messagebox.showerror(APP_TITLE, f"Cannot read folder: {e}")
            return
        for name in entries:
            p = os.path.join(parent, name)
            if not os.path.isdir(p):
                continue
            try:
                vobs, _ = find_vobs(p)
            except Exception:
                vobs = []
            if vobs:
                out = os.path.join(p, f"{name}.mp4")
                jobs.append((name, p, out, vobs))

        if not jobs:
            messagebox.showinfo(APP_TITLE, "No subfolders with VOB files were found.")
            return

        listing = "\n".join([f"- {name} ({len(vobs)} VOB parts, in order) -> {os.path.basename(out)}" for name, p, out, vobs in jobs])
        if not messagebox.askyesno(APP_TITLE, f"Convert these folders in order?\n\n{listing}\n\nVOB parts inside each folder are merged in filename order."):
            return

        self.log.delete('1.0', 'end')
        self.append_log("Batch jobs:\n" + listing + "\n\n")
        self.start_btn.config(state='disabled')
        self.batch_btn.config(state='disabled')
        self.stop_btn.config(state='normal')
        self.prog['value'] = 0
        self.stop_requested = False
        self.status_var.set("Batch converting...")

        t = threading.Thread(target=self._run_batch, args=(jobs,), daemon=True)
        t.start()

    def _run_batch(self, jobs):
        total_jobs = len(jobs)
        for i, (name, src, out, vobs) in enumerate(jobs, 1):
            if self.stop_requested:
                break
            total_bytes = sum(get_size(v) for v in vobs)
            self.q.put(('log', f"\n=== [{i}/{total_jobs}] {name} ({len(vobs)} VOB parts, in order) ===\n"))
            for v in vobs:
                self.q.put(('log', f"  - {os.path.basename(v)}\n"))
            self.q.put(('status', f"[{i}/{total_jobs}] Converting {name}..."))
            self.q.put(('progress_set', (0, f"[{i}/{total_jobs}] {name}")))
            # run (reuse single logic but inline to avoid notify popup per file)
            rc = self._run_one_batch_item(vobs, out, total_bytes, i, total_jobs, name)
            if rc != 0 and not self.stop_requested:
                self.q.put(('log', f"\nFAILED: {name} (rc={rc})\n"))
        if self.stop_requested:
            self.q.put(('error', "Batch stopped."))
        else:
            self.q.put(('batch_done', f"Batch finished ({total_jobs} folder(s))."))

    def _run_one_batch_item(self, vobs, out, total_bytes, idx, total_jobs, name):
        rc = 1
        try:
            cmd = self._ffmpeg_cmd(out)
            need_sudo = (not is_windows()) and (not os.access(vobs[0], os.R_OK))
            if need_sudo:
                cat = subprocess.Popen(['sudo', '-n', 'cat'] + vobs, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                ff = subprocess.Popen(cmd, stdin=cat.stdout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                assert cat.stdout is not None
                cat.stdout.close()
                self.proc = ff
                self._read_ffmpeg_output(ff, total_bytes=0)
                ff.wait(); cat.wait()
                rc = ff.returncode
            else:
                ff = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                self.proc = ff
                reader = threading.Thread(target=self._read_ffmpeg_output, args=(ff,), kwargs={'total_bytes': total_bytes}, daemon=True)
                reader.start()
                written = 0
                try:
                    assert ff.stdin is not None
                    for vp in vobs:
                        if self.stop_requested:
                            break
                        with open(vp, 'rb') as f:
                            while True:
                                if self.stop_requested:
                                    break
                                chunk = f.read(1024 * 1024)
                                if not chunk:
                                    break
                                ff.stdin.write(chunk)
                                written += len(chunk)
                                pct = (written / total_bytes * 100) if total_bytes else 0
                                self.q.put(('progress', (pct, written, total_bytes)))
                except BrokenPipeError:
                    pass
                except Exception as e:
                    self.q.put(('log', f"\nInput error: {e}\n"))
                finally:
                    try:
                        if ff.stdin: ff.stdin.close()
                    except Exception: pass
                ff.wait(); reader.join(timeout=2)
                rc = ff.returncode
            if rc == 0 and not self.stop_requested:
                try:
                    if (not is_windows()) and os.path.exists(out) and os.stat(out).st_uid != os.getuid():
                        subprocess.run(['sudo', '-n', 'chown', f'{os.getuid()}:{os.getgid()}', out], check=False)
                except Exception:
                    pass
                size = os.path.getsize(out) if os.path.exists(out) else 0
                self.q.put(('log', f"\nDONE: {out} ({size/1024/1024:.1f} MB)\n"))
        except FileNotFoundError:
            self.q.put(('error', "ffmpeg not found. Install ffmpeg and make sure it is in PATH."))
            return 1
        except Exception as e:
            self.q.put(('log', f"\nERROR: {e}\n"))
            return 1
        return rc

    def _poll(self):
        try:
            while True:
                kind, msg = self.q.get_nowait()
                if kind == 'log':
                    m = msg
                    if m.startswith('frame=') or 'error' in m.lower() or m.startswith('Output') or m.startswith('Input') or m.startswith('Stream') or m.startswith('===') or m.startswith('DONE') or m.startswith('FAILED') or m.startswith('ERROR') or m.startswith('  -') or m.startswith('Source:') or m.startswith('VOB') or m.startswith('Total source'):
                        self.append_log(m + '\n')
                    if m.startswith('frame='):
                        # show frame line in status but keep progress bar as byte progress
                        self.detail_var.set(m[:160])
                elif kind == 'progress':
                    pct, written, total = msg
                    self.prog['value'] = max(0, min(100, pct))
                    gb_w = written / 1024/1024/1024
                    gb_t = total / 1024/1024/1024
                    self.status_var.set(f"Converting... {pct:.1f}% ({gb_w:.2f} / {gb_t:.2f} GB read)")
                elif kind == 'status':
                    self.status_var.set(msg)
                elif kind == 'progress_set':
                    val, label = msg
                    self.prog['value'] = val
                elif kind == 'done':
                    self.prog['value'] = 100
                    self.append_log('\n' + msg + '\n')
                    self.status_var.set(msg)
                    self.detail_var.set('')
                    messagebox.showinfo(APP_TITLE, msg)
                elif kind == 'batch_done':
                    self.prog['value'] = 100
                    self.append_log('\n' + msg + '\n')
                    self.status_var.set(msg)
                    self.detail_var.set('')
                    messagebox.showinfo(APP_TITLE, msg)
                elif kind == 'error':
                    self.append_log('\n' + msg + '\n')
                    self.status_var.set(msg)
                    messagebox.showerror(APP_TITLE, msg)
                elif kind == 'finished':
                    self.prog.stop() if str(self.prog['mode']) == 'indeterminate' else None
                    self.start_btn.config(state='normal')
                    self.batch_btn.config(state='normal')
                    self.stop_btn.config(state='disabled')
                    self.proc = None
                    if self.stop_requested:
                        self.detail_var.set('Stopped.')
        except queue.Empty:
            pass
        self.after(100, self._poll)


if __name__ == '__main__':
    app = App()
    app.mainloop()
