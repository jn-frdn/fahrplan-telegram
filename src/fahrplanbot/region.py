"""Is a point in North Rhine-Westphalia? Chooses the timetable server, nothing else.

The outline is the state border from OpenStreetMap (relation 62761, © OpenStreetMap
contributors, ODbL), simplified to about 2 km. Stored in hundredths of a degree as lon,lat
of the first corner, then the step to each next corner (same data as the website).
"""

from itertools import accumulate

STEPS = (
    587, 5105, 3, -8, 13, 1, -1, -5, 7, -1, -2, -7, -10, -5, 7, -8, 23, -8, -7, -11, 15, -4, -1,
    -11, 7, -6, 0, 7, 4, -5, 15, 5, 10, -5, 10, 3, -6, 10, 13, -1, 6, 10, 27, 9, 13, -1, 4, 8, 29,
    5, 0, 5, 10, 2, -2, 8, 5, 2, 6, -1, -2, -5, 15, -5, -2, -5, 8, -8, 9, -1, 4, 5, -4, 5, 14, 9, 9,
    -2, 10, 6, 0, 5, 8, 5, -3, 7, 21, 2, -3, 2, 8, 8, -5, 6, -13, -2, -3, 3, 5, 4, 8, 6, 25, 1, -5,
    9, 13, 4, 7, -3, 0, -4, 13, 1, 15, 13, -3, 2, 11, 3, -8, 1, 1, 9, 8, 12, -14, -1, 2, 6, -7, 2,
    0, 4, -9, 1, 1, 9, -6, 2, 2, 4, -14, 1, -2, 5, 6, -1, 3, 5, -12, 5, 16, 12, -3, 4, 5, 4, -4, 2,
    -25, -11, -14, 1, -1, 10, -5, 3, -14, -2, -9, -7, -12, 2, 1, -5, 13, -5, 0, -15, 8, -2, -11,
    -8, -14, 2, -8, -6, -21, -3, -10, 4, 13, 4, 1, 5, -12, 4, 6, 6, -3, 3, 6, 1, -39, 17, -2, -10,
    -28, -12, -31, -3, -13, -11, -10, 0, -7, -8, 14, -7, -10, -7, -34, -3, 1, -4, -25, 8, -5, -2,
    7, -5, -11, 3, -11, -5, 4, -5, -3, -3, 16, -8, -3, -5, 12, -10, 2, -15, -16, -12, 1, -7, 9, 2,
    -3, -2, 4, -1, -22, -13,
)  # fmt: skip

XS = tuple(accumulate(STEPS[0::2]))
YS = tuple(accumulate(STEPS[1::2]))


def in_nrw(lat: float, lon: float) -> bool:
    """Ray casting against the outline above."""
    x, y = lon * 100, lat * 100
    inside = False
    j = len(XS) - 1
    for i in range(len(XS)):
        xi, yi, xj, yj = XS[i], YS[i], XS[j], YS[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside
