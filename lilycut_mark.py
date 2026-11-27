#!/usr/bin/env python3
"""
Lily Cut: invisible watermark (Meta VideoSeal, TorchScript, MIT license) — embed and detect.

Runs with a Python that has torch (e.g. your ComfyUI Python). Needs torch, numpy, ffmpeg/ffprobe.
Model: https://dl.fbaipublicfiles.com/videoseal/y_256b_img.jit  ->  put it into the models folder next to this file.

  python lilycut_mark.py embed  in.mp4 out.mp4 [--crf 14 --preset medium --version 5.0 --verify]
  python lilycut_mark.py detect video.mp4 [--frames 240]

The mark carries no personal data: only the "Lily Cut" signature (240 bits) and the version (16 bits).
"""
import argparse, hashlib, json, math, os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
_LOC = None
def tx(key, *a):
    """Язык сообщений: переменная LILYCUT_LANG (её ставит Lily Cut), переводы в locales/<lang>.json, русский — исходный."""
    global _LOC
    lang = os.environ.get("LILYCUT_LANG") or "en"
    if _LOC is None:
        _LOC = {}
        for l in {lang, "en"} - {"ru"}:
            try: _LOC[l] = json.load(open(os.path.join(HERE, "locales", l + ".json"), encoding="utf-8"))
            except Exception: _LOC[l] = {}
    s = key if lang == "ru" else (_LOC.get(lang, {}).get(key) or _LOC.get("en", {}).get(key) or key)
    try: return s.format(*a) if a else s
    except (IndexError, KeyError, ValueError): return key.format(*a) if a else key
DEFAULT_MODEL = os.path.join(HERE, "models", "y_256b_img.jit")
NBITS, SIGBITS = 256, 240
FOUND_AT = 200          # из 240 бит подписи; у чужого видео в среднем совпадает 120 ± 8, порог 200 — это > 9 сигм


def signature_bits():
    h = hashlib.sha256(b"Lily Cut invisible watermark v1").digest() + hashlib.sha256(b"Lily Cut invisible watermark v1 / 2").digest()
    return [(h[i // 8] >> (7 - i % 8)) & 1 for i in range(SIGBITS)]

def message_bits(version):
    try: maj, mnr = (int(x) for x in (str(version).split(".") + ["0"])[:2])
    except ValueError: maj, mnr = 0, 0
    v = ((maj & 0xFF) << 8) | (mnr & 0xFF)
    return signature_bits() + [(v >> (15 - i)) & 1 for i in range(16)]

def score(bits):
    """bits: 256 значений 0/1 -> совпадения подписи, вероятность случайности, версия."""
    sig = signature_bits(); m = sum(int(a == b) for a, b in zip(bits[:SIGBITS], sig))
    p = sum(math.comb(SIGBITS, k) for k in range(m, SIGBITS + 1)) / 2 ** SIGBITS
    v = 0
    for b in bits[SIGBITS:NBITS]: v = (v << 1) | int(b)
    return {"match": m, "of": SIGBITS, "p_random": p, "found": m >= FOUND_AT, "version": f"{v >> 8}.{v & 0xFF}"}


# ----------------------------------------------------------------------------- видео через ffmpeg (кадры кусками, без загрузки всего ролика в память)
def tool(name, ff_dir=None):
    if ff_dir:
        c = os.path.join(ff_dir, name + (".exe" if os.name == "nt" else ""))
        if os.path.isfile(c): return c
    p = shutil.which(name)
    if not p: raise SystemExit(tx("Не найден {0}: добавьте ffmpeg в PATH или передайте --ffmpeg-dir", name))
    return p

def probe(path, ff_dir=None):
    r = subprocess.run([tool("ffprobe", ff_dir), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate,nb_frames:format=duration",
                        "-of", "json", path], capture_output=True, text=True)
    if r.returncode: raise SystemExit("ffprobe: " + r.stderr[-300:])
    j = json.loads(r.stdout); s = j["streams"][0]; num, den = (int(x) for x in s["r_frame_rate"].split("/"))
    return {"w": int(s["width"]), "h": int(s["height"]), "fps": s["r_frame_rate"], "fpsf": num / max(den, 1),
            "frames": int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else None, "dur": float(j.get("format", {}).get("duration") or 0)}

def read_frames(path, w, h, chunk, ff_dir=None, vf=None):
    """Генератор numpy-массивов [T,H,W,3] uint8."""
    import numpy as np
    cmd = [tool("ffmpeg", ff_dir), "-v", "error", "-i", path] + (["-vf", vf, "-fps_mode", "passthrough"] if vf else []) + ["-an", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE); fsz = w * h * 3
    try:
        while True:
            buf = p.stdout.read(fsz * chunk)
            if not buf: break
            n = len(buf) // fsz
            if n == 0: break
            yield np.frombuffer(buf[:n * fsz], dtype=np.uint8).reshape(n, h, w, 3)
    finally:
        p.stdout.close(); p.wait()

def open_writer(src, out, info, crf, preset, ff_dir=None):
    """ffmpeg-кодировщик: видео из stdin, звук и метаданные из исходника (без перекодирования звука)."""
    cmd = [tool("ffmpeg", ff_dir), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{info['w']}x{info['h']}", "-r", info["fps"], "-i", "-",
           "-i", src, "-map", "0:v:0", "-map", "1:a?", "-map_metadata", "1", "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
           "-c:a", "copy", "-movflags", "+faststart", out]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


# ----------------------------------------------------------------------------- модель
def load_model(path):
    import torch
    if not os.path.exists(path): raise SystemExit(tx("Нет модели: {0}\nСкачайте https://dl.fbaipublicfiles.com/videoseal/y_256b_img.jit в папку models рядом с lilycut_mark.py", path))
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    m = torch.jit.load(path, map_location=dev); m.to(dev); m.eval()
    return m, dev

def to_tensor(frames, dev):
    import torch
    return torch.from_numpy(frames.copy()).to(dev).permute(0, 3, 1, 2).float().div_(255.0)

def embed(args):
    import torch
    info = probe(args.input, args.ffmpeg_dir); model, dev = load_model(args.model)
    msg = torch.tensor([message_bits(args.version)], dtype=torch.float32, device=dev)
    tmp = args.output + ".part.mp4"; wr = open_writer(args.input, tmp, info, args.crf, args.preset, args.ffmpeg_dir)
    done, t0 = 0, time.time()
    try:
        with torch.no_grad():
            for fr in read_frames(args.input, info["w"], info["h"], args.chunk, args.ffmpeg_dir):
                x = to_tensor(fr, dev)
                y = model.embed(x, msg, is_video=True)
                wr.stdin.write(y.clamp_(0, 1).mul_(255).round_().to(torch.uint8).permute(0, 2, 3, 1).contiguous().cpu().numpy().tobytes())
                done += len(fr)
                if info["frames"]: print(f"PROGRESS {done}/{info['frames']}", flush=True)
    finally:
        wr.stdin.close(); rc = wr.wait()
    if rc: raise SystemExit(tx("ffmpeg не смог записать видео с меткой"))
    os.replace(tmp, args.output)
    res = {"ok": True, "frames": done, "seconds": round(time.time() - t0, 1), "device": str(dev)}
    if args.verify: res["verify"] = detect_core(args.output, model, dev, args.frames, args.ffmpeg_dir)
    print("RESULT " + json.dumps(res, ensure_ascii=False), flush=True)

def detect_core(path, model, dev, max_frames, ff_dir=None):
    import torch
    info = probe(path, ff_dir); total = info["frames"] or int(info["dur"] * info["fpsf"]) or max_frames
    step = max(1, total // max_frames)
    vf = f"select='not(mod(n\\,{step}))'" if step > 1 else None
    acc, n = None, 0
    with torch.no_grad():
        for fr in read_frames(path, info["w"], info["h"], 16, ff_dir, vf=vf):
            p = model.detect(to_tensor(fr, dev), is_video=True)
            if p.dim() == 4: p = p.mean(dim=(2, 3))
            s = p[:, 1:1 + NBITS].sum(0)
            acc = s if acc is None else acc + s; n += len(fr)
            if n >= max_frames: break
    if acc is None: raise SystemExit(tx("Не удалось прочитать кадры"))
    bits = [int(v > 0) for v in acc.tolist()]
    r = score(bits); r["frames_checked"] = n
    return r

def detect(args):
    model, dev = load_model(args.model)
    r = detect_core(args.input, model, dev, args.frames, args.ffmpeg_dir)
    print("RESULT " + json.dumps(r, ensure_ascii=False), flush=True)
    print((tx("✓ Метка Lily Cut найдена") if r["found"] else tx("✗ Метки Lily Cut нет (или она разрушена)")) +
          tx(": совпало {0} из {1} бит подписи, вероятность случайного совпадения {2}", r['match'], r['of'], f"{r['p_random']:.1e}") + (tx(", версия {0}", r['version']) if r["found"] else ""))

def main():
    ap = argparse.ArgumentParser(description=tx("Lily Cut: невидимый водяной знак (VideoSeal)"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("embed"); e.add_argument("input"); e.add_argument("output"); e.add_argument("--crf", type=int, default=14); e.add_argument("--preset", default="medium")
    e.add_argument("--version", default="5.0"); e.add_argument("--chunk", type=int, default=32); e.add_argument("--verify", action="store_true"); e.add_argument("--frames", type=int, default=240)
    d = sub.add_parser("detect"); d.add_argument("input"); d.add_argument("--frames", type=int, default=240)
    for x in (e, d): x.add_argument("--model", default=DEFAULT_MODEL); x.add_argument("--ffmpeg-dir", default=None)
    a = ap.parse_args()
    (embed if a.cmd == "embed" else detect)(a)

if __name__ == "__main__":
    main()
