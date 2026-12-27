import json, os, string, sys, sysconfig, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parent
PORT = 8765
os.environ.setdefault("HF_HOME", str(ROOT / "models" / "hf"))
# Windows: make the pip-installed CUDA DLLs visible before loading Whisper
for lib in ("cublas", "cudnn"):
    d = Path(sysconfig.get_paths()["purelib"]) / "nvidia" / lib / "bin"
    if d.is_dir():
        os.add_dll_directory(str(d))
        os.environ["PATH"] = f"{d}{os.pathsep}{os.environ['PATH']}"

os.environ["HF_HUB_DISABLE_XET"] = "1"   # plain download: resumable, progress visible

import av, ctranslate2, numpy as np
from faster_whisper import WhisperModel
from faster_whisper.utils import _MODELS, download_model
from huggingface_hub import HfApi

SR, CHUNK = 16000, 600          # 10 minute pieces keep RAM flat for any file size
job = {"state": "idle", "percent": 0, "message": "", "files": [], "preview": ""}
cancel = threading.Event()
lock = threading.Lock()
loaded = [None, None]

def listing(path):
    if not path:
        if os.name == "nt":
            roots = [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]
        else:
            roots = ["/"]
        roots.append(str(Path.home()))
        return {"path": "", "parent": "", "items": [{"name": r, "path": r, "dir": True} for r in roots]}
    p = Path(path).resolve()
    items = []
    for e in os.scandir(p):
        try:
            d = e.is_dir()
            items.append({"name": e.name, "path": e.path, "dir": d, "size": None if d else e.stat().st_size})
        except OSError:
            pass
    items.sort(key=lambda i: (not i["dir"], i["name"].lower()))
    return {"path": str(p), "parent": "" if p.parent == p else str(p.parent), "items": items}

def find_file(name, size, mtime, current):
    """Browsers hide a dropped file's path, so look it up on disk by name, size and date."""
    if Path(name).name != name:
        return ""
    home = Path.home()
    drives = [i["path"] for i in listing("")["items"] if i["path"] != str(home)]
    drives.sort(key=lambda d: d.upper().startswith("C:"))
    roots = [current] + [str(home / d) for d in ("Desktop", "Downloads", "Videos")] + [str(home)] + drives
    skip = {"windows", "$recycle.bin", "system volume information", "appdata", "node_modules"}
    seen, end = set(), time.time() + 180
    for root in filter(None, roots):
        for folder, dirs, _ in os.walk(root):
            if time.time() > end:
                return ""
            key = os.path.normcase(folder)
            if key in seen:
                dirs.clear()
                continue
            seen.add(key)
            dirs[:] = [d for d in dirs if d.lower() not in skip]
            path = os.path.join(folder, name)
            try:
                st = os.stat(path)
                if st.st_size == size and abs(st.st_mtime * 1000 - mtime) < 2000:
                    return path
            except OSError:
                pass
    return ""

def probe(path):
    with av.open(path) as c:
        tracks = []
        for i, s in enumerate(c.streams.audio):
            tracks.append({"index": i, "lang": s.metadata.get("language", "unknown"),
                           "title": s.metadata.get("title", ""), "codec": s.codec_context.name,
                           "channels": s.codec_context.channels})
        return {"tracks": tracks, "duration": (c.duration or 0) / 1e6, "size": os.path.getsize(path)}

def audio_chunks(path, track):
    """Stream one audio track from disk, yielding (start_seconds, samples)."""
    with av.open(path) as c:
        stream = c.streams.audio[track]
        base = (c.start_time or 0) / 1e6
        rs = av.AudioResampler(format="s16", layout="mono", rate=SR)
        buf, n, start, pos = [], 0, 0, 0

        def drain():
            nonlocal buf, n, start
            while n >= CHUNK * SR:
                a = np.concatenate(buf)
                lo, step = (CHUNK - 30) * SR, SR // 2
                # cut at the quietest half second so words are not split
                cut = min(range(lo, CHUNK * SR - step, step), key=lambda i: np.abs(a[i:i + step]).mean())
                yield start / SR, a[:cut]
                buf, start = [a[cut:]], start + cut
                n = len(buf[0])

        def add(a):
            nonlocal n, pos
            buf.append(a); n += len(a); pos += len(a)

        def convert(frame):
            for f in rs.resample(frame):
                add(f.to_ndarray().reshape(-1).astype(np.float32) / 32768)

        for packet in c.demux(stream):
            if cancel.is_set():
                return
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                continue        # skip damaged packets
            for frame in frames:
                if frame.time is not None:      # keep sync across delays and gaps
                    gap = int((frame.time - base) * SR) - pos
                    while gap > SR // 2:
                        z = min(gap, CHUNK * SR)
                        add(np.zeros(z, np.float32)); gap -= z
                        yield from drain()
                convert(frame)
                yield from drain()
        convert(None)
        if n:
            yield start / SR, np.concatenate(buf)

def cues(segment):
    """Split a Whisper segment into readable subtitle lines."""
    if not segment.words:
        yield segment.start, segment.end, segment.text.strip()
        return
    group = []
    for w in segment.words:
        if group and (len("".join(x.word for x in group) + w.word) > 84 or w.end - group[0].start > 6):
            yield group[0].start, group[-1].end, "".join(x.word for x in group).strip()
            group = []
        group.append(w)
        if w.word.strip().endswith((".", "?", "!", "।")) and w.end - group[0].start > 1.5:
            yield group[0].start, group[-1].end, "".join(x.word for x in group).strip()
            group = []
    if group:
        yield group[0].start, group[-1].end, "".join(x.word for x in group).strip()

def stamp(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"

def free_path(folder, stem, lang, suffix=".srt"):
    p, i = folder / f"{stem}.{lang}{suffix}", 2
    while p.exists() or Path(str(p) + ".part").exists():
        p, i = folder / f"{stem}.{lang}.{i}{suffix}", i + 1
    return p

def open_output(video, lang):
    for folder in (video.parent, ROOT / "output"):
        try:
            folder.mkdir(exist_ok=True)
            p = free_path(folder, video.stem, lang)
            return p, open(str(p) + ".part", "w", encoding="utf-8-sig")
        except OSError:
            if folder == ROOT / "output":
                raise

def clock(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}"

def fetch_model(name):
    """Download the model if needed, reporting percent, speed and time left."""
    root = ROOT / "models"
    try:
        path = download_model(name, cache_dir=str(root), local_files_only=True)
        if all(os.path.exists(os.path.join(path, f)) for f in ("model.bin", "config.json", "tokenizer.json")):
            return path
    except Exception:
        pass
    repo, total = _MODELS[name], 0
    try:
        total = sum(s.size or 0 for s in HfApi().model_info(repo, files_metadata=True).siblings
                    if s.rfilename.startswith(("model.bin", "config.json", "preprocessor", "tokenizer", "vocabulary")))
    except Exception:
        pass
    blobs = root / ("models--" + repo.replace("/", "--")) / "blobs"
    finished = threading.Event()

    def size():
        try:
            return sum(f.stat().st_size for f in blobs.iterdir())
        except OSError:
            return 0

    def watch():
        first, began = size(), time.time()
        while not finished.wait(1):
            done = size()
            speed = (done - first) / (time.time() - began)
            text = f"{done / 1e9:.2f} GB nemeche"
            if total:
                job["percent"] = min(99, round(done / total * 100, 1))
                text = f"{done / 1e9:.2f} / {total / 1e9:.2f} GB, baki {max(total - done, 0) / 1e9:.2f} GB"
            if speed > 0:
                text += f"\n{speed / 1e6:.1f} MB/s"
                if total:
                    text += f", ar {clock(max(total - done, 0) / speed)} lagbe"
            job["detail"] = text

    job["message"] = f"Step 1/2: {name} model download"
    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        return download_model(name, cache_dir=str(root))
    finally:
        finished.set()
        watcher.join()
        job.update(percent=0, detail="")

def get_model(name, device):
    if loaded[0] != (name, device):
        loaded[0], loaded[1] = None, None
        compute = "int8_float16" if device == "cuda" else "int8"
        path = fetch_model(name)
        job["message"] = "Model memory te load hocche"
        loaded[1] = WhisperModel(path, device=device, compute_type=compute)
        loaded[0] = (name, device)
    return loaded[1]

def run(o):
    outputs = {}        # task -> [final path, file, cue count]
    ok = False
    try:
        video = Path(o["path"])
        duration = probe(str(video))["duration"]
        mode, name = o["mode"], o["model"]
        if mode != "original" and name == "large-v3-turbo":
            name = "large-v3"       # turbo is weak at translation
        model = get_model(name, o["device"])
        language = o["language"] or None
        if cancel.is_set():
            return
        began = time.time()
        job["message"] = "Audio porchi"
        for offset, audio in audio_chunks(str(video), int(o["track"])):
            tasks = {"original": ["transcribe"], "english": ["translate"], "both": ["transcribe", "translate"]}[mode]
            for k, task in enumerate(tasks):
                if task == "translate" and mode == "both" and language == "en":
                    continue
                job["message"] = "Translating to English" if task == "translate" else "Transcribing"
                segments, info = model.transcribe(audio, language=language, task=task, beam_size=5,
                    vad_filter=True, word_timestamps=True, condition_on_previous_text=False)
                for seg in segments:
                    if cancel.is_set():
                        return
                    language = language or info.language
                    for a, b, text in cues(seg):
                        if not text:
                            continue
                        if task not in outputs:
                            lang = "en" if task == "translate" else language
                            outputs[task] = [*open_output(video, lang), 0]
                        out = outputs[task]
                        out[2] += 1
                        out[1].write(f"{out[2]}\n{stamp(offset + a)} --> {stamp(offset + b)}\n{text}\n\n")
                        out[1].flush()
                        job["preview"] = text
                    if duration:
                        done = offset + (k + seg.end / (len(audio) / SR)) / len(tasks) * len(audio) / SR
                        job["percent"] = min(99, round(done / duration * 100, 1))
                        spent = time.time() - began
                        if done > 0 and spent > 0:
                            job["detail"] = (f"Video {clock(done)} / {clock(duration)} sesh\n"
                                f"Speed {done / spent:.1f}x, somoy geche {clock(spent)}, "
                                f"baki praye {clock(max(duration - done, 0) * spent / done)}")
        ok = not cancel.is_set()
    except Exception as e:
        job.update(state="error", message=f"{type(e).__name__}: {e}")
    finally:
        for path, f, _ in outputs.values():
            f.close()
            final = path if ok else free_path(path.parent, path.stem, "partial")
            os.replace(str(path) + ".part", final)
            job["files"].append(str(final))
        if job["state"] != "error":
            if not ok:
                job.update(state="stopped", message="Stopped. Partial file rakha ache.")
            elif outputs:
                job.update(state="done", percent=100, message="Subtitle ready")
            else:
                job.update(state="error", message="Ei track e kono kotha pawa jayni.")

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, data, code=200, kind="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local(self):    # only this computer's own page may use the API
        return self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}")

    def do_GET(self):
        if not self.local():
            return self.send({}, 403)
        u = urlparse(self.path)
        q = parse_qs(u.query).get("path", [""])[0]
        try:
            if u.path == "/":
                return self.send((ROOT / "index.html").read_bytes(), kind="text/html; charset=utf-8")
            if u.path == "/api/list":
                return self.send(listing(q))
            if u.path == "/api/find":
                a = {k: v[0] for k, v in parse_qs(u.query).items()}
                return self.send({"path": find_file(a["name"], int(a["size"]), int(a["mtime"]), a.get("dir", ""))})
            if u.path == "/api/probe":
                return self.send(probe(q))
            if u.path == "/api/status":
                return self.send({**job, "gpu": ctranslate2.get_cuda_device_count() > 0})
            self.send({}, 404)
        except Exception as e:
            self.send({"error": str(e)}, 400)

    def do_POST(self):
        if not self.local() or self.headers.get("X-App") != "1":
            return self.send({}, 403)
        data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/api/cancel":
            cancel.set()
        elif self.path == "/api/start":
            with lock:
                if job["state"] == "running":
                    return self.send({"error": "Arekta kaj cholche"}, 409)
                cancel.clear()
                job.update(state="running", percent=0, message="Starting", files=[], preview="", detail="")
                threading.Thread(target=run, args=(data,), daemon=True).start()
        self.send({})

if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}"
    if os.name == "nt":
        ThreadingHTTPServer.allow_reuse_address = False
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        webbrowser.open(url); sys.exit("Tool already cholche.")
    print("Open:", url, "\nBondho korte ei window close korun.")
    threading.Timer(1, webbrowser.open, [url]).start()
    server.serve_forever()
