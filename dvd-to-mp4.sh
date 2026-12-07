#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  dvd-to-mp4.sh <output.mp4> [source]

Converts DVD/VOB video to a single MP4 (H.264 + AAC).

Source can be:
  - a folder containing VOB files (e.g. /run/media/deck/KINGSTON/Dugun 2)
  - a DVD mount/VIDEO_TS folder
  - a device like /dev/sr0
  - omitted: auto-detects /dev/sr0 and mounts it if needed

Examples:
  dvd-to-mp4.sh "/run/media/deck/KINGSTON/Dugun 2/Dugun 2.mp4" "/run/media/deck/KINGSTON/Dugun 2"
  dvd-to-mp4.sh "/run/media/deck/KINGSTON/dugun 1 mp4/Dugun 1.mp4"   # from DVD drive
  dvd-to-mp4.sh out.mp4 /dev/sr0
EOF
  exit 1
}

if [[ ${1:-} == "-h" || ${1:-} == "--help" || $# -lt 1 ]]; then
  usage
fi

OUT="$1"
SRC="${2:-}"

[[ "$OUT" != *.mp4 ]] && OUT="$OUT.mp4"
mkdir -p "$(dirname "$OUT")"

need_sudo() {
  sudo -n true 2>/dev/null
}

# Resolve source
if [[ -z "$SRC" ]]; then
  SRC=$(lsblk -ndo MOUNTPOINT /dev/sr0 2>/dev/null | head -n1 || true)
  if [[ -z "$SRC" ]]; then
    echo "Mounting /dev/sr0..."
    mount_out=$(udisksctl mount -b /dev/sr0 2>&1 || true)
    echo "$mount_out"
    SRC=$(echo "$mount_out" | sed -n 's/.* at \(.*\)\.$/\1/p')
    if [[ -z "$SRC" ]]; then
      SRC=$(lsblk -ndo MOUNTPOINT /dev/sr0 2>/dev/null | head -n1 || true)
    fi
  fi
fi

if [[ -z "$SRC" ]]; then
  echo "No source found. Provide a VOB folder or insert a DVD." >&2
  exit 1
fi

# If source is a block device, mount it
if [[ -b "$SRC" ]]; then
  mp=$(lsblk -ndo MOUNTPOINT "$SRC" 2>/dev/null | head -n1 || true)
  if [[ -z "$mp" ]]; then
    echo "Mounting $SRC..."
    mount_out=$(udisksctl mount -b "$SRC" 2>&1 || true)
    echo "$mount_out"
    mp=$(echo "$mount_out" | sed -n 's/.* at \(.*\)\.$/\1/p')
  fi
  SRC="$mp"
fi

if [[ ! -e "$SRC" ]]; then
  echo "Source not found: $SRC" >&2
  exit 1
fi

# Find VOB directory
VTS_DIR="$SRC"
if [[ -d "$SRC/VIDEO_TS" ]]; then
  VTS_DIR="$SRC/VIDEO_TS"
elif [[ -d "$SRC/video_ts" ]]; then
  VTS_DIR="$SRC/video_ts"
fi

# Collect VOB files. Prefer main title (largest VTS_XX_* set), excluding menus (VTS_xx_0.VOB).
# If no VTS-pattern VOBs found, fall back to any *.VOB in the folder.
shopt -s nullglob nocaseglob
all_vobs=("$VTS_DIR"/VTS_*.VOB "$VTS_DIR"/*.VOB)
# de-dupe
declare -A seen=()
vobs=()
for f in "${all_vobs[@]}"; do
  [[ -f "$f" ]] || continue
  if [[ -z "${seen[$f]:-}" ]]; then vobs+=("$f"); seen[$f]=1; fi
done

if [[ ${#vobs[@]} -eq 0 ]]; then
  # maybe need sudo to see them
  if need_sudo; then
    mapfile -t vobs < <(sudo -n find "$VTS_DIR" -maxdepth 1 -type f -iname '*.vob' | sort)
  fi
fi

if [[ ${#vobs[@]} -eq 0 ]]; then
  echo "No VOB files found in: $VTS_DIR" >&2
  exit 1
fi

# Pick main title set when VTS naming is present
main_title=$(printf '%s\n' "${vobs[@]}" | sed -n 's#.*/[Vv][Tt][Ss]_\([0-9][0-9]\)_[0-9][0-9]*\.[Vv][Oo][Bb]$#\1#p' \
  | grep -v '^00$' | sort -u | while read -r t; do
      size=$(printf '%s\n' "${vobs[@]}" | grep -i "/VTS_${t}_" | while read -r vf; do stat -c%s "$vf" 2>/dev/null || sudo -n stat -c%s "$vf" 2>/dev/null || echo 0; done | awk '{s+=$1} END{print s+0}')
      echo "$size $t"
    done | sort -nr | awk 'NR==1{print $2}')

selected=()
if [[ -n "$main_title" ]]; then
  while IFS= read -r f; do selected+=("$f"); done < <(printf '%s\n' "${vobs[@]}" | grep -i "/VTS_${main_title}_[0-9][1-9]*\.VOB$" | sort)
  # include _0? no, _0 is menu; but some discs use _0 for content. Only include if it's the only one.
  if [[ ${#selected[@]} -eq 0 ]]; then
    while IFS= read -r f; do selected+=("$f"); done < <(printf '%s\n' "${vobs[@]}" | grep -i "/VTS_${main_title}_" | sort)
  fi
fi

if [[ ${#selected[@]} -eq 0 ]]; then
  # fallback: use all vobs sorted
  mapfile -t selected < <(printf '%s\n' "${vobs[@]}" | sort)
fi

echo "Source: $VTS_DIR"
echo "Main title: ${main_title:-all}"
echo "Parts (${#selected[@]}):"
for v in "${selected[@]}"; do echo "  - $(basename "$v")"; done
echo "Output: $OUT"
echo

# Decide whether we need sudo to read
USE_SUDO=""
if [[ ! -r "${selected[0]}" ]]; then
  if need_sudo; then
    USE_SUDO="sudo -n"
    echo "Note: using sudo to read DVD files (permission-restricted mount)."
  else
    echo "Cannot read source files (permission denied). Try running with sudo." >&2
    exit 1
  fi
fi

TMPLOG=$(mktemp /tmp/dvd-encode.XXXXXX.log)
echo "Log: $TMPLOG"
echo "Converting... (Ctrl+C to stop)"
echo

# Pipe VOBs in order (reliable for DVDs with broken timestamps)
# shellcheck disable=SC2086
$USE_SUDO cat "${selected[@]}" | ffmpeg -hide_banner -y -fflags +genpts \
  -i pipe:0 \
  -map 0:v:0 -map 0:a? \
  -c:v libx264 -crf 20 -preset medium \
  -c:a aac -b:a 192k \
  -movflags +faststart \
  "$OUT" 2>&1 | tee "$TMPLOG" | tr '\r' '\n' | grep --line-buffered -E "frame=|speed=|time=|error|Error|Output #0|Stream #"

# Fix ownership if created as root
if [[ -e "$OUT" && ! -O "$OUT" ]]; then
  sudo -n chown "$USER:$USER" "$OUT" 2>/dev/null || true
fi

echo
echo "Done: $OUT"
ls -lh "$OUT"
