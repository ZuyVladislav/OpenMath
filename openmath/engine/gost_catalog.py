"""GOST rolled steel profiles & structural steel catalog with Pint physical units.

Includes real standard reference tables:
- I-beams (GOST 8239-89): h, b, s, t, A, m, Ix, Wx, ix, Iy, Wy, iy
- Channels (GOST 8240-97): h, b, s, t, A, m, Ix, Wx, ix, Iy, Wy, iy
- Equal-leg angles (GOST 8509-93): b, t, A, m, Ix, ix
- Structural & machine-building steels (GOST 27772 / GOST 380 / GOST 4543):
  Ry (yield), Ru (ultimate), E (Young's modulus), G (shear modulus), rho (density), nu
"""

from __future__ import annotations

from typing import Any

import pint

from openmath.units import get_ureg

# GOST 8239-89 hot-rolled I-beams:
# (h_mm, b_mm, s_mm, t_mm, A_cm2, m_kg_m, Ix_cm4, Wx_cm3, ix_cm, Iy_cm4, Wy_cm3, iy_cm)
_IBEAM_GOST_8239: dict[str, dict[str, float]] = {
    "10":  {"h": 100, "b": 55,  "s": 4.5,  "t": 7.2,  "A": 12.0,  "m": 9.46,  "Ix": 198,    "Wx": 39.7,  "ix": 4.06, "Iy": 17.9,  "Wy": 6.49,  "iy": 1.22},
    "12":  {"h": 120, "b": 64,  "s": 4.8,  "t": 7.3,  "A": 14.7,  "m": 11.5,  "Ix": 350,    "Wx": 58.4,  "ix": 4.88, "Iy": 27.9,  "Wy": 8.72,  "iy": 1.38},
    "14":  {"h": 140, "b": 73,  "s": 4.9,  "t": 7.5,  "A": 17.4,  "m": 13.7,  "Ix": 572,    "Wx": 81.7,  "ix": 5.73, "Iy": 41.9,  "Wy": 11.5,  "iy": 1.55},
    "16":  {"h": 160, "b": 81,  "s": 5.0,  "t": 7.8,  "A": 20.2,  "m": 15.9,  "Ix": 873,    "Wx": 109.0, "ix": 6.57, "Iy": 58.6,  "Wy": 14.5,  "iy": 1.70},
    "18":  {"h": 180, "b": 90,  "s": 5.1,  "t": 8.1,  "A": 23.4,  "m": 18.4,  "Ix": 1290,   "Wx": 143.0, "ix": 7.42, "Iy": 82.6,  "Wy": 18.4,  "iy": 1.88},
    "20":  {"h": 200, "b": 100, "s": 5.2,  "t": 8.4,  "A": 26.8,  "m": 21.0,  "Ix": 1840,   "Wx": 184.0, "ix": 8.28, "Iy": 115.0, "Wy": 23.1,  "iy": 2.07},
    "22":  {"h": 220, "b": 110, "s": 5.4,  "t": 8.7,  "A": 30.6,  "m": 24.0,  "Ix": 2550,   "Wx": 232.0, "ix": 9.13, "Iy": 157.0, "Wy": 28.6,  "iy": 2.27},
    "24":  {"h": 240, "b": 115, "s": 5.6,  "t": 9.5,  "A": 34.8,  "m": 27.3,  "Ix": 3460,   "Wx": 289.0, "ix": 9.97, "Iy": 198.0, "Wy": 34.5,  "iy": 2.37},
    "27":  {"h": 270, "b": 125, "s": 6.0,  "t": 9.8,  "A": 40.2,  "m": 31.5,  "Ix": 5010,   "Wx": 371.0, "ix": 11.2, "Iy": 260.0, "Wy": 41.5,  "iy": 2.54},
    "30":  {"h": 300, "b": 135, "s": 6.5,  "t": 10.2, "A": 46.5,  "m": 36.5,  "Ix": 7080,   "Wx": 472.0, "ix": 12.3, "Iy": 337.0, "Wy": 49.9,  "iy": 2.69},
    "33":  {"h": 330, "b": 140, "s": 7.0,  "t": 11.2, "A": 53.8,  "m": 42.2,  "Ix": 9840,   "Wx": 597.0, "ix": 13.5, "Iy": 419.0, "Wy": 59.9,  "iy": 2.79},
    "36":  {"h": 360, "b": 145, "s": 7.5,  "t": 12.3, "A": 61.9,  "m": 48.6,  "Ix": 13380,  "Wx": 743.0, "ix": 14.7, "Iy": 516.0, "Wy": 71.1,  "iy": 2.89},
    "40":  {"h": 400, "b": 155, "s": 8.3,  "t": 13.0, "A": 72.6,  "m": 57.0,  "Ix": 19062,  "Wx": 953.0, "ix": 16.2, "Iy": 667.0, "Wy": 86.1,  "iy": 3.03},
    "45":  {"h": 450, "b": 160, "s": 9.0,  "t": 14.2, "A": 84.7,  "m": 66.5,  "Ix": 27696,  "Wx": 1231.0,"ix": 18.1, "Iy": 808.0, "Wy": 101.0, "iy": 3.09},
    "50":  {"h": 500, "b": 170, "s": 10.0, "t": 15.2, "A": 100.0, "m": 78.5,  "Ix": 39727,  "Wx": 1589.0,"ix": 19.9, "Iy": 1043.0,"Wy": 123.0, "iy": 3.23},
    "55":  {"h": 550, "b": 180, "s": 11.0, "t": 16.5, "A": 118.0, "m": 92.6,  "Ix": 55962,  "Wx": 2035.0,"ix": 21.8, "Iy": 1356.0,"Wy": 151.0, "iy": 3.39},
    "60":  {"h": 600, "b": 190, "s": 12.0, "t": 17.8, "A": 138.0, "m": 108.0, "Ix": 76806,  "Wx": 2560.0,"ix": 23.6, "Iy": 1725.0,"Wy": 182.0, "iy": 3.54},
}

# GOST 8240-97 hot-rolled channels (series P - parallel flanges):
_CHANNEL_GOST_8240: dict[str, dict[str, float]] = {
    "5":   {"h": 50,  "b": 32,  "s": 4.4, "t": 7.0,  "A": 6.16,  "m": 4.84, "Ix": 22.8,   "Wx": 9.10,  "ix": 1.92, "Iy": 5.61,  "Wy": 2.75, "iy": 0.95},
    "6.5": {"h": 65,  "b": 36,  "s": 4.4, "t": 7.2,  "A": 7.51,  "m": 5.90, "Ix": 48.6,   "Wx": 15.0,  "ix": 2.54, "Iy": 8.70,  "Wy": 3.68, "iy": 1.08},
    "8":   {"h": 80,  "b": 40,  "s": 4.5, "t": 7.4,  "A": 8.98,  "m": 7.05, "Ix": 89.4,   "Wx": 22.4,  "ix": 3.16, "Iy": 12.8,  "Wy": 4.75, "iy": 1.19},
    "10":  {"h": 100, "b": 46,  "s": 4.5, "t": 7.6,  "A": 10.9,  "m": 8.59, "Ix": 174.0,  "Wx": 34.8,  "ix": 3.99, "Iy": 20.4,  "Wy": 6.46, "iy": 1.37},
    "12":  {"h": 120, "b": 52,  "s": 4.8, "t": 7.8,  "A": 13.3,  "m": 10.4, "Ix": 304.0,  "Wx": 50.6,  "ix": 4.78, "Iy": 31.2,  "Wy": 8.52, "iy": 1.53},
    "14":  {"h": 140, "b": 58,  "s": 4.9, "t": 8.1,  "A": 15.6,  "m": 12.3, "Ix": 491.0,  "Wx": 70.2,  "ix": 5.60, "Iy": 45.4,  "Wy": 11.0, "iy": 1.70},
    "16":  {"h": 160, "b": 64,  "s": 5.0, "t": 8.4,  "A": 18.1,  "m": 14.2, "Ix": 747.0,  "Wx": 93.4,  "ix": 6.42, "Iy": 63.3,  "Wy": 13.8, "iy": 1.87},
    "18":  {"h": 180, "b": 70,  "s": 5.1, "t": 8.7,  "A": 20.7,  "m": 16.3, "Ix": 1090.0, "Wx": 121.0, "ix": 7.24, "Iy": 86.0,  "Wy": 17.0, "iy": 2.04},
    "20":  {"h": 200, "b": 76,  "s": 5.2, "t": 9.0,  "A": 23.4,  "m": 18.4, "Ix": 1520.0, "Wx": 152.0, "ix": 8.07, "Iy": 113.0, "Wy": 20.5, "iy": 2.20},
    "22":  {"h": 220, "b": 82,  "s": 5.4, "t": 9.5,  "A": 26.7,  "m": 21.0, "Ix": 2110.0, "Wx": 192.0, "ix": 8.89, "Iy": 151.0, "Wy": 25.1, "iy": 2.37},
    "24":  {"h": 240, "b": 90,  "s": 5.6, "t": 10.0, "A": 30.6,  "m": 24.0, "Ix": 2900.0, "Wx": 242.0, "ix": 9.73, "Iy": 208.0, "Wy": 31.6, "iy": 2.60},
    "27":  {"h": 270, "b": 95,  "s": 6.0, "t": 10.5, "A": 35.2,  "m": 27.7, "Ix": 4160.0, "Wx": 308.0, "ix": 10.9, "Iy": 262.0, "Wy": 37.3, "iy": 2.73},
    "30":  {"h": 300, "b": 100, "s": 6.5, "t": 11.0, "A": 40.5,  "m": 31.8, "Ix": 5810.0, "Wx": 387.0, "ix": 12.0, "Iy": 327.0, "Wy": 43.6, "iy": 2.84},
    "33":  {"h": 330, "b": 105, "s": 7.0, "t": 11.7, "A": 46.5,  "m": 36.5, "Ix": 7980.0, "Wx": 484.0, "ix": 13.1, "Iy": 410.0, "Wy": 51.8, "iy": 2.97},
    "36":  {"h": 360, "b": 110, "s": 7.5, "t": 12.6, "A": 53.4,  "m": 41.9, "Ix": 10820.0,"Wx": 601.0, "ix": 14.2, "Iy": 513.0, "Wy": 61.7, "iy": 3.10},
    "40":  {"h": 400, "b": 115, "s": 8.0, "t": 13.5, "A": 61.5,  "m": 48.3, "Ix": 15220.0,"Wx": 761.0, "ix": 15.7, "Iy": 642.0, "Wy": 73.4, "iy": 3.23},
}

# GOST 8509-93 equal-leg angles:
_ANGLE_GOST_8509: dict[str, dict[str, float]] = {
    "25x3":   {"b": 25,  "t": 3,  "A": 1.43, "m": 1.12, "Ix": 0.81,  "ix": 0.75},
    "32x4":   {"b": 32,  "t": 4,  "A": 2.43, "m": 1.91, "Ix": 2.26,  "ix": 0.96},
    "40x4":   {"b": 40,  "t": 4,  "A": 3.08, "m": 2.42, "Ix": 4.58,  "ix": 1.22},
    "50x5":   {"b": 50,  "t": 5,  "A": 4.80, "m": 3.77, "Ix": 11.2,  "ix": 1.53},
    "63x5":   {"b": 63,  "t": 5,  "A": 6.13, "m": 4.81, "Ix": 23.1,  "ix": 1.94},
    "75x6":   {"b": 75,  "t": 6,  "A": 8.73, "m": 6.85, "Ix": 46.6,  "ix": 2.31},
    "90x7":   {"b": 90,  "t": 7,  "A": 12.28,"m": 9.64, "Ix": 94.3,  "ix": 2.77},
    "100x8":  {"b": 100, "t": 8,  "A": 15.59,"m": 12.24,"Ix": 147.0, "ix": 3.07},
    "125x10": {"b": 125, "t": 10, "A": 24.33,"m": 19.10,"Ix": 359.0, "ix": 3.84},
    "140x10": {"b": 140, "t": 10, "A": 27.33,"m": 21.45,"Ix": 512.0, "ix": 4.33},
    "160x10": {"b": 160, "t": 10, "A": 31.43,"m": 24.67,"Ix": 774.0, "ix": 4.96},
    "200x12": {"b": 200, "t": 12, "A": 47.10,"m": 36.97,"Ix": 1823.0,"ix": 6.22},
}

# GOST 10704-91 / GOST 8732-78 steel round pipes:
# D (mm), t (mm), A (cm^2), m (kg/m), Ix (cm^4), Wx (cm^3), ix (cm)
_PIPE_GOST_10704: dict[str, dict[str, float]] = {
    "57x3.5":  {"D": 57,  "t": 3.5, "A": 5.88,  "m": 4.62,  "Ix": 21.1,   "Wx": 7.40,   "ix": 1.89},
    "76x3.5":  {"D": 76,  "t": 3.5, "A": 7.97,  "m": 6.26,  "Ix": 52.5,   "Wx": 13.8,   "ix": 2.57},
    "89x4":    {"D": 89,  "t": 4.0, "A": 10.68, "m": 8.38,  "Ix": 96.4,   "Wx": 21.7,   "ix": 3.00},
    "108x4":   {"D": 108, "t": 4.0, "A": 13.07, "m": 10.26, "Ix": 177.0,  "Wx": 32.8,   "ix": 3.68},
    "133x4.5": {"D": 133, "t": 4.5, "A": 18.17, "m": 14.26, "Ix": 374.0,  "Wx": 56.3,   "ix": 4.54},
    "159x5":   {"D": 159, "t": 5.0, "A": 24.19, "m": 18.99, "Ix": 718.0,  "Wx": 90.3,   "ix": 5.45},
    "219x6":   {"D": 219, "t": 6.0, "A": 40.15, "m": 31.52, "Ix": 2277.0, "Wx": 208.0,  "ix": 7.53},
    "273x7":   {"D": 273, "t": 7.0, "A": 58.50, "m": 45.92, "Ix": 5175.0, "Wx": 379.0,  "ix": 9.41},
    "325x8":   {"D": 325, "t": 8.0, "A": 79.67, "m": 62.54, "Ix": 9998.0, "Wx": 615.0,  "ix": 11.20},
    "426x9":   {"D": 426, "t": 9.0, "A": 117.9, "m": 92.55, "Ix": 25660.0,"Wx": 1205.0, "ix": 14.75},
}

# GOST 30245-2003 bent welded square & rectangular hollow sections (profile pipes):
_BOX_GOST_30245: dict[str, dict[str, float]] = {
    "40x40x3":   {"h": 40,  "b": 40,  "t": 3, "A": 4.30,  "m": 3.38,  "Ix": 9.78,   "Wx": 4.89,   "Iy": 9.78,   "Wy": 4.89},
    "50x50x3":   {"h": 50,  "b": 50,  "t": 3, "A": 5.50,  "m": 4.32,  "Ix": 19.9,   "Wx": 7.98,   "Iy": 19.9,   "Wy": 7.98},
    "60x60x4":   {"h": 60,  "b": 60,  "t": 4, "A": 8.61,  "m": 6.76,  "Ix": 44.3,   "Wx": 14.8,   "Iy": 44.3,   "Wy": 14.8},
    "80x80x4":   {"h": 80,  "b": 80,  "t": 4, "A": 11.81, "m": 9.27,  "Ix": 112.0,  "Wx": 28.0,   "Iy": 112.0,  "Wy": 28.0},
    "100x100x4": {"h": 100, "b": 100, "t": 4, "A": 15.01, "m": 11.78, "Ix": 227.0,  "Wx": 45.4,   "Iy": 227.0,  "Wy": 45.4},
    "100x100x5": {"h": 100, "b": 100, "t": 5, "A": 18.46, "m": 14.49, "Ix": 274.0,  "Wx": 54.8,   "Iy": 274.0,  "Wy": 54.8},
    "120x120x5": {"h": 120, "b": 120, "t": 5, "A": 22.46, "m": 17.63, "Ix": 489.0,  "Wx": 81.5,   "Iy": 489.0,  "Wy": 81.5},
    "140x140x6": {"h": 140, "b": 140, "t": 6, "A": 31.26, "m": 24.54, "Ix": 923.0,  "Wx": 132.0,  "Iy": 923.0,  "Wy": 132.0},
    "160x160x6": {"h": 160, "b": 160, "t": 6, "A": 36.06, "m": 28.31, "Ix": 1413.0, "Wx": 177.0,  "Iy": 1413.0, "Wy": 177.0},
    "100x60x4":  {"h": 100, "b": 60,  "t": 4, "A": 11.81, "m": 9.27,  "Ix": 154.0,  "Wx": 30.8,   "Iy": 69.3,   "Wy": 23.1},
    "120x80x5":  {"h": 120, "b": 80,  "t": 5, "A": 18.46, "m": 14.49, "Ix": 359.0,  "Wx": 59.8,   "Iy": 188.0,  "Wy": 47.0},
    "160x120x6": {"h": 160, "b": 120, "t": 6, "A": 31.26, "m": 24.54, "Ix": 1129.0, "Wx": 141.0,  "Iy": 715.0,  "Wy": 119.0},
}

# GOST 8278-83 cold-formed equal-flange steel channels:
_BENT_CHANNEL_GOST_8278: dict[str, dict[str, float]] = {
    "60x32x2.5": {"h": 60,  "b": 32, "t": 2.5, "A": 2.86, "m": 2.24, "Ix": 15.1,  "Wx": 5.03,  "Iy": 2.82,  "Wy": 1.24},
    "80x40x3":   {"h": 80,  "b": 40, "t": 3.0, "A": 4.46, "m": 3.50, "Ix": 42.1,  "Wx": 10.5,  "Iy": 6.89,  "Wy": 2.43},
    "100x50x3":  {"h": 100, "b": 50, "t": 3.0, "A": 5.66, "m": 4.44, "Ix": 85.4,  "Wx": 17.1,  "Iy": 14.0,  "Wy": 3.94},
    "120x50x3":  {"h": 120, "b": 50, "t": 3.0, "A": 6.26, "m": 4.91, "Ix": 133.0, "Wx": 22.1,  "Iy": 15.0,  "Wy": 4.07},
    "140x60x4":  {"h": 140, "b": 60, "t": 4.0, "A": 9.81, "m": 7.70, "Ix": 284.0, "Wx": 40.6,  "Iy": 33.7,  "Wy": 7.65},
    "160x60x4":  {"h": 160, "b": 60, "t": 4.0, "A": 10.61,"m": 8.33, "Ix": 395.0, "Wx": 49.4,  "Iy": 35.6,  "Wy": 7.83},
    "180x70x5":  {"h": 180, "b": 70, "t": 5.0, "A": 14.96,"m": 11.74,"Ix": 704.0, "Wx": 78.2,  "Iy": 68.7,  "Wy": 13.4},
    "200x80x5":  {"h": 200, "b": 80, "t": 5.0, "A": 16.96,"m": 13.31,"Ix": 1002.0,"Wx": 100.2, "Iy": 104.0, "Wy": 17.8},
}

# GOST 7798-70 / ISO 4014 hex bolts (metric coarse thread):
# d (mm), p (mm), Ab (mm^2 gross), Abn (mm^2 net tensile stress area), S (mm wrench)
_BOLT_GOST_7798: dict[str, dict[str, float]] = {
    "M6":  {"d": 6,  "p": 1.0,  "Ab": 28.3,   "Abn": 20.1,  "S": 10},
    "M8":  {"d": 8,  "p": 1.25, "Ab": 50.3,   "Abn": 36.6,  "S": 13},
    "M10": {"d": 10, "p": 1.5,  "Ab": 78.5,   "Abn": 58.0,  "S": 16},
    "M12": {"d": 12, "p": 1.75, "Ab": 113.1,  "Abn": 84.3,  "S": 18},
    "M16": {"d": 16, "p": 2.0,  "Ab": 201.1,  "Abn": 157.0, "S": 24},
    "M20": {"d": 20, "p": 2.5,  "Ab": 314.2,  "Abn": 245.0, "S": 30},
    "M24": {"d": 24, "p": 3.0,  "Ab": 452.4,  "Abn": 353.0, "S": 36},
    "M27": {"d": 27, "p": 3.0,  "Ab": 572.6,  "Abn": 459.0, "S": 41},
    "M30": {"d": 30, "p": 3.5,  "Ab": 706.9,  "Abn": 561.0, "S": 46},
    "M36": {"d": 36, "p": 4.0,  "Ab": 1017.9, "Abn": 817.0, "S": 55},
}

# SP 16.13330.2017 Table G.5 bolt strength classes (MPa):
_BOLT_CLASS_SP16: dict[str, dict[str, float]] = {
    "4.8":  {"Rbun": 400,  "Rbt": 160, "Rbs": 160},
    "5.8":  {"Rbun": 500,  "Rbt": 200, "Rbs": 200},
    "8.8":  {"Rbun": 800,  "Rbt": 400, "Rbs": 320},
    "10.9": {"Rbun": 1000, "Rbt": 500, "Rbs": 400},
    "12.9": {"Rbun": 1200, "Rbt": 560, "Rbs": 450},
}

# SP 63.13330.2018 Concrete classes (MPa, kg/m^3, nu):
_CONCRETE_SP63: dict[str, dict[str, float]] = {
    "B15": {"Rb": 8.5,  "Rbt": 0.75, "Rbn": 11.0, "Eb": 24000, "rho": 2400, "nu": 0.20},
    "B20": {"Rb": 11.5, "Rbt": 0.90, "Rbn": 15.0, "Eb": 27500, "rho": 2400, "nu": 0.20},
    "B25": {"Rb": 14.5, "Rbt": 1.05, "Rbn": 18.5, "Eb": 30000, "rho": 2400, "nu": 0.20},
    "B30": {"Rb": 17.0, "Rbt": 1.15, "Rbn": 22.0, "Eb": 32500, "rho": 2400, "nu": 0.20},
    "B35": {"Rb": 19.5, "Rbt": 1.30, "Rbn": 25.5, "Eb": 34500, "rho": 2400, "nu": 0.20},
    "B40": {"Rb": 22.0, "Rbt": 1.40, "Rbn": 29.0, "Eb": 36000, "rho": 2400, "nu": 0.20},
    "B45": {"Rb": 25.0, "Rbt": 1.50, "Rbn": 32.0, "Eb": 37000, "rho": 2400, "nu": 0.20},
    "B50": {"Rb": 27.5, "Rbt": 1.60, "Rbn": 36.0, "Eb": 38000, "rho": 2400, "nu": 0.20},
    "B60": {"Rb": 33.0, "Rbt": 1.80, "Rbn": 43.0, "Eb": 39500, "rho": 2400, "nu": 0.20},
}

# SP 63.13330.2018 Rebar classes (MPa):
_REBAR_SP63: dict[str, dict[str, float]] = {
    "A240": {"Rs": 210, "Rsc": 210, "Rsn": 240, "Es": 200000},
    "A400": {"Rs": 350, "Rsc": 350, "Rsn": 400, "Es": 200000},
    "A500": {"Rs": 435, "Rsc": 400, "Rsn": 500, "Es": 200000},
    "A600": {"Rs": 520, "Rsc": 470, "Rsn": 600, "Es": 200000},
}

# SP 20.13330.2016 Snow (Sg, kPa) and Wind (w0, kPa) climatic districts:
_SNOW_SP20: dict[str, float] = {
    "I": 0.5, "II": 1.0, "III": 1.5, "IV": 2.0, "V": 2.5, "VI": 3.0, "VII": 3.5, "VIII": 4.0,
    "1": 0.5, "2": 1.0, "3": 1.5, "4": 2.0, "5": 2.5, "6": 3.0, "7": 3.5, "8": 4.0,
}
_WIND_SP20: dict[str, float] = {
    "Ia": 0.17, "I": 0.23, "II": 0.30, "III": 0.38, "IV": 0.48, "V": 0.60, "VI": 0.73, "VII": 0.85,
    "1a": 0.17, "1": 0.23, "2": 0.30, "3": 0.38, "4": 0.48, "5": 0.60, "6": 0.73, "7": 0.85,
}

# SP 16.13330.2017 Table D.1 buckling coefficient phi(lambda_bar) for curves a, b, c:
_SP16_PHI_LAM = [0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0]
_SP16_PHI_CURVES: dict[str, list[float]] = {
    "a": [0.996, 0.976, 0.955, 0.931, 0.903, 0.871, 0.834, 0.792, 0.745, 0.618, 0.494, 0.391, 0.311, 0.250, 0.204, 0.169, 0.142],
    "b": [0.985, 0.949, 0.910, 0.869, 0.824, 0.775, 0.722, 0.666, 0.609, 0.478, 0.376, 0.299, 0.240, 0.196, 0.162, 0.136, 0.115],
    "c": [0.967, 0.916, 0.863, 0.808, 0.751, 0.693, 0.635, 0.579, 0.525, 0.409, 0.323, 0.258, 0.210, 0.173, 0.144, 0.122, 0.104],
}

# Structural and machine-building steels (GOST 27772-2015 / GOST 380 / GOST 1050 / GOST 4543):
_STEEL_GOST: dict[str, dict[str, float]] = {
    "Ст3":   {"Ry": 230, "Ru": 370, "sigma_T": 245, "sigma_B": 370, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С235":  {"Ry": 230, "Ru": 360, "sigma_T": 235, "sigma_B": 360, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С245":  {"Ry": 240, "Ru": 370, "sigma_T": 245, "sigma_B": 370, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С255":  {"Ry": 245, "Ru": 380, "sigma_T": 255, "sigma_B": 380, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С345":  {"Ry": 325, "Ru": 460, "sigma_T": 345, "sigma_B": 490, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "С390":  {"Ry": 380, "Ru": 510, "sigma_T": 390, "sigma_B": 530, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "09Г2С": {"Ry": 325, "Ru": 470, "sigma_T": 345, "sigma_B": 490, "E": 206, "G": 79, "rho": 7850, "nu": 0.30},
    "20":    {"Ry": 245, "Ru": 410, "sigma_T": 245, "sigma_B": 410, "E": 206, "G": 80, "rho": 7850, "nu": 0.30},
    "35":    {"Ry": 315, "Ru": 530, "sigma_T": 315, "sigma_B": 530, "E": 206, "G": 80, "rho": 7850, "nu": 0.30},
    "45":        {"Ry": 355, "Ru": 600, "sigma_T": 355, "sigma_B": 600, "E": 210, "G": 81, "rho": 7850, "nu": 0.30},
    "40Х":       {"Ry": 785, "Ru": 980, "sigma_T": 785, "sigma_B": 980, "E": 212, "G": 81, "rho": 7850, "nu": 0.30},
    "30ХГСА":    {"Ry": 830, "Ru": 1080,"sigma_T": 830, "sigma_B": 1080,"E": 210, "G": 81, "rho": 7850, "nu": 0.30},
    "12Х18Н10Т": {"Ry": 200, "Ru": 510, "sigma_T": 200, "sigma_B": 510, "E": 198, "G": 77, "rho": 7900, "nu": 0.30},
}

# Aluminum alloys (GOST 4784-2019 / GOST 21631 / SP 128.13330):
_ALUMINUM_GOST: dict[str, dict[str, float]] = {
    "АД31": {"Ry": 150, "Ru": 205, "sigma_T": 150, "sigma_B": 205, "E": 70, "G": 26, "rho": 2710, "nu": 0.33},
    "АМг2": {"Ry": 100, "Ru": 195, "sigma_T": 100, "sigma_B": 195, "E": 71, "G": 27, "rho": 2680, "nu": 0.33},
    "АМг6": {"Ry": 155, "Ru": 315, "sigma_T": 155, "sigma_B": 315, "E": 71, "G": 27, "rho": 2640, "nu": 0.33},
    "Д16Т": {"Ry": 290, "Ru": 430, "sigma_T": 290, "sigma_B": 430, "E": 72, "G": 27, "rho": 2780, "nu": 0.33},
    "В95":  {"Ry": 440, "Ru": 530, "sigma_T": 440, "sigma_B": 530, "E": 72, "G": 27, "rho": 2850, "nu": 0.33},
}

_ALUMINUM_ALIASES: dict[str, str] = {
    "ad31": "АД31", "ад31": "АД31", "6063": "АД31",
    "amg2": "АМг2", "амг2": "АМг2", "5052": "АМг2",
    "amg6": "АМг6", "амг6": "АМг6",
    "d16t": "Д16Т", "д16т": "Д16Т", "d16": "Д16Т", "2024": "Д16Т",
    "v95": "В95", "в95": "В95", "7075": "В95",
}

# Latin aliases for steel grades
_STEEL_ALIASES: dict[str, str] = {
    "st3": "Ст3", "ct3": "Ст3", "ст3": "Ст3",
    "c235": "С235", "s235": "С235", "с235": "С235",
    "c245": "С245", "s245": "С245", "с245": "С245",
    "c255": "С255", "s255": "С255", "с255": "С255",
    "c345": "С345", "s345": "С345", "с345": "С345",
    "c390": "С390", "s390": "С390", "с390": "С390",
    "09g2s": "09Г2С", "09г2с": "09Г2С",
    "20": "20", "st20": "20", "ст20": "20",
    "35": "35", "st35": "35", "ст35": "35",
    "45": "45", "st45": "45", "ст45": "45",
    "40x": "40Х", "40kh": "40Х", "40х": "40Х",
    "30xgsa": "30ХГСА", "30khgsa": "30ХГСА", "30хгса": "30ХГСА",
    "12x18n10t": "12Х18Н10Т", "12kh18n10t": "12Х18Н10Т", "12х18н10т": "12Х18Н10Т", "aisi321": "12Х18Н10Т",
}

_PROP_UNITS: dict[str, str] = {
    "h": "mm",
    "b": "mm",
    "s": "mm",
    "t": "mm",
    "D": "mm",
    "d": "mm",
    "p": "mm",
    "S": "mm",
    "Ab": "mm**2",
    "Abn": "mm**2",
    "A": "cm**2",
    "m": "kg / m",
    "Ix": "cm**4",
    "Wx": "cm**3",
    "ix": "cm",
    "Iy": "cm**4",
    "Wy": "cm**3",
    "iy": "cm",
    "Ry": "MPa",
    "Ru": "MPa",
    "sigma_T": "MPa",
    "sigma_B": "MPa",
    "Rbun": "MPa",
    "Rbt": "MPa",
    "Rbs": "MPa",
    "Rb": "MPa",
    "Rbn": "MPa",
    "Eb": "MPa",
    "Rs": "MPa",
    "Rsc": "MPa",
    "Rsn": "MPa",
    "Es": "MPa",
    "E": "GPa",
    "G": "GPa",
    "rho": "kg / m**3",
    "nu": "",
}


def _norm_profile_key(profile: Any) -> str:
    if isinstance(profile, pint.Quantity):
        profile = profile.magnitude
    if isinstance(profile, float) and profile.is_integer():
        return str(int(profile))
    s = str(profile).strip().replace("×", "x").replace("х", "x").replace("Х", "x").replace(" ", "")
    return s


def _lookup_prop(table: dict[str, dict[str, float]], key: str, prop: str, catalog_name: str) -> Any:
    if key not in table:
        avail = ", ".join(table.keys())
        raise KeyError(f"{catalog_name}: profile '{key}' not found. Available: {avail}")
    row = table[key]
    prop_key = prop.strip()
    # Case-insensitive property match
    matched = None
    for k in row:
        if k.lower() == prop_key.lower():
            matched = k
            break
    if matched is None:
        raise KeyError(f"{catalog_name}['{key}']: unknown property '{prop}'. Available: {', '.join(row.keys())}")
    val = row[matched]
    u = _PROP_UNITS.get(matched, "")
    return get_ureg().Quantity(val, u) if u else float(val)


def _pick_by_wx(table: dict[str, dict[str, float]], w_req: Any, catalog_name: str) -> float:
    """Pick the smallest standard profile whose Wx >= w_req (unit-aware, returns numeric profile No)."""
    if isinstance(w_req, pint.Quantity):
        w_cm3 = float(w_req.to("cm**3").magnitude)
    else:
        w_cm3 = float(w_req)
    for key, row in table.items():
        if row["Wx"] >= w_cm3:
            return float(key)
    raise ValueError(f"{catalog_name}: required Wx={w_cm3:.1f} cm^3 exceeds largest standard profile")


def make_gost_builtins() -> dict[str, Any]:
    """Return GOST catalog functions ready to inject into the OpenMath engine."""

    def gost_ibeam(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_IBEAM_GOST_8239, _norm_profile_key(profile), str(prop), "GOST 8239-89 I-beam")

    def gost_pick_ibeam(w_req: Any) -> float:
        return _pick_by_wx(_IBEAM_GOST_8239, w_req, "GOST 8239-89 I-beam")

    def gost_channel(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_CHANNEL_GOST_8240, _norm_profile_key(profile), str(prop), "GOST 8240-97 Channel")

    def gost_pick_channel(w_req: Any) -> float:
        return _pick_by_wx(_CHANNEL_GOST_8240, w_req, "GOST 8240-97 Channel")

    def gost_angle(profile: Any, prop: str = "A") -> Any:
        return _lookup_prop(_ANGLE_GOST_8509, _norm_profile_key(profile), str(prop), "GOST 8509-93 Angle")

    def gost_steel(grade: Any, prop: str = "Ry") -> Any:
        raw = str(grade).strip()
        if isinstance(grade, float) and grade.is_integer():
            raw = str(int(grade))
        canonical = _STEEL_ALIASES.get(raw.lower(), raw)
        return _lookup_prop(_STEEL_GOST, canonical, str(prop), "GOST Steel")

    def gost_aluminum(grade: Any, prop: str = "Ry") -> Any:
        raw = str(grade).strip()
        canonical = _ALUMINUM_ALIASES.get(raw.lower(), raw)
        return _lookup_prop(_ALUMINUM_GOST, canonical, str(prop), "GOST 4784 Aluminum Alloy")

    def gost_pipe(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_PIPE_GOST_10704, _norm_profile_key(profile), str(prop), "GOST 10704-91 Pipe")

    def gost_box(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_BOX_GOST_30245, _norm_profile_key(profile), str(prop), "GOST 30245-2003 Profile Pipe")

    def gost_bent_channel(profile: Any, prop: str = "Wx") -> Any:
        return _lookup_prop(_BENT_CHANNEL_GOST_8278, _norm_profile_key(profile), str(prop), "GOST 8278-83 Bent Channel")

    def gost_bolt(size: Any, prop: str = "Abn") -> Any:
        raw = str(size).strip().upper().replace("М", "M")
        if not raw.startswith("M"):
            raw = f"M{raw}"
        return _lookup_prop(_BOLT_GOST_7798, raw, str(prop), "GOST 7798-70 Bolt")

    def gost_bolt_class(cls_name: Any, prop: str = "Rbt") -> Any:
        key = str(cls_name).strip()
        return _lookup_prop(_BOLT_CLASS_SP16, key, str(prop), "SP 16.13330 Bolt Class")

    def sp_phi(lambda_bar: Any, curve: str = "b") -> float:
        """SP 16.13330 Table D.1 buckling coefficient phi(lambda_bar) for curves a, b, c."""
        lb = float(lambda_bar.magnitude if isinstance(lambda_bar, pint.Quantity) else lambda_bar)
        c_key = str(curve).strip().lower()
        if c_key not in _SP16_PHI_CURVES:
            raise ValueError(f"SP 16 phi curve must be 'a', 'b', or 'c', got '{curve}'")
        ys = _SP16_PHI_CURVES[c_key]
        if lb <= _SP16_PHI_LAM[0]:
            return 1.0
        if lb >= _SP16_PHI_LAM[-1]:
            return float(ys[-1] * (_SP16_PHI_LAM[-1] / lb) ** 2)
        for i in range(len(_SP16_PHI_LAM) - 1):
            x0, x1 = _SP16_PHI_LAM[i], _SP16_PHI_LAM[i + 1]
            if x0 <= lb <= x1:
                t = (lb - x0) / (x1 - x0)
                return round(ys[i] + t * (ys[i + 1] - ys[i]), 4)
        return float(ys[-1])

    def sp_concrete(grade: Any, prop: str = "Rb") -> Any:
        raw = str(grade).strip().upper().replace("В", "B")
        return _lookup_prop(_CONCRETE_SP63, raw, str(prop), "SP 63.13330 Concrete")

    def sp_rebar(grade: Any, prop: str = "Rs") -> Any:
        raw = str(grade).strip().upper().replace("А", "A")
        return _lookup_prop(_REBAR_SP63, raw, str(prop), "SP 63.13330 Rebar")

    def sp_snow(region: Any) -> pint.Quantity:
        key = str(region).strip()
        if key not in _SNOW_SP20:
            raise KeyError(f"SP 20 snow district '{key}' not found (use I..VIII or 1..8)")
        return get_ureg().Quantity(_SNOW_SP20[key], "kPa")

    def sp_wind(region: Any) -> pint.Quantity:
        key = str(region).strip()
        if key not in _WIND_SP20:
            raise KeyError(f"SP 20 wind district '{key}' not found (use Ia, I..VII or 1a, 1..7)")
        return get_ureg().Quantity(_WIND_SP20[key], "kPa")

    def gost_list(kind: str = "ibeam") -> list[str]:
        k = str(kind).strip().lower()
        if k in ("ibeam", "двутавр"):
            return list(_IBEAM_GOST_8239.keys())
        if k in ("channel", "швеллер"):
            return list(_CHANNEL_GOST_8240.keys())
        if k in ("angle", "уголок"):
            return list(_ANGLE_GOST_8509.keys())
        if k in ("pipe", "труба"):
            return list(_PIPE_GOST_10704.keys())
        if k in ("box", "профиль_труба"):
            return list(_BOX_GOST_30245.keys())
        if k in ("bent_channel", "гнутый_швеллер"):
            return list(_BENT_CHANNEL_GOST_8278.keys())
        if k in ("bolt", "болт"):
            return list(_BOLT_GOST_7798.keys())
        if k in ("steel", "сталь"):
            return list(_STEEL_GOST.keys())
        if k in ("aluminum", "aluminium", "алюминий"):
            return list(_ALUMINUM_GOST.keys())
        if k in ("concrete", "бетон"):
            return list(_CONCRETE_SP63.keys())
        if k in ("rebar", "арматура"):
            return list(_REBAR_SP63.keys())
        if k in ("thread", "резьба"):
            from openmath.standards.machine_elements import _THREADS_FINE_GOST_8724, _THREADS_GOST_24705
            return list(_THREADS_GOST_24705.keys()) + list(_THREADS_FINE_GOST_8724.keys())
        raise ValueError(f"Unknown GOST catalog '{kind}'.")

    from openmath.plugins import get_plugin_builtins
    from openmath.standards import make_standards_builtins
    from openmath.standards.fits_and_batteries import iso286_fit

    builtins_map = {
        "gost_ibeam": gost_ibeam,
        "gost_pick_ibeam": gost_pick_ibeam,
        "gost_channel": gost_channel,
        "gost_pick_channel": gost_pick_channel,
        "gost_angle": gost_angle,
        "gost_pipe": gost_pipe,
        "gost_box": gost_box,
        "gost_bent_channel": gost_bent_channel,
        "gost_bolt": gost_bolt,
        "gost_bolt_class": gost_bolt_class,
        "gost_steel": gost_steel,
        "gost_aluminum": gost_aluminum,
        "gost_fit": iso286_fit,
        "gost_list": gost_list,
        "sp_phi": sp_phi,
        "sp_concrete": sp_concrete,
        "sp_rebar": sp_rebar,
        "sp_snow": sp_snow,
        "sp_wind": sp_wind,
        # Russian aliases
        "двутавр": gost_ibeam,
        "подбор_двутавра": gost_pick_ibeam,
        "швеллер": gost_channel,
        "подбор_швеллера": gost_pick_channel,
        "уголок": gost_angle,
        "труба": gost_pipe,
        "профиль_труба": gost_box,
        "гнутый_швеллер": gost_bent_channel,
        "болт": gost_bolt,
        "класс_болта": gost_bolt_class,
        "сталь": gost_steel,
        "алюминий": gost_aluminum,
        "посадка": iso286_fit,
        "бетон": sp_concrete,
        "арматура": sp_rebar,
    }
    builtins_map.update(make_standards_builtins())
    builtins_map.update(get_plugin_builtins())
    return builtins_map
