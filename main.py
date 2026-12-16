#!/usr/bin/env python3
"""Snowman on his first beach job: procedural 1024x1024 PNG, stdlib only.

Draws a proud, melting snowman ice-cream seller on a sunny beach using a
small scanline rasterizer (ellipses, polygons, thick strokes, gradients),
rendered at 2x supersampling and box-downscaled for anti-aliasing.
No external assets, no network, deterministic.
"""

import math
import os
import struct
import zlib

SIZE = 1024
SS = 2
W = SIZE * SS
H = SIZE * SS


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.px = bytearray(w * h * 3)

    def span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w - 1, int(x1))
        if x1 < x0:
            return
        row = y * self.w * 3
        self.px[row + x0 * 3: row + (x1 + 1) * 3] = bytes(color) * (x1 - x0 + 1)

    def rect(self, x0, y0, x1, y1, color):
        for y in range(int(y0), int(y1) + 1):
            self.span(y, x0, x1, color)

    def vgradient(self, y0, y1, top, bottom):
        y0, y1 = int(y0), int(y1)
        for y in range(y0, y1 + 1):
            t = (y - y0) / max(1, (y1 - y0))
            self.span(y, 0, self.w - 1, lerp(top, bottom, t))

    def ellipse(self, cx, cy, rx, ry, color):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry)
        for y in range(y0, y1 + 1):
            dy = (y - cy) / ry
            if abs(dy) > 1:
                continue
            dx = rx * math.sqrt(1 - dy * dy)
            self.span(y, cx - dx, cx + dx, color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def polygon(self, pts, color):
        pts = [(x * SS, y * SS) for x, y in pts]
        ys = [p[1] for p in pts]
        y0, y1 = int(min(ys)), int(max(ys))
        n = len(pts)
        for y in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x_a, y_a = pts[i]
                x_b, y_b = pts[(i + 1) % n]
                if (y_a <= y < y_b) or (y_b <= y < y_a):
                    xs.append(x_a + (y - y_a) * (x_b - x_a) / (y_b - y_a))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(y, xs[i], xs[i + 1], color)

    def thick_line(self, p0, p1, width, color):
        x0, y0 = p0
        x1, y1 = p1
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist / max(1.0, width * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, width / 2, color)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color):
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / max(1.0, width * 0.4)))
        prev = None
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
            if prev is not None:
                self.thick_line(prev, p, width, color)
            prev = p

    def pie(self, cx, cy, rx, ry, a0, a1, color):
        pts = [(cx, cy)]
        steps = max(6, int(abs(a1 - a0) * 24))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.polygon(pts, color)

    def rounded_rect(self, x0, y0, x1, y1, r, color):
        self.rect(x0 * SS, (y0 + r) * SS, x1 * SS, (y1 - r) * SS, color)
        self.rect((x0 + r) * SS, y0 * SS, (x1 - r) * SS, y1 * SS, color)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.circle(cx, cy, r, color)

    def thick_line_clipped(self, p0, p1, width, color, clip_pts):
        """Thick line stamped only where the stamp centre is inside clip_pts."""
        def inside(x, y):
            sign = None
            n = len(clip_pts)
            for i in range(n):
                ax, ay = clip_pts[i]
                bx, by = clip_pts[(i + 1) % n]
                cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
                if cross != 0:
                    s = cross > 0
                    if sign is None:
                        sign = s
                    elif s != sign:
                        return False
            return True

        x0, y0 = p0
        x1, y1 = p1
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist / max(1.0, width * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            if inside(x, y):
                self.circle(x, y, width / 2, color)

    def drip(self, cx, cy, w, length, color, tilt=0.0):
        """True teardrop: pointed narrow top, widening to a round bottom bulb.

        tilt (radians) leans the drop sideways around its top point, for
        sweat drops flying off the head.
        """
        def half_width(t):
            # Widest at t=0.68, then a semicircular bulb closing at the bottom.
            if t < 0.68:
                return (w / 2) * (t / 0.68) ** 0.62
            u = (t - 0.68) / 0.32
            return (w / 2) * math.sqrt(max(0.0, 1 - u * u))

        pts = []
        steps = 22
        for side in (-1, 1):
            rng = range(steps + 1) if side < 0 else range(steps, -1, -1)
            for i in rng:
                t = i / steps
                x = cx + side * half_width(t)
                y = cy + length * t
                if tilt:
                    dx, dy = x - cx, y - cy
                    x = cx + dx * math.cos(tilt) - dy * math.sin(tilt)
                    y = cy + dx * math.sin(tilt) + dy * math.cos(tilt)
                pts.append((x, y))
        self.polygon(pts, color)

    def melt_drip(self, cx, cy, w, length, color, tilt=0.0):
        """A hanging/falling melt drop with a small white highlight."""
        self.drip(cx, cy, w, length, color, tilt)
        # Highlight sits in the upper-left of the bulb, following any tilt.
        hx, hy = -w * 0.18, length * 0.62
        if tilt:
            hx, hy = (hx * math.cos(tilt) - hy * math.sin(tilt),
                      hx * math.sin(tilt) + hy * math.cos(tilt))
        self.ellipse(cx + hx, cy + hy, max(2.5, w * 0.13),
                     max(4.0, length * 0.11), WHITE)

    def rot_ellipse(self, cx, cy, rx, ry, ang, color):
        pts = []
        for i in range(40):
            a = i * 2 * math.pi / 40
            x, y = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + x * math.cos(ang) - y * math.sin(ang),
                        cy + x * math.sin(ang) + y * math.cos(ang)))
        self.polygon(pts, color)

    def rot_pie(self, cx, cy, rx, ry, a0, a1, ang, color):
        pts = [(cx, cy)]
        steps = max(8, int(abs(a1 - a0) * 28))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            x, y = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + x * math.cos(ang) - y * math.sin(ang),
                        cy + x * math.sin(ang) + y * math.cos(ang)))
        self.polygon(pts, color)

    def ellipse_band(self, cx, cy, rx, ry, irx, iry, idx, idy, a0, a1, color):
        """Crescent shading hugging an ellipse contour between two angles."""
        pts = []
        steps = 36
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        for i in range(steps, -1, -1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + idx + irx * math.cos(a),
                        cy + idy + iry * math.sin(a)))
        self.polygon(pts, color)


# Palette
SKY_TOP = (38, 150, 235)
SKY_BOT = (168, 226, 252)
SEA_TOP = (16, 160, 190)
SEA_BOT = (30, 205, 205)
SAND_TOP = (252, 214, 130)
SAND_BOT = (244, 172, 84)
SUN = (255, 205, 40)
SUN_CORE = (255, 228, 110)
WHITE = (255, 255, 255)
SNOW_SHADE = (216, 238, 252)
SNOW_OUT = (120, 175, 215)
INK = (38, 44, 66)
RED = (235, 64, 74)
RED_DARK = (198, 40, 56)
TEAL = (18, 168, 160)
TEAL_DARK = (12, 130, 128)
BROWN = (122, 78, 44)
BROWN_DARK = (92, 56, 30)
CARROT = (250, 126, 32)
CARROT_DARK = (222, 96, 20)
PINK = (255, 150, 178)
CHEEK = (255, 170, 170)
MINT = (140, 235, 190)
CREAM = (255, 240, 200)
WAFFLE = (224, 158, 84)
WAFFLE_DARK = (180, 112, 52)
MELT = (170, 220, 248)
MELT_LIGHT = (215, 242, 255)
MELT_DROP = (104, 190, 240)   # deeper blue so drops read against white snow
TEAL_LIGHT = (64, 196, 188)


def draw():
    c = Canvas(W, H)

    # --- Background: sky, sea, sand -------------------------------------
    c.vgradient(0, 545 * SS, SKY_TOP, SKY_BOT)
    c.vgradient(545 * SS, 685 * SS, SEA_TOP, SEA_BOT)
    c.vgradient(685 * SS, H - 1, SAND_TOP, SAND_BOT)

    # Sun with rays, top-left
    sx, sy = 148, 138
    for i in range(12):
        a = i * math.pi / 6 + 0.13
        inner, outer = 104, 142 if i % 2 == 0 else 126
        spread = 0.10
        c.polygon([
            (sx + inner * math.cos(a - spread), sy + inner * math.sin(a - spread)),
            (sx + outer * math.cos(a), sy + outer * math.sin(a)),
            (sx + inner * math.cos(a + spread), sy + inner * math.sin(a + spread)),
        ], SUN)
    c.circle(sx, sy, 96, SUN)
    c.circle(sx, sy, 80, SUN_CORE)

    # Clouds
    for cx, cy, s in ((700, 110, 1.0), (905, 205, 0.75), (430, 78, 0.65)):
        for dx, dy, r in ((-58, 8, 34), (-18, -12, 46), (30, -6, 40), (66, 10, 30)):
            c.circle(cx + dx * s, cy + dy * s, r * s, WHITE)
        c.ellipse(cx, cy + 16 * s, 92 * s, 26 * s, WHITE)

    # Seagulls: simple double arcs
    for gx, gy, s in ((585, 190, 1.0), (655, 240, 0.7), (300, 250, 0.8)):
        c.arc(gx - 20 * s, gy, 22 * s, 13 * s, math.pi * 1.05, math.pi * 1.95, 5, WHITE)
        c.arc(gx + 20 * s, gy, 22 * s, 13 * s, math.pi * 1.05, math.pi * 1.95, 5, WHITE)

    # Sea sparkle + foam line at shore
    for i in range(46):
        x = (i * 173) % 1000 + 12
        y = 560 + (i * 67) % 105
        c.ellipse(x, y, 16 + (i % 3) * 7, 3.5, (190, 245, 250))
    for i in range(9):
        c.ellipse(60 + i * 118, 688, 66, 12, WHITE)
    c.ellipse(512, 700, 540, 16, (255, 246, 220))

    # Sand speckles (deterministic)
    seed = 1234567
    for _ in range(420):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        x = seed % 1024
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        y = 715 + seed % 300
        c.ellipse(x, y, 3.2, 1.8, (226, 152, 72))

    # --- Ice-cream cart (right side, behind snowman's waving arm) -------
    cart_x = 852
    # soft shadow
    c.ellipse(cart_x, 918, 150, 24, (222, 148, 70))
    # umbrella pole
    c.thick_line((cart_x + 6, 470), (cart_x + 6, 760), 11, BROWN_DARK)
    # umbrella: alternating wedges, half dome
    ux, uy, urx, ury = cart_x + 6, 500, 154, 112
    for i in range(8):
        a0 = math.pi + i * math.pi / 8
        a1 = math.pi + (i + 1) * math.pi / 8
        c.pie(ux, uy, urx, ury, a0, a1, RED if i % 2 == 0 else WHITE)
    for i in range(9):  # scalloped rim
        a = math.pi + i * math.pi / 8
        c.circle(ux + urx * math.cos(a), uy + ury * math.sin(a), 13,
                 RED if i % 2 == 0 else WHITE)
    c.circle(ux, uy - ury - 8, 13, RED_DARK)
    # cart body
    c.rounded_rect(cart_x - 118, 668, cart_x + 118, 842, 26, WHITE)
    for i in range(5):  # red stripes on body
        x0 = cart_x - 118 + i * 48
        c.rect(x0 * SS, 700 * SS, (x0 + 24) * SS, 842 * SS, RED)
    c.rounded_rect(cart_x - 132, 640, cart_x + 132, 700, 22, TEAL)
    c.rounded_rect(cart_x - 132, 640, cart_x + 132, 664, 20, TEAL_DARK)
    # little cone icon on the cart front (no text)
    icx, icy = cart_x, 762
    c.polygon([(icx - 26, icy), (icx + 26, icy), (icx, icy + 58)], WAFFLE)
    c.circle(icx, icy - 16, 30, PINK)
    c.circle(icx, icy - 44, 10, RED)
    # wheels
    for wx in (cart_x - 78, cart_x + 78):
        c.circle(wx, 872, 38, INK)
        c.circle(wx, 872, 17, (200, 210, 225))
        c.circle(wx, 872, 6, INK)
    # tubs on top of cart
    for i, col in enumerate((PINK, MINT, CREAM)):
        tx = cart_x - 72 + i * 72
        c.rounded_rect(tx - 30, 606, tx + 30, 648, 10, (235, 240, 248))
        c.ellipse(tx, 608, 30, 13, col)

    # --- Snowman ---------------------------------------------------------
    mx = 452           # body centre x
    head_cy, head_r = 428, 168
    body_cy, body_rx, body_ry = 752, 212, 222

    # soft layered ground shadow, then a wide asymmetric melt puddle:
    # it spreads further to the right (the slumping side) with two thin
    # ripple ellipses so it reads as liquid, not a blue rug.
    c.ellipse(mx + 22, 968, 300, 38, (228, 160, 82))
    c.ellipse(mx + 16, 962, 262, 32, (216, 142, 66))
    c.ellipse(mx + 26, 952, 288, 44, MELT)
    c.ellipse(mx - 6, 942, 218, 31, MELT_LIGHT)
    c.arc(mx + 30, 950, 252, 36, math.pi * 0.08, math.pi * 0.92, 4, WHITE)
    c.arc(mx - 92, 944, 128, 20, math.pi * 0.10, math.pi * 0.90, 3.5, WHITE)
    c.ellipse(mx - 138, 936, 58, 9, WHITE)
    c.ellipse(mx + 176, 960, 46, 7, WHITE)
    c.circle(mx - 282, 958, 15, MELT)
    c.circle(mx + 322, 946, 12, MELT)

    # waving arm (viewer right) lifted up and to the LEFT, well clear of the
    # cart umbrella (which now starts near x=704): the twig fingers read
    # against plain sky. The shoulder sits a little low — that side sags.
    c.thick_line((mx + 146, 678), (mx + 204, 518), 21, BROWN)
    c.thick_line((mx + 204, 518), (mx + 188, 404), 17, BROWN)
    for fx, fy in ((mx + 138, 338), (mx + 186, 318), (mx + 234, 336),
                   (mx + 254, 384)):
        c.thick_line((mx + 188, 404), (fx, fy), 11, BROWN_DARK)
    # offering arm (viewer left) reaching toward viewer with the cone;
    # the gripping twig fingers are drawn over the cone later
    c.thick_line((mx - 158, 668), (mx - 252, 612), 21, BROWN)

    # body + head. Shading is a thin crescent hugging the right/bottom
    # contour (never a detached blob), and the base widens and flattens
    # as it sinks into the puddle.
    # slumped base first, so the body ellipse covers its top arc and only
    # the widened, flattened skirt peeks out at the sides into the puddle
    c.ellipse(mx + 14, 922, 204, 60, SNOW_OUT)
    c.ellipse(mx + 14, 917, 197, 56, WHITE)
    c.ellipse(mx, body_cy, body_rx + 7, body_ry + 7, SNOW_OUT)
    c.ellipse(mx, body_cy, body_rx, body_ry, WHITE)
    c.ellipse_band(mx, body_cy, body_rx - 2, body_ry - 2,
                   body_rx - 34, body_ry - 30, -16, -12,
                   -math.pi * 0.42, math.pi * 0.52, SNOW_SHADE)
    c.circle(mx, head_cy, head_r + 7, SNOW_OUT)
    c.circle(mx, head_cy, head_r, WHITE)
    # one side of the jaw sags slightly toward the neck (right, melt side)
    c.ellipse(mx + 80, head_cy + 122, 72, 44, WHITE)
    c.ellipse_band(mx, head_cy, head_r - 2, head_r - 2,
                   head_r - 30, head_r - 28, -14, -12,
                   -math.pi * 0.38, math.pi * 0.46, SNOW_SHADE)

    # Three unmistakable hanging melt drops, each elongated with a white
    # highlight, plus one separate drop already falling toward the puddle:
    #   1. off the left side of the head, against the sea;
    #   2. off the apron hem (drawn after the apron, below);
    #   3. off the chin (drawn with the face, below).
    c.melt_drip(mx - 160, head_cy + 44, 30, 96, MELT_DROP)
    # falling drop, detached, left of the body above the puddle
    c.melt_drip(mx - 246, 838, 24, 52, MELT_DROP)

    # apron (teal), tapered with a curved hem, pocket and neck strap
    c.polygon([(mx - 104, 648), (mx + 104, 648), (mx + 132, 884),
               (mx - 132, 884)], TEAL)
    c.ellipse(mx, 884, 132, 36, TEAL)
    c.thick_line((mx - 88, 656), (mx - 42, 566), 13, TEAL_DARK)
    c.thick_line((mx + 88, 656), (mx + 42, 566), 13, TEAL_DARK)
    # apron shading: darker fold down the right side, two soft vertical
    # fold lines, a light fold on the left, and a stitched hem line
    c.polygon([(mx + 62, 648), (mx + 104, 648), (mx + 132, 884),
               (mx + 84, 900)], TEAL_DARK)
    c.thick_line((mx - 66, 668), (mx - 84, 872), 5, TEAL_LIGHT)
    c.thick_line((mx - 30, 668), (mx - 38, 780), 5, TEAL_DARK)
    c.thick_line((mx + 40, 668), (mx + 52, 776), 5, TEAL_DARK)
    c.arc(mx, 884, 116, 30, math.pi * 0.12, math.pi * 0.88, 5, TEAL_DARK)
    c.rounded_rect(mx - 52, 782, mx + 52, 862, 16, WHITE)
    c.rect((mx - 52) * SS, 782 * SS, (mx + 52) * SS, 796 * SS, RED)
    # tiny cone badge on apron pocket
    c.polygon([(mx - 14, 828), (mx + 14, 828), (mx, 854)], WAFFLE)
    c.circle(mx, 820, 16, PINK)

    # melt drop hanging off the apron hem, stretching toward the puddle
    c.melt_drip(mx + 112, 892, 28, 66, MELT_DROP)

    # bow tie at the neck
    c.polygon([(mx, 588), (mx - 66, 556), (mx - 66, 620)], RED)
    c.polygon([(mx, 588), (mx + 66, 556), (mx + 66, 620)], RED)
    c.circle(mx, 588, 19, RED_DARK)

    # --- Face ------------------------------------------------------------
    # cheeks (the right one sits a touch lower — that side is slumping)
    c.ellipse(mx - 112, head_cy + 56, 32, 21, CHEEK)
    c.ellipse(mx + 116, head_cy + 66, 32, 21, CHEEK)
    # eyes: big and round, pupils glancing up-left toward the sun that is
    # melting him (mild panic behind the grin); right eye a shade lower
    for ex, ey in ((mx - 64, head_cy - 33), (mx + 64, head_cy - 27)):
        c.ellipse(ex, ey + 3, 34, 44, SNOW_SHADE)
        c.ellipse(ex, ey, 32, 42, WHITE)
        c.ellipse(ex - 11, ey - 14, 18, 26, INK)
        c.circle(ex - 18, ey - 27, 7, WHITE)
        c.circle(ex - 4, ey - 3, 3.5, WHITE)
    # eyebrows: left one hitched high, right one lower and flatter —
    # brave on one side, wilting on the other
    c.arc(mx - 66, head_cy - 80, 40, 26, math.pi * 1.10, math.pi * 1.90, 12, INK)
    c.arc(mx + 66, head_cy - 62, 40, 20, math.pi * 1.14, math.pi * 1.86, 12, INK)
    # drooping carrot nose: thick base, tip sagging well down-right as it
    # softens in the heat (slight bend along its length)
    c.polygon([(mx - 10, head_cy - 4), (mx + 56, head_cy + 26),
               (mx + 116, head_cy + 88), (mx + 50, head_cy + 62),
               (mx + 4, head_cy + 50)], CARROT)
    c.thick_line((mx + 28, head_cy + 10), (mx + 34, head_cy + 44), 7, CARROT_DARK)
    c.thick_line((mx + 64, head_cy + 34), (mx + 68, head_cy + 60), 6, CARROT_DARK)
    # wide brave grin, slightly asymmetric: the right corner is hitched up
    # a few degrees harder than the left — a smile being held in place.
    # Open dark mouth, tongue low, teeth strip following the same tilt.
    mouth_cy = head_cy + 82
    tilt = -0.125  # radians; right side up
    mouth_pts = []
    for i in range(25):
        a = math.pi * (0.03 + 0.94 * i / 24)
        x = mx - 8 + 80 * math.cos(a)
        y = mouth_cy + 58 * math.sin(a) + (x - (mx - 8)) * tilt
        mouth_pts.append((x, y))
    c.polygon([(mx - 88, mouth_cy + 10), (mx + 72, mouth_cy - 10)] + mouth_pts, INK)
    c.rot_ellipse(mx - 8, mouth_cy + 38, 44, 20, tilt, (255, 120, 140))
    c.polygon([(mx - 80, mouth_cy + 9), (mx + 64, mouth_cy - 9),
               (mx + 60, mouth_cy + 7), (mx - 74, mouth_cy + 25)], WHITE)
    c.rot_ellipse(mx - 8, mouth_cy + 2, 78, 9, tilt, WHITE)
    # one melt drop sliding down the forehead from under the cap brim
    c.melt_drip(mx - 134, head_cy - 112, 28, 72, MELT_DROP)
    # long melt drop hanging off the chin/jaw on the slumping side,
    # stretching down past the bow tie toward the apron
    c.melt_drip(mx + 96, head_cy + 126, 38, 98, MELT_DROP)
    # three sweat drops flying off his head, clearly teardrop-shaped and
    # leaning away from him: he is NOT fine, whatever the grin says
    c.melt_drip(mx - 196, head_cy - 132, 30, 54, (64, 168, 235), tilt=-0.55)
    c.melt_drip(mx - 226, head_cy - 58, 24, 44, (64, 168, 235), tilt=-0.75)
    c.melt_drip(mx + 214, head_cy - 172, 25, 46, (64, 168, 235), tilt=0.55)

    # employee visor cap, slid ~10 degrees down on the melting (right)
    # side, perched high so the eyebrows stay visible
    cap_cy = head_cy - head_r + 18
    cap_ang = math.radians(10)
    cap_cx = mx + 6

    def cap_pt(dx, dy):
        return (cap_cx + dx * math.cos(cap_ang) - dy * math.sin(cap_ang),
                cap_cy + 28 + dx * math.sin(cap_ang) + dy * math.cos(cap_ang))

    c.rot_pie(cap_cx, cap_cy + 28, 132, 92, math.pi * 1.02, math.pi * 1.98,
              cap_ang, RED)
    c.rot_ellipse(cap_cx, cap_cy + 34, 144, 26, cap_ang, RED_DARK)
    c.rot_ellipse(cap_cx, cap_cy + 26, 144, 23, cap_ang, RED)
    bx, by = cap_pt(0, -88)
    c.circle(bx, by, 16, WHITE)
    # tiny cone badge on the cap, tilted with it
    c.polygon([cap_pt(-16, -34), cap_pt(16, -34), cap_pt(0, -4)], WAFFLE)
    bx, by = cap_pt(0, -42)
    c.circle(bx, by, 17, PINK)

    # --- The big offered cone (foreground, viewer left) ------------------
    kx, ky = 168, 470          # scoop centre
    # waffle cone, crosshatch clipped inside the triangle
    cone_pts = [(kx - 78, ky + 66), (kx + 78, ky + 66), (kx, ky + 268)]
    c.polygon(cone_pts, WAFFLE)
    for i in range(-4, 5):
        c.thick_line_clipped((kx + i * 30 - 46, ky + 70),
                             (kx + i * 15 + 30, ky + 252), 7, WAFFLE_DARK,
                             cone_pts)
        c.thick_line_clipped((kx + i * 30 + 46, ky + 70),
                             (kx + i * 15 - 30, ky + 252), 7, WAFFLE_DARK,
                             cone_pts)
    c.ellipse(kx, ky + 66, 82, 20, WAFFLE_DARK)
    c.ellipse(kx, ky + 60, 82, 20, WAFFLE)
    # scoops: mint then strawberry, with drips over the rim
    c.circle(kx, ky + 6, 84, MINT)
    c.ellipse_band(kx, ky + 6, 82, 82, 66, 66, -10, -8,
                   -math.pi * 0.40, math.pi * 0.50, (104, 214, 166))
    c.ellipse(kx - 30, ky - 26, 40, 30, (190, 248, 215))
    c.drip(kx - 62, ky + 52, 30, 54, MINT)
    c.drip(kx + 48, ky + 56, 26, 44, MINT)
    c.circle(kx - 4, ky - 88, 72, PINK)
    c.ellipse_band(kx - 4, ky - 88, 70, 70, 56, 56, -10, -8,
                   -math.pi * 0.40, math.pi * 0.50, (242, 118, 158))
    c.ellipse(kx - 34, ky - 118, 34, 26, (255, 196, 214))
    c.drip(kx - 58, ky - 34, 28, 50, PINK)
    c.drip(kx + 40, ky - 30, 24, 40, PINK)
    # sprinkles
    sprinkle_cols = [(255, 90, 90), (255, 210, 60), (90, 200, 255),
                     (140, 230, 120), (255, 255, 255)]
    seed = 987654
    for i in range(26):
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        ang = (seed % 628) / 100.0
        seed = (seed * 1103515245 + 12345) % (2 ** 31)
        rad = 12 + seed % 48
        x = kx - 4 + rad * math.cos(ang)
        y = ky - 88 + rad * 0.9 * math.sin(ang)
        c.thick_line((x - 6, y - 3), (x + 6, y + 3), 6, sprinkle_cols[i % 5])
    # cherry on top
    c.thick_line((kx - 2, ky - 168), (kx + 22, ky - 196), 7, BROWN_DARK)
    c.circle(kx - 6, ky - 158, 25, RED)
    c.circle(kx - 15, ky - 167, 8, (255, 180, 190))
    # twig fingers wrapping across the front of the cone, holding it up
    grip = (kx + 52, ky + 128)
    c.thick_line((mx - 252, 612), grip, 17, BROWN)
    for fx, fy in ((kx - 34, ky + 168), (kx - 26, ky + 198),
                   (kx - 8, ky + 224)):
        c.thick_line(grip, (fx, fy), 12, BROWN_DARK)

    # beach ball + starfish, small foreground accents
    bx, by = 120, 918
    c.circle(bx, by, 56, WHITE)
    c.pie(bx, by, 56, 56, math.pi * 0.55, math.pi * 1.05, RED)
    c.pie(bx, by, 56, 56, math.pi * 1.55, math.pi * 2.05, TEAL)
    c.pie(bx, by, 56, 56, math.pi * -0.45, math.pi * 0.05, SUN)
    c.circle(bx, by, 12, WHITE)
    star = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        r = 34 if i % 2 == 0 else 15
        star.append((948 + r * math.cos(a), 962 + r * math.sin(a)))
    c.polygon(star, (250, 140, 80))
    c.circle(948, 962, 7, (255, 190, 130))

    return c


def downscale(canvas):
    """Box-average the 2x canvas down to 1024x1024 RGB bytes."""
    src = canvas.px
    out = bytearray(SIZE * SIZE * 3)
    row = W * 3
    for y in range(SIZE):
        s0 = (2 * y) * row
        s1 = s0 + row
        d = y * SIZE * 3
        for x in range(SIZE):
            i0 = s0 + x * 6
            i1 = s1 + x * 6
            o = d + x * 3
            out[o] = (src[i0] + src[i0 + 3] + src[i1] + src[i1 + 3]) >> 2
            out[o + 1] = (src[i0 + 1] + src[i0 + 4] + src[i1 + 1] + src[i1 + 4]) >> 2
            out[o + 2] = (src[i0 + 2] + src[i0 + 5] + src[i1 + 2] + src[i1 + 5]) >> 2
    return bytes(out)


def write_png(path, rgb, w, h):
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    canvas = draw()
    rgb = downscale(canvas)
    os.makedirs("/output", exist_ok=True)
    size = write_png("/output/entry.png", rgb, SIZE, SIZE)
    print(f"wrote /output/entry.png {SIZE}x{SIZE} {size} bytes")


if __name__ == "__main__":
    main()
