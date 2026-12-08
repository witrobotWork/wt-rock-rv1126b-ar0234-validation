from pathlib import Path
assert Path('/etc/wt-rock-camera-profile').read_text().strip()=='dual-ar0234'
assert Path('/sys/module/ar0234/parameters/four_lane_fps').read_text().strip()=='60'
assert Path('/sys/class/video4linux/v4l-subdev4/name').read_text().strip()=='m01_b_ar0234 1-0010'
assert Path('/sys/class/video4linux/v4l-subdev9/name').read_text().strip()=='m00_b_ar0234 4-0010'
