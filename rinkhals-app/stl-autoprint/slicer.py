#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Simple STL -> G-code slicer in pure Python (no dependencies).

0.2 mm layers, perimeters from triangle intersections with the layer
plane, linear infill alternating X/Y. For the Anycubic Kobra 3 V2
printer (Rinkhals), 255x255 bed, 0.4 nozzle, 1.75 filament.
"""
import math
import struct

BED_X = 255.0
BED_Y = 255.0


def parse_stl(path):
    """Returns a list of triangles: [((x,y,z),(x,y,z),(x,y,z)), ...]"""
    with open(path, 'rb') as f:
        data = f.read()
    tris = []
    if len(data) >= 84:
        count = struct.unpack('<I', data[80:84])[0]
        if 84 + count * 50 == len(data):
            off = 84
            for _ in range(count):
                v = struct.unpack('<12fH', data[off:off + 50])
                tris.append(((v[3], v[4], v[5]), (v[6], v[7], v[8]),
                             (v[9], v[10], v[11])))
                off += 50
            return tris
    # ASCII
    verts = []
    for line in data.decode('utf-8', 'ignore').splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[0] == 'vertex':
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))
            if len(verts) == 3:
                tris.append(tuple(verts))
                verts = []
    return tris


def _segments_at(tris, z):
    """Segments where triangles intersect the plane z."""
    segs = []
    for tri in tris:
        pts = []
        for i in range(3):
            a = tri[i]
            b = tri[(i + 1) % 3]
            if (a[2] - z) * (b[2] - z) < 0:
                t = (z - a[2]) / (b[2] - a[2])
                pts.append((a[0] + t * (b[0] - a[0]),
                            a[1] + t * (b[1] - a[1])))
        if len(pts) == 2:
            segs.append((pts[0], pts[1]))
    return segs


def _key(p):
    return (round(p[0], 2), round(p[1], 2))


def _chain_loops(segs):
    """Joins segments into loops (perimeters)."""
    from collections import defaultdict
    adj = defaultdict(list)
    for i, (a, b) in enumerate(segs):
        adj[_key(a)].append(i)
        adj[_key(b)].append(i)
    used = [False] * len(segs)
    loops = []
    for i, (a, b) in enumerate(segs):
        if used[i]:
            continue
        used[i] = True
        loop = [a, b]
        while _key(loop[-1]) != _key(loop[0]):
            nxt = None
            for j in adj[_key(loop[-1])]:
                if not used[j]:
                    nxt = j
                    break
            if nxt is None:
                break
            used[nxt] = True
            p, q = segs[nxt]
            loop.append(q if _key(p) == _key(loop[-1]) else p)
        if len(loop) > 2:
            loops.append(loop)
    return loops


def _infill_lines(segs, spacing, along_x):
    """Infill lines clipped to the inside of perimeters (intersection parity)."""
    if not segs:
        return []
    lines = []
    coords = [p[1] if along_x else p[0] for s in segs for p in s]
    lo, hi = min(coords), max(coords)
    pos = lo + spacing / 2.0
    while pos < hi:
        hits = []
        for a, b in segs:
            ca = a[1] if along_x else a[0]
            cb = b[1] if along_x else b[0]
            if (ca - pos) * (cb - pos) < 0:
                t = (pos - ca) / (cb - ca)
                hits.append(a[0] + t * (b[0] - a[0]) if along_x
                            else a[1] + t * (b[1] - a[1]))
        hits.sort()
        for i in range(0, len(hits) - 1, 2):
            if hits[i + 1] - hits[i] > 0.5:
                if along_x:
                    lines.append(((hits[i], pos), (hits[i + 1], pos)))
                else:
                    lines.append(((pos, hits[i]), (pos, hits[i + 1])))
        pos += spacing
    return lines


def slice_stl(path, settings):
    """Generates G-code (str) from an STL file according to the settings."""
    tris = parse_stl(path)
    if not tris:
        raise ValueError('Empty or invalid STL file')
    xs = [v[0] for t in tris for v in t]
    ys = [v[1] for t in tris for v in t]
    zs = [v[2] for t in tris for v in t]
    # center on the bed, put the base at z=0
    dx = BED_X / 2.0 - (min(xs) + max(xs)) / 2.0
    dy = BED_Y / 2.0 - (min(ys) + max(ys)) / 2.0
    dz = -min(zs)
    tris = [tuple((v[0] + dx, v[1] + dy, v[2] + dz) for v in t)
            for t in tris]
    height = max(zs) - min(zs)

    lh = float(settings.get('layer_height', 0.2))
    width = float(settings.get('line_width', 0.45))
    spacing = float(settings.get('infill_spacing', 2.5))
    bed_t = int(settings.get('bed_temp', 60))
    noz_t = int(settings.get('nozzle_temp', 210))
    slot = int(settings.get('ace_slot', 3))  # slot 1..4 -> T0..T3
    e_per_mm = lh * width / (math.pi * 0.875 ** 2)

    out = []
    out.append('; STL AutoPrint - simple Rinkhals slicer')
    out.append('; model: %s  height: %.2f mm' % (path.split('/')[-1], height))
    out.append('T%d' % (slot - 1))
    out.append('M140 S%d' % bed_t)
    out.append('M104 S%d' % noz_t)
    out.append('G28')
    out.append('M190 S%d' % bed_t)
    out.append('M109 S%d' % noz_t)
    out.append('G92 E0')
    out.append('M83 ; relative extrusion')
    # purge line
    out.append('G1 Z0.3 F600')
    out.append('G1 X10 Y10 F3000')
    out.append('G1 X60 Y10 E8 F1000')
    out.append('G1 X60 Y11 E1 F1000')
    out.append('G92 E0')

    layers = int(math.ceil(height / lh))
    total_e = 0.0
    cur = None

    def travel(p, z, retract=True):
        nonlocal cur
        if cur is not None and retract:
            d = math.hypot(p[0] - cur[0], p[1] - cur[1])
            if d > 2.0:
                out.append('G1 E-0.8 F1800')
                out.append('G1 Z%.3f F600' % (z + 0.4))
                out.append('G1 X%.3f Y%.3f F6000' % p)
                out.append('G1 Z%.3f F600' % z)
                out.append('G1 E0.8 F1800')
                cur = p
                return
        out.append('G1 X%.3f Y%.3f Z%.3f F6000' % (p[0], p[1], z))
        cur = p

    def extrude_to(p, speed):
        nonlocal cur, total_e
        d = math.hypot(p[0] - cur[0], p[1] - cur[1])
        e = d * e_per_mm
        total_e += e
        out.append('G1 X%.3f Y%.3f E%.5f F%d' % (p[0], p[1], e, speed))
        cur = p

    for layer in range(layers):
        z = lh * (layer + 1)
        zc = z - lh / 2.0
        segs = _segments_at(tris, zc)
        if not segs:
            continue
        out.append('; layer %d/%d Z=%.2f' % (layer + 1, layers, z))
        if layer == 1:
            out.append('M106 S255 ; fan')
        speed = 1200 if layer == 0 else 3000
        for loop in _chain_loops(segs):
            travel(loop[0], z)
            for p in loop[1:]:
                extrude_to(p, speed)
        for a, b in _infill_lines(segs, spacing, along_x=(layer % 2 == 0)):
            travel(a, z)
            extrude_to(b, speed)

    out.append('; end of print')
    out.append('M106 S0')
    out.append('M104 S0')
    out.append('M140 S0')
    out.append('G91')
    out.append('G1 Z10 F600')
    out.append('G90')
    out.append('G1 X10 Y240 F3000')
    out.append('M84')
    end_gcode = (settings.get('end_gcode') or '').strip()
    if end_gcode:
        out.append('; end g-code from the STL AutoPrint settings')
        out.append(end_gcode)
    return '\n'.join(out) + '\n', layers, total_e
