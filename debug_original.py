import json
from typing import List, Tuple
import numpy as np
import matplotlib.pyplot as plt
import cv2

# Load the track data
with open('track_data.json', 'r') as f:
    data = json.load(f)

# Define lane divider lines and rectangle corners
LANE_DIVIDER_LINES: List[Tuple[Tuple[int, int], Tuple[int, int]]] = [
    ((940, 760), (1710, 330)),
    ((1480, 760), (1980, 330)),
    ((1980, 760), (2300, 330)),
    ((2400, 760), (2600, 330)),
    ((2700, 760), (2700, 330)),
    ((3150, 760), (3000, 330)),
    ((3680, 760), (3300, 330)),
]

RECT_CORNERS_ORIGINAL: List[Tuple[int, int]] = [
    (940, 760),   # top-left
    (3680, 760),  # top-right
    (3680, 340),  # bottom-right
    (940, 340),   # bottom-left
]

# ---- Helpers ----
def load_homography(path: str) -> np.ndarray:
    with open(path, "r") as f:
        data = json.load(f)
    H = np.asarray(data["H"], dtype=np.float64)
    if H.shape != (3, 3):
        raise ValueError("Homography matrix H must be 3x3")
    return H

HOMOGRAPHY_JSON = "/home/arqam/hazen/data/homography_info.json"
H = load_homography(HOMOGRAPHY_JSON)

def apply_homography_to_points(H: np.ndarray, pts: List[Tuple[float, float]]) -> np.ndarray:
    """Apply projective transform H to 2D points using OpenCV. Returns Nx2 array of float64."""
    src = np.asarray(pts, dtype=np.float32).reshape(-1, 1, 2)
    dst = cv2.perspectiveTransform(src, H.astype(np.float32))
    return dst.reshape(-1, 2).astype(np.float64)

IMAGE_WIDTH = 4096
IMAGE_HEIGHT = 2176

# Create plot for bird's eye view comparison
fig, ax = plt.subplots(figsize=(16, 12))
ax.set_aspect('equal')
ax.set_xlabel('X (meters)', fontsize=12)
ax.set_ylabel('Y (meters)', fontsize=12)
ax.set_title('Bird\'s Eye View: Ground Truth vs Homography-Transformed Footprints', fontsize=14)
ax.grid(True, alpha=0.3)

# Generate distinct colors for each track
import matplotlib.cm as cm
colors = cm.rainbow(np.linspace(0, 1, sum(len(chunk['tracks']) for chunk in data['chunks'])))
color_idx = 0

print("=" * 80)
print("HOMOGRAPHY VERIFICATION")
print("=" * 80)

for chunk in data['chunks']:
    for track in chunk['tracks']:
        track_color = colors[color_idx]
        color_idx += 1
        
        for det in track['det_history']:
            if 'footprint' in det and 'bird_eye' in det:
                footprint = det['footprint']
                bird_eye = det['bird_eye']
                
                if len(footprint) == 4 and len(bird_eye) == 4:
                    # FIXED: Extract only x, y from footprint (ignoring confidence score)
                    unnormalized_footprint = [
                        (point[0] * IMAGE_WIDTH, point[1] * IMAGE_HEIGHT)
                        for point in footprint
                    ]
                    
                    # Apply homography
                    transformed_points = apply_homography_to_points(H, unnormalized_footprint)
                    
                    # Convert homography output from millimeters to meters
                    transformed_points_meters = transformed_points / 1000.0
                    
                    # Convert bird_eye to numpy array
                    bird_eye_array = np.asarray(bird_eye, dtype=np.float64)
                    
                    # Calculate error
                    error = np.abs(transformed_points_meters - bird_eye_array).max()
                    if error > 0.9:
                        print(f"Max error: {error:.4f} meters")
                    
                    # Plot bird_eye rectangle (ground truth)
                    bird_eye_x = [p[0] for p in bird_eye_array] + [bird_eye_array[0, 0]]
                    bird_eye_y = [p[1] for p in bird_eye_array] + [bird_eye_array[0, 1]]
                    ax.plot(bird_eye_x, bird_eye_y, color=track_color, linewidth=2, 
                           linestyle='-', alpha=0.7, label='_nolegend_')
                    
                    # Plot transformed footprint (homography applied)
                    transformed_x = [p[0] for p in transformed_points_meters] + [transformed_points_meters[0, 0]]
                    transformed_y = [p[1] for p in transformed_points_meters] + [transformed_points_meters[0, 1]]
                    ax.plot(transformed_x, transformed_y, color=track_color, linewidth=2, 
                           linestyle='--', alpha=0.7, label='_nolegend_')

# Transform and plot lane divider lines
print("\nTransforming lane divider lines...")
for line_start, line_end in LANE_DIVIDER_LINES:
    # Transform both endpoints of the line
    line_points = [line_start, line_end]
    transformed_line = apply_homography_to_points(H, line_points)
    transformed_line_meters = transformed_line / 1000.0
    
    # Plot the transformed line
    ax.plot([transformed_line_meters[0, 0], transformed_line_meters[1, 0]], 
            [transformed_line_meters[0, 1], transformed_line_meters[1, 1]], 
            color='blue', linewidth=2, linestyle='-', alpha=0.8, label='_nolegend_')

# Transform and plot rectangle corners
print("Transforming rectangle corners...")
transformed_rect = apply_homography_to_points(H, RECT_CORNERS_ORIGINAL)
transformed_rect_meters = transformed_rect / 1000.0

# Close the rectangle by adding the first point at the end
rect_x = [p[0] for p in transformed_rect_meters] + [transformed_rect_meters[0, 0]]
rect_y = [p[1] for p in transformed_rect_meters] + [transformed_rect_meters[0, 1]]
ax.plot(rect_x, rect_y, color='green', linewidth=3, linestyle='-', alpha=0.8, label='_nolegend_')

# Add legend
from matplotlib.lines import Line2D
legend_elements = [
    Line2D([0], [0], color='black', linewidth=2, linestyle='-', label='Ground Truth (bird_eye)'),
    Line2D([0], [0], color='black', linewidth=2, linestyle='--', label='Homography-Transformed (footprint)'),
    Line2D([0], [0], color='blue', linewidth=2, linestyle='-', label='Lane Dividers (transformed)'),
    Line2D([0], [0], color='green', linewidth=3, linestyle='-', label='ROI Rectangle (transformed)')
]
ax.legend(handles=legend_elements, loc='upper right', fontsize=12)

plt.tight_layout()
plt.savefig('homography_verification.png', dpi=150, bbox_inches='tight')

plt.gca().invert_xaxis()
plt.gca().invert_yaxis()
plt.savefig('testing-inverted.png', dpi=150, bbox_inches='tight')
print("=" * 80)
print("Plot saved as 'homography_verification.png'")
print("=" * 80)
                    
