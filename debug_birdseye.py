import json
from typing import List, Tuple
import matplotlib.pyplot as plt
import matplotlib.image as mpimg
import numpy as np

# Load the master image
img = mpimg.imread('../master.png')
img_height, img_width = img.shape[:2]

print(f"Image dimensions: {img_width}x{img_height}")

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

# Create figure and display the image
fig, ax = plt.subplots(figsize=(16, 9))
# ax.imshow(img)

# Invert y-axis to match image coordinate system (y increases downward)
ax.invert_yaxis()
ax.set_xlim(0, img_width)
ax.set_ylim(img_height, 0)

# Plot lane divider lines
for line in LANE_DIVIDER_LINES:
    xs = [line[0][0], line[1][0]]
    ys = [line[0][1], line[1][1]]
    ax.plot(xs, ys, 'r-', linewidth=2, alpha=0.7)

# Plot the rectangle
rect_xs = [corner[0] for corner in RECT_CORNERS_ORIGINAL]
rect_ys = [corner[1] for corner in RECT_CORNERS_ORIGINAL]
# Close the rectangle
rect_xs.append(RECT_CORNERS_ORIGINAL[0][0])
rect_ys.append(RECT_CORNERS_ORIGINAL[0][1])
ax.plot(rect_xs, rect_ys, 'b-', linewidth=2, alpha=0.7)

# Plot footprint points (scaled from 0-1 to image dimensions)
highlighted_ids = {73138, 73141, 73135}

for chunk in data['chunks']:
    for track in chunk['tracks']:
        track_id = track.get('track_id', None)
        for det in track['det_history']:
            if 'footprint' in det:
                footprint = det['footprint']
                if len(footprint) == 4:
                    # Scale coordinates from 0-1 to actual image dimensions
                    xs = [point[0] * img_width for point in footprint]
                    ys = [point[1] * img_height for point in footprint]
                    # Close the rectangle by adding the first point at the end
                    xs.append(xs[0])
                    ys.append(ys[0])
                    # Determine style based on track ID
                    if track_id in highlighted_ids:
                        ax.plot(xs, ys, 'y-', linewidth=2, alpha=0.9)  # Highlighted in yellow
                    else:
                        ax.plot(xs, ys, 'g--', linewidth=1, alpha=0.5)  # Default style

# Remove axes for cleaner look
ax.axis('off')

# Save the annotated image
plt.tight_layout()
plt.savefig('master_annotated.png', dpi=150, bbox_inches='tight', pad_inches=0)
print("Annotated image saved as 'master_annotated.png'")

# # Display the plot
# plt.show()
