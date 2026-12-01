import cv2
import numpy as np


def polygon(points, size):
    return None if not points else np.array(points, np.float32) * np.array(size, np.float32)


def inside(poly, point):
    return poly is not None and cv2.pointPolygonTest(poly, (float(point[0]), float(point[1])), False) >= 0


def footprint_points(box, fraction=0.3, nx=5, ny=3):
    """Sample points in the lower part of a box, which approximates where a vehicle touches the road."""
    x1, y1, x2, y2 = box
    top = y2 - (y2 - y1) * fraction
    return [(x, y) for x in np.linspace(x1, x2, nx) for y in np.linspace(top, y2, ny)]


def overlap(poly, box):
    if poly is None:
        return 0.0
    points = footprint_points(box)
    return sum(inside(poly, p) for p in points) / len(points)


def segments_cross(p1, p2, q1, q2):
    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    d1, d2 = side(q1, q2, p1), side(q1, q2, p2)
    d3, d4 = side(p1, p2, q1), side(p1, p2, q2)
    return d1 * d2 <= 0 and d3 * d4 < 0 and not (d1 == 0 and d2 == 0)
