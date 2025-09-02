import cv2
import json
import numpy as np
import os
from typing import List, Tuple, Dict, Any

# ---- Configuration ----
INPUT_VIDEO = "scai/video.mkv"
DEBUG_VIDEO = "debug_video.mp4"
RECTIFIED_VIDEO = "debug_rectified.mp4"
HOMOGRAPHY_JSON = "scai/homography_info.json"
TRACK_JSON = "scai/track.json"
BEV_DETECTION_VIDEO = "bev_detection.mp4"

# Toggle video generation globally
ENABLE_VIDEO_OUTPUT = False

# Lane divider lines and detection rectangle (original image coordinates)
LANE_DIVIDER_LINES: List[Tuple[Tuple[int, int], Tuple[int, int]]] = [
    ((1635, 0), (280, 2176)),
    ((1990, 0), (1870, 2176)),
    ((2380, 0), (3565, 2176)),
]

RECT_CORNERS_ORIGINAL: List[Tuple[int, int]] = [
    (410, 380),   # top-left
    (3720, 380),  # top-right
    (3720, 1190), # bottom-right
    (410, 1190),  # bottom-left
]

# ---- Helpers ----
def load_homography(path: str) -> np.ndarray:
    with open(path, "r") as f:
        data = json.load(f)
    H = np.asarray(data["H"], dtype=np.float64)
    if H.shape != (3, 3):
        raise ValueError("Homography matrix H must be 3x3")
    return H


def draw_overlays(frame: np.ndarray) -> np.ndarray:
    color_lane = (255, 0, 0)   # blue
    color_rect = (0, 165, 255) # orange
    color_line = (0, 255, 255) # yellow

    out = frame.copy()
    # Draw lane divider lines
    for (p1, p2) in LANE_DIVIDER_LINES:
        cv2.line(out, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), color_lane, 2)

    # Draw rectangle
    rect_np = np.array(RECT_CORNERS_ORIGINAL, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(out, [rect_np], isClosed=True, color=color_rect, thickness=2)

    # Draw center horizontal detection line (center of rectangle in original coords)
    x_left, y_top = RECT_CORNERS_ORIGINAL[0]
    x_right, _ = RECT_CORNERS_ORIGINAL[1]
    _, y_bottom = RECT_CORNERS_ORIGINAL[2]
    y_center = int(round((y_top + y_bottom) / 2.0))
    cv2.line(out, (x_left, y_center), (x_right, y_center), color_line, 2)

    return out


def apply_homography_to_points(H: np.ndarray, pts: List[Tuple[float, float]]) -> np.ndarray:
    """Apply projective transform H to 2D points. Returns Nx2 array of float64."""
    src = np.asarray(pts, dtype=np.float64)
    ones = np.ones((src.shape[0], 1), dtype=np.float64)
    src_h = np.hstack([src, ones])  # Nx3
    dst_h = (H @ src_h.T).T  # Nx3
    w = dst_h[:, 2:3]
    w[w == 0] = 1e-9
    dst = dst_h[:, :2] / w
    return dst


def compute_canvas_homography(H: np.ndarray, rect_corners: List[Tuple[int, int]]) -> Tuple[np.ndarray, int, int]:
    """
    Build a homography M so that the given original-image rectangle corners map exactly to
    the corners of the output canvas (0,0)-(W-1,0)-(W-1,H-1)-(0,H-1).
    Returns (M, W, H).
    """
    rectified = apply_homography_to_points(H, rect_corners)  # 4x2
    # Estimate target width/height from rectified edges
    tl, tr, br, bl = rectified.astype(np.float64)
    width_top = np.linalg.norm(tr - tl)
    width_bottom = np.linalg.norm(br - bl)
    height_left = np.linalg.norm(bl - tl)
    height_right = np.linalg.norm(br - tr)

    W = int(max(1, round((width_top + width_bottom) / 2.0)))
    Hout = int(max(1, round((height_left + height_right) / 2.0)))

    src = np.array([tl, tr, br, bl], dtype=np.float32)
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, Hout - 1], [0, Hout - 1]], dtype=np.float32)
    A = cv2.getPerspectiveTransform(src, dst)  # maps rectified -> perfect canvas
    M = A @ H  # maps original -> perfect canvas
    return M, W, Hout


def compute_bev_to_rectified_transform(H: np.ndarray,
                                       rect_corners: List[Tuple[int, int]],
                                       target_w: int,
                                       target_h: int) -> np.ndarray:
    """Compute transform that maps BEV coordinates (H output space) to the final rectified
    video pixel coordinates (target_w x target_h)."""
    rectified = apply_homography_to_points(H, rect_corners)  # 4x2
    tl, tr, br, bl = rectified.astype(np.float64)
    width_top = np.linalg.norm(tr - tl)
    width_bottom = np.linalg.norm(br - bl)
    height_left = np.linalg.norm(bl - tl)
    height_right = np.linalg.norm(br - tr)
    W = int(max(1, round((width_top + width_bottom) / 2.0)))
    Hout = int(max(1, round((height_left + height_right) / 2.0)))

    src = np.array([tl, tr, br, bl], dtype=np.float32)
    dst = np.array([[0, 0], [W - 1, 0], [W - 1, Hout - 1], [0, Hout - 1]], dtype=np.float32)
    A = cv2.getPerspectiveTransform(src, dst)  # BEV -> canvas
    S = np.array([[target_w / max(1.0, W), 0, 0], [0, target_h / max(1.0, Hout), 0], [0, 0, 1]], dtype=np.float64)
    A_scaled = S @ A
    return A_scaled


def make_debug_video(input_path: str, output_path: str) -> Tuple[float, int, int]:
    cap = cv2.VideoCapture(input_path)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open video: {input_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or fps != fps:  # handle NaN
        fps = 25.0
    in_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    in_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(output_path, fourcc, fps, (in_w, in_h))
    if not writer.isOpened():
        # Try common fallbacks
        for code in ["avc1", "XVID", "MJPG"]:
            writer = cv2.VideoWriter(output_path, cv2.VideoWriter_fourcc(*code), fps, (in_w, in_h))
            if writer.isOpened():
                break
        if not writer.isOpened():
            raise RuntimeError("Failed to open VideoWriter for debug video")

    frame_idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        annotated = draw_overlays(frame)
        writer.write(annotated)
        frame_idx += 1
        if frame_idx % 50 == 0:
            print(f"[debug] wrote {frame_idx} frames", flush=True)

    cap.release()
    writer.release()
    print(f"[debug] Saved {output_path}")
    return fps, in_w, in_h


def rectify_debug_video(debug_path: str, rectified_path: str, H: np.ndarray):
    cap = cv2.VideoCapture(debug_path)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open debug video: {debug_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or fps != fps:
        fps = 25.0

    # Compute homography mapping original -> perfect canvas using the rectangle
    M, W, Hout = compute_canvas_homography(H, RECT_CORNERS_ORIGINAL)

    # Compose scaling to 500x700 directly into the homography to avoid large intermediate frames
    target_w, target_h = 500, 700
    S = np.array([[target_w / max(1.0, W), 0, 0], [0, target_h / max(1.0, Hout), 0], [0, 0, 1]], dtype=np.float64)
    M_scaled = S @ M

    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(rectified_path, fourcc, fps, (target_w, target_h))
    if not writer.isOpened():
        for code in ["avc1", "XVID", "MJPG"]:
            writer = cv2.VideoWriter(rectified_path, cv2.VideoWriter_fourcc(*code), fps, (target_w, target_h))
            if writer.isOpened():
                break
        if not writer.isOpened():
            raise RuntimeError("Failed to open VideoWriter for rectified video")

    frame_idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        rectified = cv2.warpPerspective(frame, M_scaled, (target_w, target_h))
        writer.write(rectified)
        frame_idx += 1
        if frame_idx % 50 == 0:
            print(f"[rectify] wrote {frame_idx} frames", flush=True)

    cap.release()
    writer.release()
    print(f"[rectify] Saved {rectified_path}")


def load_tracks(path: str):
    with open(path, "r") as f:
        data = json.load(f)
    tracks = data.get("tracks", [])
    return tracks


def _color_from_track(track_obj) -> Tuple[int, int, int]:
    """Convert track color [r,g,b] in 0..1 floats to BGR 0..255 for OpenCV."""
    col = track_obj.get("color", [1.0, 1.0, 1.0])
    if not isinstance(col, (list, tuple)) or len(col) != 3:
        col = [1.0, 1.0, 1.0]
    r, g, b = [float(x) for x in col]
    return (int(b * 255) % 256, int(g * 255) % 256, int(r * 255) % 256)


def _apply_homography_pts(H: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """Vectorized homography for Nx2 points (float64). Returns Nx2."""
    ones = np.ones((pts.shape[0], 1), dtype=np.float64)
    src_h = np.hstack([pts, ones])
    dst_h = (H @ src_h.T).T
    w = dst_h[:, 2:3]
    w[w == 0] = 1e-9
    return dst_h[:, :2] / w


def _open_capture(rectified_path: str) -> Tuple[cv2.VideoCapture, float, int, int]:
    cap = cv2.VideoCapture(rectified_path)
    if not cap.isOpened():
        raise RuntimeError(f"Unable to open rectified video: {rectified_path}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0 or fps != fps:
        fps = 25.0
    out_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    out_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    return cap, float(fps), out_w, out_h


def _compute_transforms(H: np.ndarray,
                        rect_corners: List[Tuple[int, int]],
                        out_w: int,
                        out_h: int) -> Tuple[np.ndarray, np.ndarray]:
    """Return (A_scaled for BEV->rectified, M_scaled for original->rectified)."""
    A_scaled = compute_bev_to_rectified_transform(H, rect_corners, out_w, out_h)
    M_orig_to_canvas, W_tmp, H_tmp = compute_canvas_homography(H, rect_corners)
    S_canvas_to_target = np.array(
        [[out_w / max(1.0, W_tmp), 0, 0], [0, out_h / max(1.0, H_tmp), 0], [0, 0, 1]],
        dtype=np.float64,
    )
    M_scaled = S_canvas_to_target @ M_orig_to_canvas
    return A_scaled, M_scaled


def _create_writer(output_path: str, fps: float, out_w: int, out_h: int) -> cv2.VideoWriter:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(output_path, fourcc, fps, (out_w, out_h))
    if not writer.isOpened():
        for code in ["avc1", "XVID", "MJPG"]:
            writer = cv2.VideoWriter(output_path, cv2.VideoWriter_fourcc(*code), fps, (out_w, out_h))
            if writer.isOpened():
                break
        if not writer.isOpened():
            raise RuntimeError("Failed to open VideoWriter for bev detection video")
    return writer


def _index_tracks(tracks_json_path: str,
                  fps: float,
                  A_scaled: np.ndarray) -> Tuple[Dict[int, list], Dict[int, Tuple[int, int, int]], Dict[int, list]]:
    """Build frame_to_items, track_colors, track_timepoints from tracks file."""
    tracks = load_tracks(tracks_json_path)
    frame_to_items: Dict[int, list] = {}
    track_colors: Dict[int, Tuple[int, int, int]] = {}
    track_timepoints: Dict[int, List[Dict[str, Any]]] = {}

    def to_frame_idx(ts: float) -> int:
        try:
            return int(round(float(ts) * fps))
        except Exception:
            return 0

    for tr in tracks:
        tid = tr.get("id", -1)
        track_colors[tid] = _color_from_track(tr)
        for det in tr.get("dets", []):
            ts = det.get("det_timestamp", 0.0)
            cls_name = det.get("det_kp_class_name", "unknown")
            arr = det.get("det_birdeye", [])
            if not isinstance(arr, list) or len(arr) < 8:
                continue
            # Real-world BEV points (already in world units)
            pts_bev = np.array(arr, dtype=np.float64).reshape(-1, 2)
            # Also compute their projection for visualization only
            pts_px = _apply_homography_pts(A_scaled, pts_bev)

            # Centroids in both spaces
            centroid_bev = pts_bev.mean(axis=0)
            centroid_px = pts_px.mean(axis=0)

            # Compute front/back centers both in BEV (real) and rectified pixel for crossing detection
            order_px = np.argsort(pts_px[:, 1])
            top_two_px = pts_px[order_px[:2], :]
            bot_two_px = pts_px[order_px[2:], :]
            top_center_px = top_two_px.mean(axis=0)
            bottom_center_px = bot_two_px.mean(axis=0)

            order_bev = np.argsort(pts_bev[:, 1])
            top_two_bev = pts_bev[order_bev[:2], :]
            bot_two_bev = pts_bev[order_bev[2:], :]
            top_center_bev = top_two_bev.mean(axis=0)
            bottom_center_bev = bot_two_bev.mean(axis=0)

            fidx = to_frame_idx(ts)
            frame_to_items.setdefault(fidx, []).append({
                "track_id": tid,
                "poly": pts_px.astype(np.int32),
                "centroid": centroid_px.astype(np.float64),
            })

            track_timepoints.setdefault(tid, []).append({
                "ts": float(ts),
                # Rectified pixel space (used for detection-line crossing only)
                "centroid": centroid_px.astype(np.float64),
                "top_center": top_center_px.astype(np.float64),
                "bottom_center": bottom_center_px.astype(np.float64),
                # BEV real-world space (used for physical length/speed calculations)
                "centroid_bev": centroid_bev.astype(np.float64),
                "top_center_bev": top_center_bev.astype(np.float64),
                "bottom_center_bev": bottom_center_bev.astype(np.float64),
                "class": cls_name,
            })

    return frame_to_items, track_colors, track_timepoints


def _compute_detection_line_and_lanes(M_scaled: np.ndarray,
                                      rect_corners: List[Tuple[int, int]],
                                      out_w: int,
                                      out_h: int) -> Tuple[float, List[float]]:
    # Detection line (y) in rectified space
    x_left, y_top = rect_corners[0]
    x_right, _ = rect_corners[1]
    _, y_bottom = rect_corners[2]
    y_center_orig = (y_top + y_bottom) / 2.0
    det_line_pts_orig = np.array([[x_left, y_center_orig], [x_right, y_center_orig]], dtype=np.float64)
    det_line_pts_rect = _apply_homography_pts(M_scaled, det_line_pts_orig)
    y_det = float(np.mean(det_line_pts_rect[:, 1]))

    # Lane bounds from lane divider intersections with detection line
    def intersect_x_at_y(p1: np.ndarray, p2: np.ndarray, y: float) -> float:
        x1, y1 = float(p1[0]), float(p1[1])
        x2, y2 = float(p2[0]), float(p2[1])
        if abs(y2 - y1) < 1e-6:
            return x1
        t = (y - y1) / (y2 - y1)
        return x1 + t * (x2 - x1)

    lane_xs: List[float] = [0.0, float(out_w - 1)]
    for (p1o, p2o) in LANE_DIVIDER_LINES:
        pts = np.array([p1o, p2o], dtype=np.float64)
        pts_rect = _apply_homography_pts(M_scaled, pts)
        x_cross = intersect_x_at_y(pts_rect[0], pts_rect[1], y_det)
        if 0.0 <= x_cross <= (out_w - 1):
            lane_xs.append(float(x_cross))

    lane_xs = sorted(lane_xs)
    deduped: List[float] = []
    for x in lane_xs:
        if not deduped or abs(x - deduped[-1]) >= 1.0:
            deduped.append(x)
    return y_det, deduped


def _compute_metrics(track_timepoints: Dict[int, List[Dict[str, Any]]],
                     y_det: float,
                     lane_bounds: List[float]) -> Dict[str, Any]:
    metrics: Dict[str, Any] = {
        "detection_line_y": y_det,
        "lane_bounds_x": lane_bounds,
        "lanes": [],
    }
    for i in range(max(0, len(lane_bounds) - 1)):
        metrics["lanes"].append({
            "lane_index": i,
            "count": 0,
            "detections": [],
            # New: per-lane vehicle type counts
            "vehicle_types": {},
        })

    for tid, tps in track_timepoints.items():
        if len(tps) < 2:
            continue
        tps_sorted = sorted(tps, key=lambda d: d["ts"])
        front_cross_ts: float = None  # type: ignore
        centroid_cross_ts: float = None  # type: ignore
        back_cross_ts: float = None  # type: ignore
        lane_idx_for_vehicle = None
        cls_cross = str(tps_sorted[0].get("class", "unknown"))
        # We'll estimate vehicle length from each detection's BEV footprint up until
        # the back of the car crosses the detection line, then use the running average
        # for both the reported vehicle length and speed.
        length_direct: float = None  # mm, computed later based on timestamps
        for i in range(1, len(tps_sorted)):
            prev = tps_sorted[i - 1]
            curr = tps_sorted[i]
            cx0, cy0 = float(prev["centroid"][0]), float(prev["centroid"][1])
            cx1, cy1 = float(curr["centroid"][0]), float(curr["centroid"][1])
            y0, y1 = cy0, cy1
            dy = cy1 - cy0
            # Pixel space for crossing-detection along detection line
            top0 = np.asarray(prev["top_center"], dtype=np.float64)
            bot0 = np.asarray(prev["bottom_center"], dtype=np.float64)
            top1 = np.asarray(curr["top_center"], dtype=np.float64)
            bot1 = np.asarray(curr["bottom_center"], dtype=np.float64)
            if dy >= 0:
                f0, f1 = bot0, bot1
                b0, b1 = top0, top1
            else:
                f0, f1 = top0, top1
                b0, b1 = bot0, bot1

            on0 = abs(y0 - y_det) < 1e-6
            on1 = abs(y1 - y_det) < 1e-6
            crosses = (y0 - y_det) * (y1 - y_det) < 0 or on0 or on1
            if crosses:
                if abs(y1 - y0) < 1e-6:
                    frac_c = 0.0
                else:
                    frac_c = max(0.0, min(1.0, (y_det - y0) / (y1 - y0)))
                x_cross_c = cx0 + frac_c * (cx1 - cx0)
                ts_cross_c = float(prev["ts"] + frac_c * (curr["ts"] - prev["ts"]))
                if (centroid_cross_ts is None) or (ts_cross_c > centroid_cross_ts):
                    centroid_cross_ts = ts_cross_c
                    cls_cross = str(prev.get("class", "unknown"))
                    if lane_idx_for_vehicle is None:
                        for li in range(len(lane_bounds) - 1):
                            left_b, right_b = lane_bounds[li], lane_bounds[li + 1]
                            if (x_cross_c >= left_b) and (x_cross_c < right_b or (li == len(lane_bounds) - 2 and x_cross_c <= right_b)):
                                lane_idx_for_vehicle = li
                                break

            yf0, yf1 = float(f0[1]), float(f1[1])
            onf0 = abs(yf0 - y_det) < 1e-6
            onf1 = abs(yf1 - y_det) < 1e-6
            crosses_f = (yf0 - y_det) * (yf1 - y_det) < 0 or onf0 or onf1
            if crosses_f:
                if abs(yf1 - yf0) < 1e-6:
                    frac_f = 0.0
                else:
                    frac_f = max(0.0, min(1.0, (y_det - yf0) / (yf1 - yf0)))
                ts_cross_f = float(prev["ts"] + frac_f * (curr["ts"] - prev["ts"]))
                if (front_cross_ts is None) or (ts_cross_f > front_cross_ts):
                    front_cross_ts = ts_cross_f

            yb0, yb1 = float(b0[1]), float(b1[1])
            onb0 = abs(yb0 - y_det) < 1e-6
            onb1 = abs(yb1 - y_det) < 1e-6
            crosses_b = (yb0 - y_det) * (yb1 - y_det) < 0 or onb0 or onb1
            if crosses_b:
                if abs(yb1 - yb0) < 1e-6:
                    frac_b = 0.0
                else:
                    frac_b = max(0.0, min(1.0, (y_det - yb0) / (yb1 - yb0)))
                ts_cross_b = float(prev["ts"] + frac_b * (curr["ts"] - prev["ts"]))
                if (back_cross_ts is None) or (ts_cross_b > back_cross_ts):
                    back_cross_ts = ts_cross_b

            if back_cross_ts is not None:
                break

        # After determining crossing times, compute the running-average length using
        # BEV (real-world) footprint measurements up to the back-crossing time.
        try:
            cutoff_ts = back_cross_ts if back_cross_ts is not None else None
            length_samples_pre: List[float] = []
            for tp in tps_sorted:
                ts_tp = float(tp.get("ts", 0.0))
                if (cutoff_ts is None) or (ts_tp <= float(cutoff_ts)):
                    top_pt = np.asarray(tp.get("top_center_bev"), dtype=np.float64)
                    bot_pt = np.asarray(tp.get("bottom_center_bev"), dtype=np.float64)
                    length_samples_pre.append(float(np.linalg.norm(bot_pt - top_pt)))
                else:
                    # Stop once we've gone past the back-crossing time
                    break
            if len(length_samples_pre) > 0:
                # Running average (mean) as requested
                length_direct = float(sum(length_samples_pre) / len(length_samples_pre))
        except Exception:
            length_direct = None

        if (centroid_cross_ts is not None) and (lane_idx_for_vehicle is not None) and (0 <= lane_idx_for_vehicle < len(metrics["lanes"])):
            # Convert length from millimeters to meters, and compute velocity in km/h.
            length_m = None
            try:
                if length_direct is not None:
                    length_m = float(length_direct) / 1000.0  # mm -> m
            except Exception:
                length_m = None

            velocity_val = None  # km/h
            try:
                if (front_cross_ts is not None) and (back_cross_ts is not None) and (length_m is not None):
                    dt = float(back_cross_ts) - float(front_cross_ts)
                    if dt < 0:
                        dt = abs(dt)
                    if dt > 0:
                        v_mps = float(length_m) / dt  # m/s
                        velocity_val = v_mps * 3.6   # km/h
                        # Clip unrealistic speeds to avoid skewing averages
                        try:
                            if float(velocity_val) > 120.0:
                                velocity_val = None
                        except Exception:
                            velocity_val = None
            except Exception:
                velocity_val = None
            det_obj = {
                "timestamp": centroid_cross_ts,
                "centroid_crossing_ts": centroid_cross_ts,
                "front_crossing_ts": front_cross_ts,
                "back_crossing_ts": back_cross_ts,
                "track_id": int(tid),
                "type": cls_cross,
                # Metrics per detection
                # vehicle_length stored in meters; vehicle_velocity stored in km/h.
                "vehicle_length": float(length_m) if length_m is not None else None,
                "vehicle_velocity": velocity_val,
            }
            metrics["lanes"][lane_idx_for_vehicle]["detections"].append(det_obj)
            # Increment lane counters
            lane_obj = metrics["lanes"][lane_idx_for_vehicle]
            lane_obj["count"] += 1
            if cls_cross is not None:
                vt = str(cls_cross)
                vt_map = lane_obj.get("vehicle_types", {})
                vt_map[vt] = int(vt_map.get(vt, 0)) + 1
                lane_obj["vehicle_types"] = vt_map

    # Per-lane averages and new metrics (vehicle type counts already updated)
    for lane in metrics.get("lanes", []):
        dets_sorted = sorted(
            lane.get("detections", []),
            key=lambda d: float(d.get("centroid_crossing_ts")) if d.get("centroid_crossing_ts") is not None else float("inf"),
        )
        sum_headway = sum_gap = 0.0
        cnt_headway = cnt_gap = 0
        prev = None
        # For occupancy and observation duration
        engaged_sum = 0.0  # sum of (back - front) where available
        timeline_values: List[float] = []
        for d in dets_sorted:
            if prev is not None:
                t_prev_c = prev.get("centroid_crossing_ts")
                t_curr_c = d.get("centroid_crossing_ts")
                if (t_prev_c is not None) and (t_curr_c is not None):
                    dt_h = float(t_curr_c) - float(t_prev_c)
                    if dt_h >= 0:
                        sum_headway += dt_h
                        cnt_headway += 1
                t_prev_b = prev.get("back_crossing_ts")
                t_curr_f = d.get("front_crossing_ts")
                if (t_prev_b is not None) and (t_curr_f is not None):
                    dt_g = float(t_curr_f) - float(t_prev_b)
                    if dt_g >= 0:
                        sum_gap += dt_g
                        cnt_gap += 1
            prev = d
            # Accumulate occupancy engaged time for each detection if both ends are available
            t_f = d.get("front_crossing_ts")
            t_b = d.get("back_crossing_ts")
            if (t_f is not None) and (t_b is not None):
                dt_occ = float(t_b) - float(t_f)
                if dt_occ > 0:
                    engaged_sum += dt_occ
            # Track any timestamps to derive observation window
            for k in ("front_crossing_ts", "back_crossing_ts", "centroid_crossing_ts"):
                tv = d.get(k)
                if tv is not None:
                    try:
                        timeline_values.append(float(tv))
                    except Exception:
                        pass

        # Headway and gap
        lane["average_headway"] = (sum_headway / cnt_headway) if cnt_headway > 0 else None
        lane["average_gap"] = (sum_gap / cnt_gap) if cnt_gap > 0 else None

        # Per-lane aggregates: vehicle length and velocity
        lengths = [float(d["vehicle_length"]) for d in dets_sorted if d.get("vehicle_length") is not None]
        speeds = [float(d["vehicle_velocity"]) for d in dets_sorted if d.get("vehicle_velocity") is not None]
        lane["average_vehicle_length"] = (sum(lengths) / len(lengths)) if len(lengths) > 0 else None
        lane["min_vehicle_length"] = (min(lengths) if len(lengths) > 0 else None)
        lane["max_vehicle_length"] = (max(lengths) if len(lengths) > 0 else None)

        # Speed stats (km/h)
        lane["average_vehicle_velocity"] = (sum(speeds) / len(speeds)) if len(speeds) > 0 else None
        lane["min_vehicle_velocity"] = (min(speeds) if len(speeds) > 0 else None)
        lane["max_vehicle_velocity"] = (max(speeds) if len(speeds) > 0 else None)

        # Observation window and derivatives
        if len(timeline_values) >= 2:
            obs_start = min(timeline_values)
            obs_end = max(timeline_values)
            obs_dur = max(0.0, float(obs_end) - float(obs_start))
        else:
            obs_dur = 0.0
        lane["observation_duration_seconds"] = obs_dur if obs_dur > 0 else None
        lane["occupancy_time_total_seconds"] = engaged_sum if engaged_sum > 0 else 0.0
        if obs_dur > 0:
            lane["occupancy_rate"] = engaged_sum / obs_dur
            lane["flow_rate_per_hour"] = (float(lane.get("count", 0)) / (obs_dur / 3600.0))
        else:
            lane["occupancy_rate"] = None
            lane["flow_rate_per_hour"] = None

        # Aliases to match requested field names
        lane["average_occupancy_rate"] = lane.get("occupancy_rate")
        lane["flow_rate"] = lane.get("flow_rate_per_hour")
        lane["average_velocity"] = lane.get("average_vehicle_velocity")
        lane["min_velocity"] = lane.get("min_vehicle_velocity")
        lane["max_velocity"] = lane.get("max_vehicle_velocity")

        # Per-lane vehicle density (veh/km) = flow rate (veh/h) / avg speed (km/h)
        fr = lane.get("flow_rate_per_hour")
        av = lane.get("average_vehicle_velocity")
        if (fr is not None) and (av is not None) and (float(av) > 0.0):
            try:
                lane["vehicle_density"] = float(fr) / float(av)
            except Exception:
                lane["vehicle_density"] = None
        else:
            lane["vehicle_density"] = None

    # Overall averages
    try:
        valid_lane_headways = [float(l["average_headway"]) for l in metrics.get("lanes", []) if l.get("average_headway") is not None]
        valid_lane_gaps = [float(l["average_gap"]) for l in metrics.get("lanes", []) if l.get("average_gap") is not None]
        metrics["average_headway_all_lanes"] = (sum(valid_lane_headways) / len(valid_lane_headways)) if len(valid_lane_headways) > 0 else None
        metrics["average_gap_all_lanes"] = (sum(valid_lane_gaps) / len(valid_lane_gaps)) if len(valid_lane_gaps) > 0 else None
        # New: average occupancy rate and flow rate across lanes
        valid_occ = [float(l["occupancy_rate"]) for l in metrics.get("lanes", []) if l.get("occupancy_rate") is not None]
        valid_flow = [float(l["flow_rate_per_hour"]) for l in metrics.get("lanes", []) if l.get("flow_rate_per_hour") is not None]
        metrics["average_occupancy_rate_all_lanes"] = (sum(valid_occ) / len(valid_occ)) if len(valid_occ) > 0 else None
        metrics["average_flow_rate_all_lanes"] = (sum(valid_flow) / len(valid_flow)) if len(valid_flow) > 0 else None

        # New: global vehicle length stats and speed averages across lanes
        all_lengths = []
        all_speeds = []
        for lane in metrics.get("lanes", []):
            dets = lane.get("detections", [])
            for d in dets:
                if d.get("vehicle_length") is not None:
                    try:
                        all_lengths.append(float(d["vehicle_length"]))
                    except Exception:
                        pass
                if d.get("vehicle_velocity") is not None:
                    try:
                        all_speeds.append(float(d["vehicle_velocity"]))
                    except Exception:
                        pass
        metrics["average_vehicle_length_all_lanes"] = (sum(all_lengths) / len(all_lengths)) if len(all_lengths) > 0 else None
        metrics["min_vehicle_length_all_lanes"] = (min(all_lengths) if len(all_lengths) > 0 else None)
        metrics["max_vehicle_length_all_lanes"] = (max(all_lengths) if len(all_lengths) > 0 else None)
        metrics["average_vehicle_velocity_all_lanes"] = (sum(all_speeds) / len(all_speeds)) if len(all_speeds) > 0 else None
        # New: global min/max vehicle speed across lanes (km/h)
        metrics["min_vehicle_velocity_all_lanes"] = (min(all_speeds) if len(all_speeds) > 0 else None)
        metrics["max_vehicle_velocity_all_lanes"] = (max(all_speeds) if len(all_speeds) > 0 else None)

        # Overall vehicle density (veh/km) = average flow rate (veh/h) / average speed (km/h)
        afr = metrics.get("average_flow_rate_all_lanes")
        avs = metrics.get("average_vehicle_velocity_all_lanes")
        if (afr is not None) and (avs is not None) and (float(avs) > 0.0):
            try:
                metrics["vehicle_density_all_lanes"] = float(afr) / float(avs)
            except Exception:
                metrics["vehicle_density_all_lanes"] = None
        else:
            metrics["vehicle_density_all_lanes"] = None

        # New: per-type averages across lanes (average count per lane), and totals
        L = len(metrics.get("lanes", []))
        type_totals: Dict[str, int] = {}
        for lane in metrics.get("lanes", []):
            for k, v in lane.get("vehicle_types", {}).items():
                try:
                    type_totals[k] = int(type_totals.get(k, 0)) + int(v)
                except Exception:
                    # Skip non-integer values
                    pass
        if L > 0:
            metrics["average_vehicle_types_per_lane"] = {k: (float(v) / float(L)) for k, v in type_totals.items()}
        else:
            metrics["average_vehicle_types_per_lane"] = {}
        metrics["vehicle_types_total_all_lanes"] = type_totals
    except Exception:
        metrics["average_headway_all_lanes"] = None
        metrics["average_gap_all_lanes"] = None
        metrics["average_occupancy_rate_all_lanes"] = None
        metrics["average_flow_rate_all_lanes"] = None
        metrics["average_vehicle_types_per_lane"] = {}
        metrics["vehicle_types_total_all_lanes"] = {}
        # Ensure new global keys exist even on failure
        metrics["average_vehicle_length_all_lanes"] = None
        metrics["min_vehicle_length_all_lanes"] = None
        metrics["max_vehicle_length_all_lanes"] = None
        metrics["average_vehicle_velocity_all_lanes"] = None
    # Do not override computed global metrics here

    return metrics


def _render_video_frames(cap: cv2.VideoCapture,
                         writer: cv2.VideoWriter,
                         frame_to_items: Dict[int, list],
                         track_colors: Dict[int, Tuple[int, int, int]]):
    frame_idx = 0
    track_histories: Dict[int, List[Tuple[int, int]]] = {}
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        for it in frame_to_items.get(frame_idx, []):
            tid = it["track_id"]
            color = track_colors.get(tid, (0, 255, 0))
            poly = it["poly"].reshape((-1, 1, 2))
            centroid = it["centroid"]
            cv2.polylines(frame, [poly], isClosed=True, color=color, thickness=2)
            cx, cy = int(round(centroid[0])), int(round(centroid[1]))
            cv2.circle(frame, (cx, cy), 3, color, thickness=-1)
            track_histories.setdefault(tid, []).append((cx, cy))
        for tid, pts in track_histories.items():
            if len(pts) >= 2:
                color = track_colors.get(tid, (0, 255, 0))
                cv2.polylines(frame, [np.array(pts, dtype=np.int32).reshape((-1, 1, 2))], isClosed=False, color=color, thickness=2)
        writer.write(frame)
        frame_idx += 1
        if frame_idx % 50 == 0:
            print(f"[bev] processed {frame_idx} frames", flush=True)


def _save_metrics(metrics: Dict[str, Any], path: str = "metrics.json"):
    try:
        with open(path, "w") as f:
            json.dump(metrics, f, indent=2)
        print("[metrics] Saved metrics.json")
    except Exception as e:
        print(f"[metrics] Failed to save metrics.json: {e}")


def render_bev_detections_on_rectified(rectified_path: str,
                                       output_path: str,
                                       H: np.ndarray,
                                       rect_corners: List[Tuple[int, int]],
                                       tracks_json_path: str):
    # Open input and get basic info
    cap, fps, out_w, out_h = _open_capture(rectified_path)

    # Compute transforms
    A_scaled, M_scaled = _compute_transforms(H, rect_corners, out_w, out_h)

    # Build indexes from tracks
    frame_to_items, track_colors, track_timepoints = _index_tracks(tracks_json_path, fps, A_scaled)

    # Metrics: detection line and lanes, then compute
    y_det, lane_bounds = _compute_detection_line_and_lanes(M_scaled, rect_corners, out_w, out_h)
    metrics = _compute_metrics(track_timepoints, y_det, lane_bounds)

    # Optionally render video
    if ENABLE_VIDEO_OUTPUT:
        writer = _create_writer(output_path, fps, out_w, out_h)
        _render_video_frames(cap, writer, frame_to_items, track_colors)
        cap.release()
        writer.release()
        print(f"[bev] Saved {output_path}")
    else:
        # Skip reading all frames; close the capture
        cap.release()
        print("[bev] Video generation disabled; skipped writing frames")

    # Save metrics JSON
    _save_metrics(metrics)


def main():
    if ENABLE_VIDEO_OUTPUT:
        print("[start] Generating debug overlays video...")
        fps, w, h = make_debug_video(INPUT_VIDEO, DEBUG_VIDEO)
        print("[start] Loading homography and rectifying debug video...")
        H = load_homography(HOMOGRAPHY_JSON)
        rectify_debug_video(DEBUG_VIDEO, RECTIFIED_VIDEO, H)
        print("[start] Rendering BEV detections on rectified video...")
        render_bev_detections_on_rectified(RECTIFIED_VIDEO, BEV_DETECTION_VIDEO, H, RECT_CORNERS_ORIGINAL, TRACK_JSON)
    else:
        print("[bev] Video generation disabled; skipped writing frames")

    print("[done]")


if __name__ == "__main__":
    main()

