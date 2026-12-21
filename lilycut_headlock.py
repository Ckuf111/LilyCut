#!/usr/bin/env python3
"""
Lily Cut: «камера на голове» (head-lock). Стабилизирует клип по лицу: голова стоит на месте в кадре, мир вокруг качается.
Запускается из Lily Cut Python-ом, где есть OpenCV (обычно Python ComfyUI). Нужны только cv2 и numpy.

  python lilycut_headlock.py IN.mp4 OUT.mp4 --ffmpeg ffmpeg [--yunet face_detection_yunet_2023mar.onnx] [--rot 0.8] [--zmax 1.5] [--crf 12]

Как работает:
  1) находит лицо (YuNet, если есть модель; иначе каскады Хаара из OpenCV; иначе центр кадра);
  2) следит за точками на лице оптическим потоком (Lucas-Kanade, проверка вперёд-назад) и считает движение лица:
     сдвиг, поворот и масштаб от кадра к кадру; раз в несколько кадров детектор лица поправляет накопленный дрейф;
  3) каждый кадр поворачивается и сдвигается обратно так, чтобы лицо стояло в средней точке своей траектории,
     и чуть увеличивается (zoom), чтобы не было видно краёв. Поворот гасится не полностью (--rot), иначе выглядит «пластиково».
Последняя строка вывода — JSON с итогом. Ошибки — в stderr, код возврата не 0.
"""
import argparse, json, math, os, subprocess, sys, time

import cv2
import numpy as np


def log(msg):
    print(msg, flush=True)


# ----------------------------------------------------------------------------- детектор лица
class FaceDet:
    def __init__(self, yunet_path, size):
        self.kind = "center"; self.yn = None; self.haar = []
        if yunet_path and os.path.isfile(yunet_path) and hasattr(cv2, "FaceDetectorYN"):
            try:
                self.yn = cv2.FaceDetectorYN.create(yunet_path, "", size, 0.6, 0.3, 50); self.kind = "yunet"
            except Exception as e:
                log(f"YuNet не загрузился ({e}), беру каскады Хаара")
        if self.yn is None:
            base = getattr(getattr(cv2, "data", None), "haarcascades", "") or ""
            for f in ("haarcascade_frontalface_default.xml", "haarcascade_profileface.xml"):
                fp = os.path.join(base, f) if base else ""
                c = cv2.CascadeClassifier(fp) if fp and os.path.isfile(fp) else None
                if c is not None and not c.empty(): self.haar.append(c)
            if self.haar: self.kind = "haar"

    def detect(self, bgr, gray):
        """-> (x, y, w, h) самого крупного лица или None."""
        if self.yn is not None:
            h, w = bgr.shape[:2]; self.yn.setInputSize((w, h))
            _, faces = self.yn.detect(bgr)
            if faces is None or len(faces) == 0: return None
            f = max(faces, key=lambda r: r[2] * r[3]); return tuple(float(v) for v in f[:4])
        best = None
        for c in self.haar:
            for img, flip in ((gray, False), (cv2.flip(gray, 1), True)) if c is self.haar[-1] and len(self.haar) > 1 else ((gray, False),):
                rs = c.detectMultiScale(img, scaleFactor=1.1, minNeighbors=5, minSize=(max(24, gray.shape[1] // 12),) * 2)
                for (x, y, w, h) in rs:
                    if flip: x = gray.shape[1] - x - w
                    if best is None or w * h > best[2] * best[3]: best = (float(x), float(y), float(w), float(h))
        return best


def iou(a, b):
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw = max(0.0, min(ax2, bx2) - max(a[0], b[0])); ih = max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih; u = a[2] * a[3] + b[2] * b[3] - inter
    return inter / u if u > 0 else 0.0


def H3(M):
    return np.vstack([M, [0.0, 0.0, 1.0]])


def smooth(x, r):
    if r <= 0 or len(x) < 3: return np.asarray(x, float)
    x = np.asarray(x, float); k = np.ones(2 * r + 1) / (2 * r + 1)
    p = np.pad(x, (r, r), mode="edge"); return np.convolve(p, k, mode="valid")


# ----------------------------------------------------------------------------- проход 1: траектория лица
def track(path, det_path, work_w=480):
    cap = cv2.VideoCapture(path)
    if not cap.isOpened(): raise RuntimeError("не открылся файл: " + path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    ok, fr = cap.read()
    if not ok: raise RuntimeError("в файле нет кадров")
    H0, W0 = fr.shape[:2]; s = work_w / float(max(W0, H0)); sw, sh = int(round(W0 * s)), int(round(H0 * s))
    small = lambda f: cv2.resize(f, (sw, sh), interpolation=cv2.INTER_AREA)
    det = FaceDet(det_path, (sw, sh))
    sm = small(fr); g0 = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY)
    face = det.detect(sm, g0); found = face is not None
    if face is None: face = (sw * 0.3, sh * 0.22, sw * 0.4, sh * 0.56); src = "center"
    else:
        x, y, w, h = face; face = (x - 0.08 * w, y - 0.1 * h, w * 1.16, h * 1.2); src = det.kind
    roi = np.array([[face[0], face[1]], [face[0] + face[2], face[1]], [face[0] + face[2], face[1] + face[3]], [face[0], face[1] + face[3]]], np.float32)
    C = np.eye(3); poses = [C.copy()]; tracked = 0; corrected = 0; n = 1; prev = g0

    def feats(g, quad):
        m = np.zeros_like(g); cv2.fillConvexPoly(m, quad.astype(np.int32), 255)
        return cv2.goodFeaturesToTrack(g, maxCorners=160, qualityLevel=0.01, minDistance=4, blockSize=5, mask=m)
    pts = feats(prev, roi)
    while True:
        ok, fr = cap.read()
        if not ok: break
        sm = small(fr); g = cv2.cvtColor(sm, cv2.COLOR_BGR2GRAY); M = None
        if pts is not None and len(pts) >= 8:
            p1, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, pts, None, winSize=(21, 21), maxLevel=3)
            p0r, st2, _ = cv2.calcOpticalFlowPyrLK(g, prev, p1, None, winSize=(21, 21), maxLevel=3)
            fb = np.linalg.norm((pts - p0r).reshape(-1, 2), axis=1)
            good = (st.reshape(-1) == 1) & (st2.reshape(-1) == 1) & (fb < 1.0)
            a, b = pts.reshape(-1, 2)[good], p1.reshape(-1, 2)[good]
            if len(a) >= 8:
                M, inl = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=2.0, maxIters=500)
                if M is not None and inl is not None and inl.sum() >= 6:
                    tracked += 1; pts = b[inl.reshape(-1) == 1].reshape(-1, 1, 2)
                else: M = None
        if M is None: M = np.array([[1.0, 0, 0], [0, 1.0, 0]])
        C = H3(M) @ C; roi = cv2.transform(roi.reshape(-1, 1, 2), M).reshape(-1, 2)
        if n % 6 == 0:                                            # поправка дрейфа детектором лица
            f2 = det.detect(sm, g) if det.kind != "center" else None
            if f2 is not None:
                x, y, w, h = f2; bx = (x - 0.08 * w, y - 0.1 * h, w * 1.16, h * 1.2)
                rx, ry = roi[:, 0].min(), roi[:, 1].min(); rb = (rx, ry, roi[:, 0].max() - rx, roi[:, 1].max() - ry)
                if iou(bx, rb) > 0.2:
                    d = np.array([bx[0] + bx[2] / 2 - (rb[0] + rb[2] / 2), bx[1] + bx[3] / 2 - (rb[1] + rb[3] / 2)]) * 0.35
                    C = H3(np.array([[1.0, 0, d[0]], [0, 1.0, d[1]]])) @ C; roi = roi + d; corrected += 1
        if pts is None or len(pts) < 40 or n % 10 == 0:
            nf = feats(g, roi); pts = nf if nf is not None and len(nf) >= 8 else pts
        poses.append(C.copy()); prev = g; n += 1
    cap.release()
    c0 = np.array([face[0] + face[2] / 2, face[1] + face[3] / 2, 1.0])
    return {"poses": poses, "c0": c0, "s": s, "W": W0, "H": H0, "fps": fps, "src": src, "found": found,
            "tracked": tracked / max(n - 1, 1), "corrected": corrected, "n": n}


# ----------------------------------------------------------------------------- стабилизирующие преобразования
def lock_transforms(t, rot=0.8, zmax=1.5, sm_r=2):
    P = t["poses"]; c0 = t["c0"]; s = t["s"]; W, H = t["W"], t["H"]
    cx = np.array([(C @ c0)[0] for C in P]) / s; cy = np.array([(C @ c0)[1] for C in P]) / s      # центр лица, полное разрешение
    ang = np.unwrap(np.array([math.atan2(C[1, 0], C[0, 0]) for C in P]))
    sc = np.array([math.hypot(C[0, 0], C[1, 0]) for C in P])
    cx, cy, ang, sc = smooth(cx, sm_r), smooth(cy, sm_r), smooth(ang, sm_r), smooth(sc, sm_r)
    tx, ty, ts = float(np.median(cx)), float(np.median(cy)), float(np.median(sc))        # куда ставим лицо: средняя точка траектории
    Ws = []
    for k in range(len(P)):
        a = -rot * float(np.clip(ang[k] - np.median(ang), -0.45, 0.45)); z = float(np.clip(ts / sc[k], 0.7, 1.4))   # без безумных поворотов/масштабов при сбое слежения
        R = np.array([[z * math.cos(a), -z * math.sin(a)], [z * math.sin(a), z * math.cos(a)]])
        T = np.array([tx, ty]) - R @ np.array([cx[k], cy[k]])
        Ws.append(np.hstack([R, T.reshape(2, 1)]))
    # зум, чтобы края кадра не показывались (с запасом; что останется — зеркалится)
    need = 1.0
    for M in Ws:
        inv = cv2.invertAffineTransform(M)
        for (x, y) in ((0, 0), (W, 0), (W, H), (0, H)):
            px, py = inv @ np.array([x, y, 1.0])
            need = max(need, 1 + 2 * max(-px, px - W, 0) / W, 1 + 2 * max(-py, py - H, 0) / H)
    z = min(max(need, 1.0), zmax)
    Z = np.array([[z, 0, (1 - z) * W / 2], [0, z, (1 - z) * H / 2], [0, 0, 1.0]])
    return [(Z @ H3(M))[:2] for M in Ws], z, {"move_px": float(max(np.ptp(cx), np.ptp(cy))), "rot_deg": float(np.degrees(np.ptp(ang)))}


# ----------------------------------------------------------------------------- проход 2: запись
def render(path, out, Ms, t, ffmpeg, crf):
    W, H, fps = t["W"], t["H"], t["fps"]
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", f"{fps:.6f}", "-i", "-",
           "-c:v", "libx264", "-preset", "fast", "-crf", str(crf), "-pix_fmt", "yuv420p", out]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    cap = cv2.VideoCapture(path); k = 0
    try:
        while True:
            ok, fr = cap.read()
            if not ok: break
            M = Ms[min(k, len(Ms) - 1)]
            pr.stdin.write(cv2.warpAffine(fr, M, (W, H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT101).tobytes()); k += 1
    finally:
        cap.release(); pr.stdin.close(); err = pr.stderr.read().decode("utf-8", "replace"); pr.wait()
    if pr.returncode: raise RuntimeError("ffmpeg: " + err[-400:])
    return k


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("inp"); ap.add_argument("out"); ap.add_argument("--ffmpeg", default="ffmpeg")
    ap.add_argument("--yunet", default=""); ap.add_argument("--rot", type=float, default=0.8); ap.add_argument("--zmax", type=float, default=1.5)
    ap.add_argument("--crf", type=int, default=12)
    a = ap.parse_args(); t0 = time.time()
    t = track(a.inp, a.yunet)
    if t["tracked"] < 0.5: raise RuntimeError(f"лицо удалось отследить только в {int(t['tracked'] * 100)}% кадров — стабилизация была бы хуже исходника")
    Ms, z, mv = lock_transforms(t, rot=min(max(a.rot, 0.0), 1.0), zmax=max(a.zmax, 1.0))
    n = render(a.inp, a.out, Ms, t, a.ffmpeg, a.crf)
    print(json.dumps({"ok": True, "frames": n, "zoom": round(z, 3), "face": t["src"], "tracked": round(t["tracked"], 3), "corrected": t["corrected"],
                      "move_px": round(mv["move_px"], 1), "rot_deg": round(mv["rot_deg"], 1), "seconds": round(time.time() - t0, 1)}), flush=True)


if __name__ == "__main__":
    try: main()
    except Exception as e:
        print(f"ОШИБКА: {e}", file=sys.stderr); sys.exit(1)
