#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate pcwake icons (pure Python, no PIL)."""
import math
import os
import struct
import zlib

S = 1024


def lerp(a, b, t):
    return a + (b - a) * t


def render():
    buf = bytearray(S * S * 4)
    radius = 230.0
    cx = cy = S / 2.0
    ring_r = 188.0
    ring_w = 46.0
    bar_half = 23.0
    bar_top = 250.0
    bar_bot = 505.0
    # 1) rounded-square background with vertical gradient + soft glow
    for y in range(S):
        t = y / (S - 1)
        base_r = lerp(17, 3, t)
        base_g = lerp(27, 7, t)
        base_b = lerp(47, 19, t)
        row = y * S * 4
        for x in range(S):
            # rounded rect SDF
            qx = min(max(x, radius), S - radius)
            qy = min(max(y, radius), S - radius)
            dx = x - qx
            dy = y - qy
            if dx * dx + dy * dy > radius * radius:
                continue
            # glow from top-left
            gx = (x - 0.22 * S) / (0.78 * S)
            gy = (y - 0.12 * S) / (0.78 * S)
            gd = gx * gx + gy * gy
            glow = max(0.0, 1.0 - gd) ** 2 * 0.42
            r = base_r + 56 * glow
            g = base_g + 189 * glow
            b = base_b + 248 * glow
            # border near edge
            qx2 = min(max(x, radius + 3), S - radius - 3)
            qy2 = min(max(y, radius + 3), S - radius - 3)
            ddx = x - qx2
            ddy = y - qy2
            if ddx * ddx + ddy * ddy > (radius - 3) * (radius - 3):
                r = min(255, r + 26)
                g = min(255, g + 34)
                b = min(255, b + 44)
            i = row + x * 4
            buf[i] = int(max(0, min(255, r)))
            buf[i + 1] = int(max(0, min(255, g)))
            buf[i + 2] = int(max(0, min(255, b)))
            buf[i + 3] = 255

    def blend(i, r, g, b, a):
        ia = 1.0 - a
        buf[i] = int(buf[i] * ia + r * a)
        buf[i + 1] = int(buf[i + 1] * ia + g * a)
        buf[i + 2] = int(buf[i + 2] * ia + b * a)

    # 2) power symbol: ring with gap at top, then vertical bar
    for y in range(230, 760):
        for x in range(280, 745):
            dx = x - cx
            dy = y - cy
            d = math.hypot(dx, dy)
            # ring
            if abs(d - ring_r) <= ring_w:
                ang = math.degrees(math.atan2(dy, dx))  # -180..180, top = -90
                diff = abs(((ang + 90 + 180) % 360) - 180)
                if diff > 36:
                    # soft edge
                    edge = min(1.0, (ring_w - abs(d - ring_r)) / 3.0)
                    i = (y * S + x) * 4
                    blend(i, 226, 232, 240, 0.96 * edge)
            # vertical bar (rounded ends)
            if abs(dx) <= bar_half:
                yy = min(max(y, bar_top), bar_bot)
                db = math.hypot(dx, y - yy)
                if db <= bar_half:
                    edge = min(1.0, (bar_half - db) / 3.0)
                    i = (y * S + x) * 4
                    blend(i, 56, 189, 248, 0.98 * edge)
    return buf


def downsample(buf, factor):
    n = S // factor
    out = bytearray(n * n * 4)
    inv = 1.0 / (factor * factor)
    for y in range(n):
        for x in range(n):
            r = g = b = a = 0
            for yy in range(factor):
                base = ((y * factor + yy) * S + x * factor) * 4
                for xx in range(factor):
                    i = base + xx * 4
                    r += buf[i]
                    g += buf[i + 1]
                    b += buf[i + 2]
                    a += buf[i + 3]
            o = (y * n + x) * 4
            out[o] = int(r * inv)
            out[o + 1] = int(g * inv)
            out[o + 2] = int(b * inv)
            out[o + 3] = int(a * inv)
    return out, n


def write_png(path, pixels, n):
    raw = bytearray()
    for y in range(n):
        raw.append(0)
        raw.extend(pixels[y * n * 4:(y + 1) * n * 4])

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9))
    png += chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)
    print(path, n, len(png), "bytes")


def main():
    root = os.path.dirname(os.path.abspath(__file__))
    buf = render()
    for factor, name in ((4, "256"), (16, "64")):
        px, n = downsample(buf, factor)
        write_png(os.path.join(root, "src", "ICON_256.PNG" if name == "256" else "ICON.PNG"), px, n)
        write_png(os.path.join(root, "src", "app", "ui", "images", "icon_%s.png" % name), px, n)


if __name__ == "__main__":
    main()
