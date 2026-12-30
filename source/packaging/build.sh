#!/usr/bin/env bash
# Builds the complete Windows release folder on Linux (or WSL).
#   packaging/build.sh <output folder> <voice models folder> [folder with a Windows Python 3.12]
# Needs: uv, gcc-mingw-w64-x86-64, unzip/tar, curl. Everything is pinned: packages by hash (requirements-voice.lock),
# voice models by packaging/voice-models.sha256, and every packaged file is checked against its publisher's checksum.
set -euo pipefail
src="$(cd "$(dirname "$0")/.." && pwd)"; out="$1"; voice="$2"; py="${3:-}"
[ ! -e "$out" ] || { echo "$out already exists. Choose a new folder."; exit 1; }
work="$(mktemp -d)"
if [ -z "$py" ]; then uv python install --install-dir "$work/py" cpython-3.12-windows-x86_64-none; py="$(ls -d "$work"/py/cpython-3.12*-windows-x86_64-none | head -1)"; fi
if [ ! -d "$voice" ]; then
  mkdir -p "$voice/wake"
  curl -fL https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-whisper-base.en.tar.bz2 | tar xj -C "$voice"
  for f in embedding_model melspectrogram hey_jarvis_v0.1; do curl -fL -o "$voice/wake/$f.onnx" "https://github.com/dscripka/openWakeWord/releases/download/v0.5.1/$f.onnx"; done
fi
(cd "$voice" && sha256sum -c --quiet "$src/packaging/voice-models.sha256")

mkdir -p "$out"/{runtime,voice/wake,voice/sherpa-onnx-whisper-base.en,source,configuration,documentation,specifications,evidence,licences}
echo "1/7 Python"
tar -C "$py" -cf - --exclude=./Lib/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3,pydoc_data,venv,msilib} --exclude=./Lib/turtle.py --exclude=./Lib/site-packages --exclude=./Lib/EXTERNALLY-MANAGED \
  --exclude='__pycache__' --exclude=./{tcl,include,libs,Scripts,BUILD,python} --exclude='./DLLs/_tkinter.pyd' --exclude='./DLLs/tcl*' --exclude='./DLLs/tk*' --exclude='./DLLs/_test*' --exclude='*.pdb' --exclude='*mathshim*' . | tar -C "$out/runtime" -xf -
echo "2/7 packages"
sp="$out/runtime/Lib/site-packages"; mkdir -p "$sp"
pipw() { uv pip install -q --python-platform x86_64-pc-windows-msvc --python-version 3.12 --only-binary :all: --link-mode copy "$@"; }  # proxy-tools (pure Python) has no wheel
pipw --no-binary proxy-tools --require-hashes --target "$sp" -r "$src/requirements-voice.lock"
pipw --target "$work/msvc" "msvc-runtime==14.51.36231"
cp "$work"/msvc/msvcp140{,_1}.dll "$out/runtime/"   # the wake word engine needs them and a new PC may not have them
python3 "$src/packaging/verify_records.py" "$sp"
cp "$sp/onnxruntime/LICENSE" "$work/onnxruntime-LICENSE.txt"; cp "$sp/onnxruntime/ThirdPartyNotices.txt" "$work/onnxruntime-notices.txt"
rm -r "$sp/Scripts" "$sp"/bin 2>/dev/null || true   # command-line helpers and second copies of DLLs, not used by JARVIS
rm -r "$sp"/onnxruntime/{tools,quantization,transformers,datasets} 2>/dev/null || true   # developer tools, with paths too long for some folders
find "$sp" -type d -name tests -not -path '*/numpy/_core/tests' -prune -exec rm -r {} +
echo "3/7 JARVIS"
cp -r "$src/jarvis_app" "$sp/"; find "$sp/jarvis_app" -name __pycache__ -prune -exec rm -r {} +
"${PYTHON:-python3.12}" -m compileall -q --invalidation-mode unchecked-hash -s "$out/runtime/" "$out/runtime/Lib" >/dev/null || true
echo "4/7 voice"
(cd "$voice" && cut -c67- "$src/packaging/voice-models.sha256" | while read -r f; do cp "$f" "$out/voice/$f"; done)
echo "5/7 JARVIS.exe"
cp "$src"/packaging/launcher/* "$src/jarvis_app/ui/jarvis.ico" "$work/"
(cd "$work" && x86_64-w64-mingw32-windres jarvis.rc -O coff -o jarvis.res && x86_64-w64-mingw32-gcc -O2 -Wall -Wno-cast-function-type -municode -mwindows -static -s -Wl,--no-insert-timestamp,--dynamicbase,--nxcompat,--high-entropy-va -o "$out/JARVIS.exe" jarvis.c jarvis.res -lshell32)
echo "6/7 source and documents"
(cd "$src" && git archive HEAD) | tar -C "$out/source" -xf -
pipw --target "$out/source/tests/_tools" "pytest>=8" "pytest-asyncio>=0.24" colorama
find "$out/source/tests/_tools" \( -name bin -o -name Scripts -o -name .lock \) -prune -exec rm -r {} +
cp "$src"/docs/*.md "$out/documentation/"; cp "$src/.env.example" "$out/configuration/"; cp "$src"/packaging/windows/*.bat "$out/"
echo "7/7 licences"
cp "$py/LICENSE.txt" "$out/licences/Python.txt" 2>/dev/null || cp "$out/runtime/LICENSE.txt" "$out/licences/Python.txt"
cp "$work"/msvc/*.dist-info/licenses/LICENSE "$out/licences/Microsoft-Visual-C-runtime.txt"
for d in "$sp"/*.dist-info; do n="$(basename "$d" .dist-info)"; i=0
  find "$d" -type f \( -iname 'licen*' -o -iname 'copying*' -o -iname 'notice*' -o -path '*/licenses/*' -o -path '*/LICENSES/*' \) | while read -r f; do i=$((i+1)); cp "$f" "$out/licences/${n//!/-}-$i.txt"; done; done
cp "$src"/packaging/licences/* "$work"/onnxruntime*.txt "$out/licences/"
python3 "$src/packaging/list_unlicensed.py" "$sp" "$out/licences"
{ echo "JARVIS 2.0.0"; echo "Source commit: $(cd "$src" && git rev-parse HEAD)"; echo "Built: $(date -u +%Y-%m-%dT%H:%MZ)"; echo "Python: $(ls "$py"/../ 2>/dev/null | grep -o 'cpython-3[0-9.]*' | head -1)"; echo "Compiler: $(x86_64-w64-mingw32-gcc --version | head -1)"; echo "Packages: source/requirements-voice.lock"; } > "$out/VERSION.txt"
echo "Built $out"
