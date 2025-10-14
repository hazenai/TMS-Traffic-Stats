"""
Metrics Service
Computes traffic metrics from window data files.
"""
import json
import numpy as np
import cv2
from pathlib import Path
from typing import List, Tuple, Dict, Any
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class MetricsService:
    """Service for computing traffic metrics from track data windows"""
    
    def __init__(self, 
                 homography_json: str,
                 image_width: int = 4096,
                 image_height: int = 2176,
                 output_width: int = 1920,
                 output_height: int = 1080):
        """
        Initialize MetricsService
        
        Args:
            homography_json: Path to homography matrix JSON file
            image_width: Original image width in pixels
            image_height: Original image height in pixels
            output_width: Output rectified image width in pixels
            output_height: Output rectified image height in pixels
        """
        self.homography_json = homography_json
        self.IMAGE_WIDTH = image_width
        self.IMAGE_HEIGHT = image_height
        self.OUT_W = output_width
        self.OUT_H = output_height
        
        # Lane divider lines and detection rectangle (original image coordinates)
        self.LANE_DIVIDER_LINES: List[Tuple[Tuple[int, int], Tuple[int, int]]] = [
            ((940, 760), (1710, 330)),
            ((1480, 760), (1980, 330)),
            ((1980, 760), (2300, 330)),
            ((2400, 760), (2600, 330)),
            ((2700, 760), (2700, 330)),
            ((3150, 760), (3000, 330)),
            ((3680, 760), (3300, 330)),
        ]
        
        self.RECT_CORNERS_ORIGINAL: List[Tuple[int, int]] = [
            (940, 760),   # top-left
            (3680, 760),  # top-right
            (3680, 340),  # bottom-right
            (940, 340),   # bottom-left
        ]
        
        # Load homography matrix
        self.H = self._load_homography(homography_json)
        
        # Compute transforms
        self.A_scaled, self.M_scaled = self._compute_transforms(
            self.H, self.RECT_CORNERS_ORIGINAL, self.OUT_W, self.OUT_H
        )
        
        logger.info(f"MetricsService initialized with homography from {homography_json}")
    
    def _load_homography(self, path: str) -> np.ndarray:
        """Load homography matrix from JSON file"""
        with open(path, "r") as f:
            data = json.load(f)
        H = np.asarray(data["H"], dtype=np.float64)
        if H.shape != (3, 3):
            raise ValueError("Homography matrix H must be 3x3")
        return H
    
    def _apply_homography_to_points(self, H: np.ndarray, pts: List[Tuple[float, float]]) -> np.ndarray:
        """Apply projective transform H to 2D points. Returns Nx2 array of float64."""
        src = np.asarray(pts, dtype=np.float64)
        ones = np.ones((src.shape[0], 1), dtype=np.float64)
        src_h = np.hstack([src, ones])  # Nx3
        dst_h = (H @ src_h.T).T  # Nx3
        w = dst_h[:, 2:3]
        w[w == 0] = 1e-9
        dst = dst_h[:, :2] / w
        return dst
    
    def _compute_canvas_homography(self, H: np.ndarray, rect_corners: List[Tuple[int, int]]) -> Tuple[np.ndarray, int, int]:
        """Build a homography M so that the given original-image rectangle corners map exactly to canvas corners."""
        rectified = self._apply_homography_to_points(H, rect_corners)  # 4x2
        tl, tr, br, bl = rectified.astype(np.float64)
        width_top = np.linalg.norm(tr - tl)
        width_bottom = np.linalg.norm(br - bl)
        height_left = np.linalg.norm(bl - tl)
        height_right = np.linalg.norm(br - tr)

        W = int(max(1, round((width_top + width_bottom) / 2.0)))
        Hout = int(max(1, round((height_left + height_right) / 2.0)))

        src = np.array([tl, tr, br, bl], dtype=np.float32)
        dst = np.array([[0, 0], [W - 1, 0], [W - 1, Hout - 1], [0, Hout - 1]], dtype=np.float32)
        A = cv2.getPerspectiveTransform(src, dst)
        M = A @ H
        return M, W, Hout
    
    def _compute_bev_to_rectified_transform(self, H: np.ndarray,
                                           rect_corners: List[Tuple[int, int]],
                                           target_w: int,
                                           target_h: int) -> np.ndarray:
        """Compute transform that maps BEV coordinates to final rectified video pixel coordinates."""
        rectified = self._apply_homography_to_points(H, rect_corners)
        tl, tr, br, bl = rectified.astype(np.float64)
        width_top = np.linalg.norm(tr - tl)
        width_bottom = np.linalg.norm(br - bl)
        height_left = np.linalg.norm(bl - tl)
        height_right = np.linalg.norm(br - tr)
        W = int(max(1, round((width_top + width_bottom) / 2.0)))
        Hout = int(max(1, round((height_left + height_right) / 2.0)))

        src = np.array([tl, tr, br, bl], dtype=np.float32)
        dst = np.array([[0, 0], [W - 1, 0], [W - 1, Hout - 1], [0, Hout - 1]], dtype=np.float32)
        A = cv2.getPerspectiveTransform(src, dst)
        S = np.array([[target_w / max(1.0, W), 0, 0], [0, target_h / max(1.0, Hout), 0], [0, 0, 1]], dtype=np.float64)
        A_scaled = S @ A
        return A_scaled
    
    def _apply_homography_pts(self, H: np.ndarray, pts: np.ndarray) -> np.ndarray:
        """Vectorized homography for Nx2 points (float64). Returns Nx2."""
        ones = np.ones((pts.shape[0], 1), dtype=np.float64)
        src_h = np.hstack([pts, ones])
        dst_h = (H @ src_h.T).T
        w = dst_h[:, 2:3]
        w[w == 0] = 1e-9
        return dst_h[:, :2] / w
    
    def _compute_transforms(self, H: np.ndarray,
                           rect_corners: List[Tuple[int, int]],
                           out_w: int,
                           out_h: int) -> Tuple[np.ndarray, np.ndarray]:
        """Return (A_scaled for BEV->rectified, M_scaled for original->rectified)."""
        A_scaled = self._compute_bev_to_rectified_transform(H, rect_corners, out_w, out_h)
        M_orig_to_canvas, W_tmp, H_tmp = self._compute_canvas_homography(H, rect_corners)
        S_canvas_to_target = np.array(
            [[out_w / max(1.0, W_tmp), 0, 0], [0, out_h / max(1.0, H_tmp), 0], [0, 0, 1]],
            dtype=np.float64,
        )
        M_scaled = S_canvas_to_target @ M_orig_to_canvas
        return A_scaled, M_scaled
    
    def _index_tracks(self, track_obj: Dict[str, Any],
                     track_id: int,
                     A_scaled: np.ndarray,
                     chunk_id: int,
                     original_track_id: int) -> List[Dict[str, Any]]:
        """Process a single track object and return a list of timepoints."""
        timepoints: List[Dict[str, Any]] = []
        
        det_history = track_obj.get("det_history", [])
        
        for det_idx, det in enumerate(det_history):
            ts_ms = det.get("timestamp", 0)
            ts_seconds = float(ts_ms) / 1000.0
            cls_name = det.get("class", "unknown")
            footprint = det.get("footprint", [])
            
            if not isinstance(footprint, list) or len(footprint) < 4:
                continue
            
            # Unnormalize footprint coordinates
            unnormalized_footprint = [
                (point[0] * self.IMAGE_WIDTH, point[1] * self.IMAGE_HEIGHT)
                for point in footprint
            ]
            
            # Apply homography to get BEV coordinates
            bird_eye = self._apply_homography_to_points(self.H, unnormalized_footprint)
            
            if not isinstance(bird_eye, np.ndarray) or bird_eye.shape[0] < 4:
                continue

            pts_bev = np.array(bird_eye, dtype=np.float64)
            if pts_bev.shape[0] < 4:
                continue
            
            # Compute projection to rectified pixel space
            pts_px = self._apply_homography_pts(A_scaled, pts_bev)
            
            # Compute centroids in both spaces
            centroid_bev = pts_bev.mean(axis=0)
            centroid_px = pts_px.mean(axis=0)
            
            # Compute front/back centers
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
            
            timepoints.append({
                "ts": float(ts_seconds),
                "centroid": centroid_px.astype(np.float64).tolist(),
                "top_center": top_center_px.astype(np.float64).tolist(),
                "bottom_center": bottom_center_px.astype(np.float64).tolist(),
                "centroid_bev": centroid_bev.astype(np.float64).tolist(),
                "top_center_bev": top_center_bev.astype(np.float64).tolist(),
                "bottom_center_bev": bottom_center_bev.astype(np.float64).tolist(),
                "class": cls_name,
            })
        
        return timepoints
    
    def _index_windows(self, window_json_path: str,
                      A_scaled: np.ndarray) -> Dict[int, Dict[str, Any]]:
        """Process a window.json file containing multiple chunks with tracks."""
        with open(window_json_path, "r") as f:
            window_data = json.load(f)
        
        logger.info(f"Processing window data from {window_json_path}")
        track_data: Dict[int, Dict[str, Any]] = {}
        
        chunks = window_data.get("chunks", [])
        track_id_counter = 0
        
        for chunk_idx, chunk in enumerate(chunks):
            chunk_id = chunk.get("Chunk_id", chunk_idx)
            tracks = chunk.get("tracks", [])
            
            for track_idx, track_obj in enumerate(tracks):
                original_track_id = track_obj.get("track_id", track_idx)
                timepoints = self._index_tracks(track_obj, track_id_counter, A_scaled, chunk_id, original_track_id)
                
                if len(timepoints) > 0:
                    track_data[track_id_counter] = {
                        "chunk_id": chunk_id,
                        "original_track_id": original_track_id,
                        "timepoints": timepoints
                    }
                    track_id_counter += 1
        
        logger.info(f"Indexed {track_id_counter} tracks with {sum(len(v['timepoints']) for v in track_data.values())} total timepoints")
        return track_data
    
    def _compute_detection_line_and_lanes(self, M_scaled: np.ndarray,
                                         rect_corners: List[Tuple[int, int]],
                                         out_w: int,
                                         out_h: int) -> Tuple[float, List[float]]:
        """Compute detection line Y position and lane boundary X positions in rectified space."""
        x_left, y_top = rect_corners[0]
        x_right, _ = rect_corners[1]
        _, y_bottom = rect_corners[2]
        y_center_orig = (y_top + y_bottom) / 2.0
        det_line_pts_orig = np.array([[x_left, y_center_orig], [x_right, y_center_orig]], dtype=np.float64)
        det_line_pts_rect = self._apply_homography_pts(M_scaled, det_line_pts_orig)
        y_det = float(np.mean(det_line_pts_rect[:, 1]))

        def intersect_x_at_y(p1: np.ndarray, p2: np.ndarray, y: float) -> float:
            x1, y1 = float(p1[0]), float(p1[1])
            x2, y2 = float(p2[0]), float(p2[1])
            if abs(y2 - y1) < 1e-6:
                return x1
            t = (y - y1) / (y2 - y1)
            return x1 + t * (x2 - x1)

        lane_xs: List[float] = [0.0, float(out_w - 1)]
        for (p1o, p2o) in self.LANE_DIVIDER_LINES:
            pts = np.array([p1o, p2o], dtype=np.float64)
            pts_rect = self._apply_homography_pts(M_scaled, pts)
            x_cross = intersect_x_at_y(pts_rect[0], pts_rect[1], y_det)
            if 0.0 <= x_cross <= (out_w - 1):
                lane_xs.append(float(x_cross))

        lane_xs = sorted(lane_xs)
        deduped: List[float] = []
        for x in lane_xs:
            if not deduped or abs(x - deduped[-1]) >= 1.0:
                deduped.append(x)
        
        logger.info(f"Detection line Y: {y_det:.2f}, Lanes: {len(deduped) - 1}")
        return y_det, deduped
    
    def _compute_metrics(self, track_data: Dict[int, Dict[str, Any]],
                        y_det: float,
                        lane_bounds: List[float]) -> Dict[str, Any]:
        """Compute traffic metrics from track data."""
        logger.info(f"Computing metrics for {len(track_data)} tracks")
        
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
                "vehicle_types": {},
            })
        
        for tid, track_info in track_data.items():
            tps = track_info["timepoints"]
            chunk_id = track_info["chunk_id"]
            original_track_id = track_info["original_track_id"]
            
            if len(tps) < 2:
                continue
            
            tps_sorted = sorted(tps, key=lambda d: d["ts"])
            front_cross_ts = None
            centroid_cross_ts = None
            back_cross_ts = None
            lane_idx_for_vehicle = None
            cls_cross = str(tps_sorted[0].get("class", "unknown"))
            length_direct = None
            
            for i in range(1, len(tps_sorted)):
                prev = tps_sorted[i - 1]
                curr = tps_sorted[i]
                
                cx0, cy0 = float(prev["centroid"][0]), float(prev["centroid"][1])
                cx1, cy1 = float(curr["centroid"][0]), float(curr["centroid"][1])
                dy = cy1 - cy0
                
                top0 = np.asarray(prev["top_center"], dtype=np.float64)
                bot0 = np.asarray(prev["bottom_center"], dtype=np.float64)
                top1 = np.asarray(curr["top_center"], dtype=np.float64)
                bot1 = np.asarray(curr["bottom_center"], dtype=np.float64)
                
                if dy >= 0:
                    f0, f1 = top0, top1
                    b0, b1 = bot0, bot1
                else:
                    f0, f1 = bot0, bot1
                    b0, b1 = top0, top1
                
                # Check centroid crossing
                y0, y1 = cy0, cy1
                on0 = abs(y0 - y_det) < 1e-6
                on1 = abs(y1 - y_det) < 1e-6
                crosses = (y0 - y_det) * (y1 - y_det) < 0 or on0 or on1
                
                if crosses:
                    if abs(y1 - y0) < 1e-6:
                        frac_c = 0.5
                    else:
                        frac_c = (y_det - y0) / (y1 - y0)
                    x_cross_c = cx0 + frac_c * (cx1 - cx0)
                    ts_cross_c = float(prev["ts"] + frac_c * (curr["ts"] - prev["ts"]))
                    
                    if (centroid_cross_ts is None) or (ts_cross_c > centroid_cross_ts):
                        centroid_cross_ts = ts_cross_c
                        # Determine lane
                        for li in range(len(lane_bounds) - 1):
                            if lane_bounds[li] <= x_cross_c <= lane_bounds[li + 1]:
                                lane_idx_for_vehicle = li
                                break
                
                # Check front crossing
                yf0, yf1 = float(f0[1]), float(f1[1])
                onf0 = abs(yf0 - y_det) < 1e-6
                onf1 = abs(yf1 - y_det) < 1e-6
                crosses_f = (yf0 - y_det) * (yf1 - y_det) < 0 or onf0 or onf1
                
                if crosses_f:
                    if abs(yf1 - yf0) < 1e-6:
                        frac_f = 0.5
                    else:
                        frac_f = (y_det - yf0) / (yf1 - yf0)
                    ts_cross_f = float(prev["ts"] + frac_f * (curr["ts"] - prev["ts"]))
                    if (front_cross_ts is None) or (ts_cross_f > front_cross_ts):
                        front_cross_ts = ts_cross_f
                
                # Check back crossing
                yb0, yb1 = float(b0[1]), float(b1[1])
                onb0 = abs(yb0 - y_det) < 1e-6
                onb1 = abs(yb1 - y_det) < 1e-6
                crosses_b = (yb0 - y_det) * (yb1 - y_det) < 0 or onb0 or onb1
                
                if crosses_b:
                    if abs(yb1 - yb0) < 1e-6:
                        frac_b = 0.5
                    else:
                        frac_b = (y_det - yb0) / (yb1 - yb0)
                    ts_cross_b = float(prev["ts"] + frac_b * (curr["ts"] - prev["ts"]))
                    if (back_cross_ts is None) or (ts_cross_b > back_cross_ts):
                        back_cross_ts = ts_cross_b
                
                if back_cross_ts is not None:
                    break
            
            # Compute length from BEV measurements
            try:
                cutoff_ts = back_cross_ts if back_cross_ts is not None else None
                length_samples_pre: List[float] = []
                
                for tp in tps_sorted:
                    ts_tp = float(tp.get("ts", 0.0))
                    if (cutoff_ts is None) or (ts_tp <= float(cutoff_ts)):
                        top_bev = np.asarray(tp["top_center_bev"], dtype=np.float64)
                        bot_bev = np.asarray(tp["bottom_center_bev"], dtype=np.float64)
                        len_mm = float(np.linalg.norm(bot_bev - top_bev))
                        length_samples_pre.append(len_mm)
                    else:
                        break
                
                if len(length_samples_pre) > 0:
                    length_direct = float(sum(length_samples_pre) / len(length_samples_pre))
            except Exception:
                length_direct = None
            
            # Add detection to lane
            if (centroid_cross_ts is not None) and (lane_idx_for_vehicle is not None) and (0 <= lane_idx_for_vehicle < len(metrics["lanes"])):
                length_m = None
                try:
                    if length_direct is not None:
                        length_m = length_direct / 1000.0
                except Exception:
                    length_m = None
                
                velocity_val = None
                try:
                    if (front_cross_ts is not None) and (back_cross_ts is not None) and (length_m is not None):
                        dt = abs(float(back_cross_ts) - float(front_cross_ts))
                        if dt > 0:
                            velocity_val = (length_m / dt) * 3.6
                except Exception:
                    velocity_val = None
                
                det_obj = {
                    "timestamp": centroid_cross_ts,
                    "centroid_crossing_ts": centroid_cross_ts,
                    "front_crossing_ts": front_cross_ts,
                    "back_crossing_ts": back_cross_ts,
                    "track_id": int(tid),
                    "chunk_id": chunk_id,
                    "original_track_id": original_track_id,
                    "type": cls_cross,
                    "vehicle_length": float(length_m) if length_m is not None else None,
                    "vehicle_velocity": velocity_val,
                }
                
                metrics["lanes"][lane_idx_for_vehicle]["detections"].append(det_obj)
                lane_obj = metrics["lanes"][lane_idx_for_vehicle]
                lane_obj["count"] += 1
                
                if cls_cross is not None:
                    vt = str(cls_cross)
                    vt_map = lane_obj.get("vehicle_types", {})
                    vt_map[vt] = int(vt_map.get(vt, 0)) + 1
                    lane_obj["vehicle_types"] = vt_map
        
        # Compute per-lane aggregates
        for lane in metrics.get("lanes", []):
            dets_sorted = sorted(
                lane.get("detections", []),
                key=lambda d: float(d.get("centroid_crossing_ts")) if d.get("centroid_crossing_ts") is not None else float("inf"),
            )
            
            sum_headway = sum_gap = 0.0
            cnt_headway = cnt_gap = 0
            prev = None
            engaged_sum = 0.0
            timeline_values: List[float] = []
            
            for d in dets_sorted:
                if prev is not None:
                    t_prev_c = prev.get("centroid_crossing_ts")
                    t_curr_c = d.get("centroid_crossing_ts")
                    if (t_prev_c is not None) and (t_curr_c is not None):
                        dt_hw = float(t_curr_c) - float(t_prev_c)
                        if dt_hw > 0:
                            sum_headway += dt_hw
                            cnt_headway += 1
                    
                    t_prev_b = prev.get("back_crossing_ts")
                    t_curr_f = d.get("front_crossing_ts")
                    if (t_prev_b is not None) and (t_curr_f is not None):
                        dt_gap = float(t_curr_f) - float(t_prev_b)
                        if dt_gap > 0:
                            sum_gap += dt_gap
                            cnt_gap += 1
                
                prev = d
                
                t_f = d.get("front_crossing_ts")
                t_b = d.get("back_crossing_ts")
                if (t_f is not None) and (t_b is not None):
                    dt_occ = float(t_b) - float(t_f)
                    if dt_occ > 0:
                        engaged_sum += dt_occ
                
                for k in ("front_crossing_ts", "back_crossing_ts", "centroid_crossing_ts"):
                    tv = d.get(k)
                    if tv is not None:
                        timeline_values.append(float(tv))
            
            lane["average_headway"] = (sum_headway / cnt_headway) if cnt_headway > 0 else None
            lane["average_gap"] = (sum_gap / cnt_gap) if cnt_gap > 0 else None
            
            lengths = [float(d["vehicle_length"]) for d in dets_sorted if d.get("vehicle_length") is not None]
            speeds = [float(d["vehicle_velocity"]) for d in dets_sorted if d.get("vehicle_velocity") is not None]
            
            lane["average_vehicle_length"] = (sum(lengths) / len(lengths)) if len(lengths) > 0 else None
            lane["min_vehicle_length"] = (min(lengths) if len(lengths) > 0 else None)
            lane["max_vehicle_length"] = (max(lengths) if len(lengths) > 0 else None)
            
            lane["average_vehicle_velocity"] = (sum(speeds) / len(speeds)) if len(speeds) > 0 else None
            lane["min_vehicle_velocity"] = (min(speeds) if len(speeds) > 0 else None)
            lane["max_vehicle_velocity"] = (max(speeds) if len(speeds) > 0 else None)
            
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
            
            lane["average_occupancy_rate"] = lane.get("occupancy_rate")
            lane["flow_rate"] = lane.get("flow_rate_per_hour")
            lane["average_velocity"] = lane.get("average_vehicle_velocity")
            lane["min_velocity"] = lane.get("min_vehicle_velocity")
            lane["max_velocity"] = lane.get("max_vehicle_velocity")
            
            fr = lane.get("flow_rate_per_hour")
            av = lane.get("average_vehicle_velocity")
            if (fr is not None) and (av is not None) and (float(av) > 0.0):
                try:
                    lane["vehicle_density"] = float(fr) / float(av)
                except Exception:
                    lane["vehicle_density"] = None
            else:
                lane["vehicle_density"] = None
        
        # Compute overall averages
        try:
            valid_lane_headways = [float(l["average_headway"]) for l in metrics.get("lanes", []) if l.get("average_headway") is not None]
            valid_lane_gaps = [float(l["average_gap"]) for l in metrics.get("lanes", []) if l.get("average_gap") is not None]
            metrics["average_headway_all_lanes"] = (sum(valid_lane_headways) / len(valid_lane_headways)) if len(valid_lane_headways) > 0 else None
            metrics["average_gap_all_lanes"] = (sum(valid_lane_gaps) / len(valid_lane_gaps)) if len(valid_lane_gaps) > 0 else None
            
            valid_occ = [float(l["occupancy_rate"]) for l in metrics.get("lanes", []) if l.get("occupancy_rate") is not None]
            valid_flow = [float(l["flow_rate_per_hour"]) for l in metrics.get("lanes", []) if l.get("flow_rate_per_hour") is not None]
            metrics["average_occupancy_rate_all_lanes"] = (sum(valid_occ) / len(valid_occ)) if len(valid_occ) > 0 else None
            metrics["average_flow_rate_all_lanes"] = (sum(valid_flow) / len(valid_flow)) if len(valid_flow) > 0 else None
            
            all_lengths = []
            all_speeds = []
            for lane in metrics.get("lanes", []):
                dets = lane.get("detections", [])
                for d in dets:
                    if d.get("vehicle_length") is not None:
                        all_lengths.append(float(d["vehicle_length"]))
                    if d.get("vehicle_velocity") is not None:
                        all_speeds.append(float(d["vehicle_velocity"]))
            
            metrics["average_vehicle_length_all_lanes"] = (sum(all_lengths) / len(all_lengths)) if len(all_lengths) > 0 else None
            metrics["min_vehicle_length_all_lanes"] = (min(all_lengths) if len(all_lengths) > 0 else None)
            metrics["max_vehicle_length_all_lanes"] = (max(all_lengths) if len(all_lengths) > 0 else None)
            metrics["average_vehicle_velocity_all_lanes"] = (sum(all_speeds) / len(all_speeds)) if len(all_speeds) > 0 else None
            metrics["min_vehicle_velocity_all_lanes"] = (min(all_speeds) if len(all_speeds) > 0 else None)
            metrics["max_vehicle_velocity_all_lanes"] = (max(all_speeds) if len(all_speeds) > 0 else None)
            
            afr = metrics.get("average_flow_rate_all_lanes")
            avs = metrics.get("average_vehicle_velocity_all_lanes")
            if (afr is not None) and (avs is not None) and (float(avs) > 0.0):
                try:
                    metrics["vehicle_density_all_lanes"] = float(afr) / float(avs)
                except Exception:
                    metrics["vehicle_density_all_lanes"] = None
            else:
                metrics["vehicle_density_all_lanes"] = None
            
            L = len(metrics.get("lanes", []))
            type_totals: Dict[str, int] = {}
            for lane in metrics.get("lanes", []):
                for k, v in lane.get("vehicle_types", {}).items():
                    type_totals[k] = type_totals.get(k, 0) + int(v)
            
            if L > 0:
                metrics["average_vehicle_types_per_lane"] = {k: (float(v) / float(L)) for k, v in type_totals.items()}
            else:
                metrics["average_vehicle_types_per_lane"] = {}
            metrics["vehicle_types_total_all_lanes"] = type_totals
        except Exception as e:
            logger.error(f"Error computing overall metrics: {e}")
            metrics["average_headway_all_lanes"] = None
            metrics["average_gap_all_lanes"] = None
            metrics["average_occupancy_rate_all_lanes"] = None
            metrics["average_flow_rate_all_lanes"] = None
            metrics["average_vehicle_types_per_lane"] = {}
            metrics["vehicle_types_total_all_lanes"] = {}
            metrics["average_vehicle_length_all_lanes"] = None
            metrics["min_vehicle_length_all_lanes"] = None
            metrics["max_vehicle_length_all_lanes"] = None
            metrics["average_vehicle_velocity_all_lanes"] = None
        
        logger.info(f"Metrics computation complete: {sum(lane['count'] for lane in metrics.get('lanes', []))} total detections")
        return metrics
    
    def compute_metrics_for_window(self, window_json_path: str, output_json_path: str = None) -> Dict[str, Any]:
        """
        Compute metrics for a given window file.
        
        Args:
            window_json_path: Path to window JSON file
            output_json_path: Optional path to save metrics JSON. If None, uses window name + '_metrics.json'
            
        Returns:
            Dictionary containing computed metrics
        """
        logger.info(f"="*80)
        logger.info(f"Processing window: {window_json_path}")
        
        # Index tracks from window
        track_data = self._index_windows(window_json_path, self.A_scaled)
        
        if len(track_data) == 0:
            logger.warning(f"No tracks found in window {window_json_path}")
            return {}
        
        # Compute detection line and lanes
        y_det, lane_bounds = self._compute_detection_line_and_lanes(
            self.M_scaled, self.RECT_CORNERS_ORIGINAL, self.OUT_W, self.OUT_H
        )
        
        # Compute metrics
        metrics = self._compute_metrics(track_data, y_det, lane_bounds)
        
        # Save metrics to disk if output path is provided
        if output_json_path is not None:
            try:
                with open(output_json_path, "w") as f:
                    json.dump(metrics, f, indent=2)
                logger.info(f"Metrics saved to: {output_json_path}")
            except Exception as e:
                logger.error(f"Failed to save metrics: {e}")
        else:
            logger.debug("Skipping metrics file save (output path not provided)")
        
        logger.info(f"="*80)
        return metrics
