"""Models the furniture of the home map in Blender and writes it to furniture.glb. See README.md here.

Every model stands on the floor with the middle of its back at the origin, x along the back, and its front
towards -y (which three.js sees as +z). The material `main` takes the color that a map asks for.
"""
import math
import random
import sys

import bpy  # first, because it brings the other two
import bmesh
from mathutils import Matrix, Vector

OUT = sys.argv[-1]

# name: (color, roughness, metalness)
MATERIALS = {
    "main": ("#ffffff", 0.9, 0), "gloss": ("#ffffff", 0.45, 0), "wood": ("#9c7350", 0.6, 0), "darkwood": ("#5d4433", 0.6, 0), "white": ("#eef0f3", 0.35, 0),
    "linen": ("#e9e8e4", 0.95, 0), "stone": ("#d9d8d4", 0.35, 0), "steel": ("#b9bfc7", 0.3, 0.7), "dark": ("#23272e", 0.5, 0),
    "screen": ("#0b0e13", 0.12, 0.2), "water": ("#a9cfdc", 0.1, 0), "pot": ("#b3714f", 0.8, 0), "soil": ("#3a2c22", 1, 0),
    "book1": ("#8c4a45", 0.8, 0), "book2": ("#45617a", 0.8, 0), "book3": ("#c9b27c", 0.8, 0), "book4": ("#5f7a5b", 0.8, 0), "gold": ("#d9b45a", 0.35, 0.6),
}


def srgb(hex_color):
    parts = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]


def material(name):
    if found := bpy.data.materials.get(name):
        return found
    color, roughness, metal = MATERIALS[name]
    made = bpy.data.materials.new(name)
    made.use_nodes = True
    shader = made.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*srgb(color), 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metal
    return made


class Model:
    def __init__(self, name):
        self.name, self.parts = name, []

    def add(self, bm, kind, smooth=40):
        mesh = bpy.data.meshes.new(kind)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()
        part = bpy.data.objects.new(kind, mesh)
        bpy.context.collection.objects.link(part)
        mesh.materials.append(material(kind))
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.set_sharp_from_angle(angle=math.radians(smooth))
        self.parts.append(part)
        return part

    def box(self, x, y, z, kind, r=0.012, cuts=0, turn=0, steps=None):
        """x, y and z as (from, to). y counts from the back to the front, both positive."""
        size = [x[1] - x[0], y[1] - y[0], z[1] - z[0]]
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1)
        bmesh.ops.scale(bm, vec=size, verts=bm.verts)
        r = min(r, min(size) * 0.45)
        steps = steps or (2 if r > 0.014 else 1)  # small edges are seen from afar
        if r > 0.002:
            bmesh.ops.bevel(bm, geom=bm.edges[:], offset=r, segments=steps, profile=0.5, affect="EDGES")
        if cuts:
            bmesh.ops.subdivide_edges(bm, edges=[e for e in bm.edges if e.calc_length() > 0.25], cuts=cuts, use_grid_fill=True)
        if turn:
            bmesh.ops.rotate(bm, matrix=Matrix.Rotation(turn, 3, "X"), verts=bm.verts)
        bmesh.ops.translate(bm, vec=((x[0] + x[1]) / 2, -(y[0] + y[1]) / 2, (z[0] + z[1]) / 2), verts=bm.verts)
        return self.add(bm, kind)

    def cushion(self, x, y, z, kind, puff=0.35, turn=0, n=7):
        """A stuffed box: thick in the middle, thin and round at the edges."""
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=2)
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=n - 1, use_grid_fill=True)
        half = [(x[1] - x[0]) / 2, (y[1] - y[0]) / 2, (z[1] - z[0]) / 2]
        for v in bm.verts:
            a, b, c = v.co
            edge = max(abs(a), abs(b))
            c *= 1 - puff * edge ** 5
            # Round corners seen from above, and a soft rim
            pull = 1 - 0.05 * (abs(a) * abs(b)) ** 4 - 0.05 * abs(c) ** 4
            v.co = (a * pull * half[0], b * pull * half[1], c * half[2])
        if turn:
            bmesh.ops.rotate(bm, matrix=Matrix.Rotation(turn, 3, "X"), verts=bm.verts)
        bmesh.ops.translate(bm, vec=((x[0] + x[1]) / 2, -(y[0] + y[1]) / 2, (z[0] + z[1]) / 2), verts=bm.verts)
        return self.add(bm, kind, 80)

    def loft(self, at, rings, kind, n=24, smooth=50, close=True):
        """A skin over rings of (half width, half depth, how square, z): bowls, tubs, pots and tops."""
        bm = bmesh.new()
        loops = []
        for a, b, square, z in rings:
            loop = []
            for i in range(n):
                t = 2 * math.pi * i / n
                c, s = math.cos(t), math.sin(t)
                power = 2 / square
                loop.append(bm.verts.new((at[0] + a * math.copysign(abs(c) ** power, c), -at[1] + b * math.copysign(abs(s) ** power, s), z)))
            loops.append(loop)
        for low, high in zip(loops, loops[1:]):
            for i in range(n):
                bm.faces.new((low[i], low[(i + 1) % n], high[(i + 1) % n], high[i]))
        if close:
            bm.faces.new(loops[0])
            bm.faces.new(loops[-1])
        return self.add(bm, kind, smooth)

    def leg(self, x, y, h, kind, r=0.022, lean=(0, 0)):
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=r * 0.65, radius2=r, depth=h)
        for v in bm.verts:
            low = 0.5 - v.co.z / h
            v.co.x += lean[0] * low
            v.co.y -= lean[1] * low
        bmesh.ops.translate(bm, vec=(x, -y, h / 2), verts=bm.verts)
        return self.add(bm, kind)

    def finish(self):
        bpy.ops.object.select_all(action="DESELECT")
        for part in self.parts:
            part.select_set(True)
        bpy.context.view_layer.objects.active = self.parts[0]
        bpy.ops.object.join()
        done = bpy.context.view_layer.objects.active
        done.name = done.data.name = self.name
        done.data.color_attributes.new("Color", "BYTE_COLOR", "POINT")
        return done


def bed(name, w, pillows):
    m = Model(name)
    d, half = 2.05, w / 2
    m.box((-half, half), (0, 0.07), (0, 1.0), "darkwood", 0.02, cuts=2)
    m.cushion((-half + 0.05, half - 0.05), (0.06, 0.14), (0.42, 0.95), "main", 0.2)
    m.box((-half, half), (0.07, d), (0.1, 0.28), "darkwood", 0.015, cuts=2)
    for x in (-half + 0.08, half - 0.08):
        m.leg(x, d - 0.1, 0.12, "darkwood", 0.03)
        m.leg(x, 0.2, 0.12, "darkwood", 0.03)
    m.cushion((-half + 0.03, half - 0.03), (0.09, d - 0.03), (0.26, 0.52), "linen", 0.08, n=8)
    # A blanket that hangs over the sides in folds
    bm = bmesh.new()
    nx, ny, start, end = 24, 22, 0.72, d + 0.03
    drop, wide = 0.2, half + 0.012
    grid = []
    for j in range(ny + 1):
        v = j / ny
        row = []
        for i in range(nx + 1):
            u = (i / nx * 2 - 1) * (wide + drop)
            over = max(0, abs(u) - wide)
            y = start + (end - start) * min(1, v * 1.12)
            foot = max(0, v * 1.12 - 1) / 0.12 * drop
            fold = 0.012 * math.sin(y * 17 + (u > 0) * 1.3) * min(1, over / 0.08) + 0.012 * math.sin(u * 15) * min(1, foot / 0.08)
            x = math.copysign(min(abs(u), wide) + (fold if over else 0), u)
            z = 0.545 - over - foot + 0.006 * math.sin(u * 5 + y * 3) * (over == 0 and foot == 0)
            row.append(bm.verts.new((x, -(y + (fold if foot else 0)), max(0.2, z))))
        grid.append(row)
    for j in range(ny):
        for i in range(nx):
            bm.faces.new((grid[j][i], grid[j][i + 1], grid[j + 1][i + 1], grid[j + 1][i]))
    blanket = m.add(bm, "main", 80)
    thick = blanket.modifiers.new("thick", "SOLIDIFY")
    thick.thickness, thick.offset = 0.025, 1
    bpy.context.view_layer.objects.active = blanket
    bpy.ops.object.modifier_apply(modifier="thick")
    m.cushion((-half + 0.0, half - 0.0), (0.66, 0.86), (0.535, 0.6), "linen", 0.4)
    size = (w - 0.14) / pillows
    for i in range(pillows):
        x = -half + 0.07 + i * size
        m.cushion((x + 0.02, x + size - 0.02), (0.15, 0.58), (0.5, 0.68), "linen", 0.72, turn=0.22)
        if pillows > 1:
            m.cushion((x + 0.12, x + size - 0.12), (0.38, 0.66), (0.56, 0.72), "main", 0.72, turn=0.4)
    return m.finish()


def sofa(name, seats):
    m = Model(name)
    seat, arm, d = 0.68, 0.17, 0.92
    half = seats * seat / 2 + arm
    m.box((-half + 0.03, half - 0.03), (0.04, d - 0.04), (0.1, 0.32), "main", 0.03, cuts=2)
    m.cushion((-half + 0.02, half - 0.02), (0, 0.24), (0.12, 0.82), "main", 0.1, n=8)
    for side in (-1, 1):
        x = sorted((side * half, side * (half - arm)))
        m.cushion(x, (0.03, d - 0.01), (0.1, 0.62), "main", 0.12)
    for i in range(seats):
        x = -half + arm + i * seat
        m.cushion((x + 0.006, x + seat - 0.006), (0.2, d + 0.01), (0.3, 0.49), "main", 0.28)
        m.cushion((x + 0.012, x + seat - 0.012), (0.16, 0.4), (0.46, 0.88), "main", 0.22, turn=-0.16)
    for x in (-half + 0.08, half - 0.08):
        for y in (0.1, d - 0.1):
            m.leg(x, y, 0.12, "darkwood", 0.025)
    if seats > 1:
        m.cushion((half - arm - 0.42, half - arm - 0.02), (0.36, 0.54), (0.5, 0.86), "linen", 0.7, turn=-0.35)
    return m.finish()


def chair():
    m = Model("chair")
    m.cushion((-0.22, 0.22), (0.05, 0.47), (0.43, 0.5), "main", 0.3)
    for x in (-0.18, 0.18):
        m.leg(x, 0.42, 0.45, "wood", 0.02, (0.02 if x > 0 else -0.02, 0.03))
        m.leg(x, 0.09, 0.45, "wood", 0.02, (0.02 if x > 0 else -0.02, -0.04))
        m.box((x - 0.016, x + 0.016), (0.035, 0.065), (0.44, 0.88), "wood", 0.01, turn=-0.08)
    m.box((-0.2, 0.2), (0.022, 0.045), (0.7, 0.9), "wood", 0.012, turn=-0.08, cuts=1)
    m.box((-0.18, 0.18), (0.034, 0.054), (0.56, 0.61), "wood", 0.008, turn=-0.08)
    return m.finish()


def table():
    m = Model("table")
    m.box((-0.8, 0.8), (0, 0.9), (0.7, 0.74), "gloss", 0.012, cuts=3)
    m.box((-0.72, 0.72), (0.08, 0.82), (0.63, 0.7), "gloss", 0.008, cuts=1)
    for x in (-0.72, 0.72):
        for y in (0.09, 0.81):
            m.leg(x, y, 0.7, "gloss", 0.035, (0.03 if x > 0 else -0.03, 0.03 if y > 0.4 else -0.03))
    m.loft((0.05, 0.45), [(0.07, 0.07, 2, 0.74), (0.14, 0.14, 2, 0.79), (0.145, 0.145, 2, 0.8), (0.13, 0.13, 2, 0.79), (0.05, 0.05, 2, 0.752)], "white")
    return m.finish()


def round_table():
    m = Model("roundtable")
    m.loft((0, 0.55), [(0.53, 0.53, 2, 0.7), (0.55, 0.55, 2, 0.71), (0.55, 0.55, 2, 0.73), (0.54, 0.54, 2, 0.74), (0.3, 0.3, 2, 0.74)], "gloss", 48)
    m.loft((0, 0.55), [(0.3, 0.3, 2, 0), (0.3, 0.3, 2, 0.025), (0.08, 0.08, 2, 0.07), (0.045, 0.045, 2, 0.2), (0.05, 0.05, 2, 0.6), (0.14, 0.14, 2, 0.7)], "gloss", 28)
    m.loft((0, 0.55), [(0.06, 0.06, 2, 0.74), (0.08, 0.08, 2, 0.79), (0.05, 0.05, 2, 0.88), (0.055, 0.055, 2, 0.9), (0.045, 0.045, 2, 0.89)], "white", 20)
    return m.finish()


def desk():
    m = Model("desk")
    m.box((-0.75, 0.75), (0, 0.62), (0.7, 0.735), "gloss", 0.01, cuts=3)
    for x in (-0.7, 0.7):
        for y in (0.05, 0.57):
            m.box((x - 0.02, x + 0.02), (y - 0.02, y + 0.02), (0, 0.7), "dark", 0.006)
    m.box((0.3, 0.68), (0.06, 0.56), (0.42, 0.7), "gloss", 0.008)
    for z in (0.45, 0.58):
        m.box((0.32, 0.66), (0.555, 0.572), (z, z + 0.1), "gloss", 0.006)
        m.box((0.44, 0.54), (0.57, 0.585), (z + 0.045, z + 0.057), "steel", 0.003)
    m.loft((0, 0.17), [(0.12, 0.09, 3, 0.735), (0.12, 0.09, 3, 0.745)], "dark")
    m.box((-0.02, 0.02), (0.13, 0.15), (0.74, 0.95), "dark", 0.005)
    m.box((-0.36, 0.36), (0.15, 0.175), (0.84, 1.25), "dark", 0.008)
    m.box((-0.345, 0.345), (0.174, 0.178), (0.855, 1.235), "screen", 0.001)
    m.box((-0.22, 0.2), (0.36, 0.49), (0.735, 0.752), "dark", 0.006)
    m.loft((0.3, 0.43), [(0.03, 0.05, 2.4, 0.735), (0.03, 0.05, 2.4, 0.75), (0.02, 0.035, 2.2, 0.765)], "dark", 16)
    m.loft((-0.55, 0.2), [(0.035, 0.035, 2, 0.735), (0.04, 0.04, 2, 0.82), (0.036, 0.036, 2, 0.82), (0.03, 0.03, 2, 0.75)], "main", 18)
    return m.finish()


def tv():
    m = Model("tv")
    m.box((-0.8, 0.8), (0, 0.42), (0.08, 0.45), "gloss", 0.01, cuts=2)
    for i in range(3):
        x = -0.78 + i * 0.52
        m.box((x + 0.01, x + 0.51), (0.415, 0.434), (0.1, 0.43), "gloss", 0.006)
        m.box((x + 0.2, x + 0.32), (0.43, 0.445), (0.37, 0.385), "steel", 0.003)
    for x in (-0.7, 0.7):
        for y in (0.08, 0.34):
            m.leg(x, y, 0.1, "dark", 0.02)
    m.box((-0.2, 0.2), (0.12, 0.3), (0.45, 0.465), "dark", 0.006)
    m.box((-0.03, 0.03), (0.17, 0.2), (0.46, 0.55), "dark", 0.005)
    m.box((-0.68, 0.68), (0.17, 0.21), (0.52, 1.3), "dark", 0.01)
    m.box((-0.665, 0.665), (0.208, 0.213), (0.54, 1.285), "screen", 0.001)
    m.box((-0.36, 0.36), (0.3, 0.37), (0.45, 0.51), "dark", 0.012)
    return m.finish()


def cabinet():
    m = Model("cabinet")
    m.box((-0.4, 0.4), (0, 0.4), (0.07, 0.86), "gloss", 0.008, cuts=2)
    m.box((-0.41, 0.41), (0, 0.43), (0.86, 0.89), "gloss", 0.008, cuts=2)
    m.box((-0.37, 0.37), (0.02, 0.36), (0, 0.07), "dark", 0.004)
    for z in (0.09, 0.35, 0.61):
        m.box((-0.385, 0.385), (0.395, 0.418), (z, z + 0.245), "gloss", 0.006)
        m.box((-0.07, 0.07), (0.415, 0.435), (z + 0.17, z + 0.185), "steel", 0.004)
    return m.finish()


def shelf():
    m = Model("shelf")
    rand = random.Random(4)
    m.box((-0.4, 0.4), (0, 0.015), (0.02, 1.8), "gloss", 0.003, cuts=2)
    for x in (-0.4, 0.38):
        m.box((x, x + 0.02), (0, 0.33), (0, 1.8), "gloss", 0.004, cuts=2)
    levels = [0.05, 0.4, 0.75, 1.1, 1.45, 1.78]
    for z in levels:
        m.box((-0.385, 0.385), (0.01, 0.325), (z, z + 0.022), "gloss", 0.003, cuts=2)
    for z in levels[:-1]:
        x = -0.37
        end = rand.uniform(0.0, 0.34)
        while x < end:
            w, h, d = rand.uniform(0.022, 0.05), rand.uniform(0.2, 0.29), rand.uniform(0.18, 0.24)
            m.box((x, x + w - 0.002), (0.27 - d, 0.28), (z + 0.022, z + 0.022 + h), rand.choice(["book1", "book2", "book3", "book4", "white"]), 0)
            x += w
        if end < 0.2:
            m.loft((0.27, 0.18), [(0.05, 0.05, 2, z + 0.022), (0.07, 0.07, 2, z + 0.1), (0.035, 0.035, 2, z + 0.18), (0.04, 0.04, 2, z + 0.2)], rand.choice(["pot", "white", "book2"]), 16)
    return m.finish()


def kitchen(name):
    """Pieces 60 cm wide, put next to each other for a longer one."""
    m = Model(name)
    if name == "stove":
        m.box((-0.3, 0.3), (0, 0.6), (0.02, 0.9), "steel", 0.008, cuts=1)
        m.box((-0.3, 0.3), (0.0, 0.62), (0.9, 0.915), "dark", 0.005)
        m.box((-0.24, 0.24), (0.6, 0.615), (0.2, 0.66), "screen", 0.006)
        m.box((-0.22, 0.22), (0.63, 0.65), (0.69, 0.71), "steel", 0.008)
        for x in (-0.2, -0.1, 0, 0.1, 0.2):
            m.box((x - 0.018, x + 0.018), (0.6, 0.63), (0.79, 0.826), "dark", 0.012)
        for x, y, r in ((-0.15, 0.17, 0.075), (0.15, 0.17, 0.095), (-0.15, 0.45, 0.095), (0.15, 0.45, 0.075)):
            m.loft((x, y), [(r, r, 2, 0.915), (r, r, 2, 0.928), (r * 0.75, r * 0.75, 2, 0.928), (r * 0.72, r * 0.72, 2, 0.918)], "steel", 20)
        m.loft((0.15, 0.17), [(0.075, 0.075, 2, 0.93), (0.09, 0.09, 2, 1.03), (0.085, 0.085, 2, 1.03), (0.07, 0.07, 2, 0.95)], "main", 24)
        return m.finish()
    m.box((-0.3, 0.3), (0, 0.57), (0.1, 0.87 if name == "counter" else 0.73), "gloss", 0.004, cuts=1)
    if name == "sink":
        for x in (-0.3, 0.28):
            m.box((x, x + 0.02), (0, 0.57), (0.72, 0.87), "gloss", 0.002)
    m.box((-0.3, 0.3), (0, 0.5), (0, 0.1), "dark", 0.003)
    m.box((-0.292, 0.292), (0.567, 0.588), (0.12, 0.66 if name == "counter" else 0.85), "gloss", 0.005)
    m.box((-0.08, 0.08), (0.587, 0.605), (0.6, 0.613), "steel", 0.004)
    if name == "counter":
        m.box((-0.292, 0.292), (0.567, 0.588), (0.68, 0.85), "gloss", 0.005)
        m.box((-0.08, 0.08), (0.587, 0.605), (0.76, 0.773), "steel", 0.004)
        m.box((-0.3, 0.3), (0, 0.62), (0.87, 0.91), "stone", 0.004, cuts=2)
    else:
        for x, y in (((-0.3, 0.3), (0, 0.13)), ((-0.3, 0.3), (0.53, 0.62)), ((-0.3, -0.24), (0.12, 0.54)), ((0.24, 0.3), (0.12, 0.54))):
            m.box(x, y, (0.87, 0.91), "stone", 0.003)
        m.loft((0, 0.33), [(0.245, 0.205, 7, 0.905), (0.235, 0.195, 7, 0.76), (0.2, 0.16, 5, 0.745)], "steel", 32, close=False)
        m.loft((0, 0.33), [(0.21, 0.17, 5, 0.744), (0.21, 0.17, 5, 0.746)], "steel", 32)
        m.leg(0, 0.07, 0.01, "steel", 0.02)
        m.box((-0.012, 0.012), (0.055, 0.079), (0.9, 1.16), "steel", 0.01)
        m.box((-0.012, 0.012), (0.06, 0.25), (1.14, 1.164), "steel", 0.01)
        m.box((-0.01, 0.01), (0.23, 0.25), (1.09, 1.15), "steel", 0.008)
    return m.finish()


def fridge():
    m = Model("fridge")
    m.box((-0.35, 0.35), (0, 0.6), (0.02, 1.78), "steel", 0.012, cuts=2)
    m.box((-0.345, 0.345), (0.605, 0.665), (0.04, 0.62), "steel", 0.015, cuts=1)
    for x in ((-0.345, -0.003), (0.003, 0.345)):
        m.box(x, (0.605, 0.665), (0.635, 1.76), "steel", 0.015, cuts=2)
    for x in (-0.04, 0.04):
        m.box((x - 0.011, x + 0.011), (0.685, 0.71), (0.85, 1.5), "dark", 0.01)
    m.box((-0.25, 0.25), (0.685, 0.71), (0.55, 0.572), "dark", 0.01)
    return m.finish()


def washer():
    m = Model("washer")
    m.box((-0.3, 0.3), (0, 0.6), (0.01, 0.86), "white", 0.02, cuts=2)
    m.box((-0.28, 0.28), (0.595, 0.612), (0.74, 0.84), "steel", 0.006)
    ring = m.loft((0, 0), [(0.21, 0.21, 2, 0), (0.21, 0.21, 2, 0.03), (0.17, 0.17, 2, 0.04), (0.155, 0.155, 2, 0.02)], "steel", 32)
    glass = m.loft((0, 0), [(0.16, 0.16, 2, 0.01), (0.15, 0.15, 2, 0.03), (0.08, 0.08, 2, 0.045)], "screen", 32)
    for part in (ring, glass):
        part.data.transform(Matrix.Translation((0, -0.6, 0.42)) @ Matrix.Rotation(math.pi / 2, 4, "X"))
    m.box((-0.24, -0.08), (0.608, 0.618), (0.765, 0.815), "screen", 0.003)
    return m.finish()


def toilet():
    m = Model("toilet")
    m.box((-0.19, 0.19), (0, 0.18), (0.36, 0.76), "white", 0.03, steps=3)
    m.box((-0.2, 0.2), (-0.0, 0.19), (0.755, 0.785), "white", 0.012)
    m.loft((0, 0.4), [(0.11, 0.24, 2.6, 0), (0.105, 0.22, 2.5, 0.12), (0.16, 0.26, 2.3, 0.3), (0.185, 0.285, 2.3, 0.4), (0.18, 0.28, 2.3, 0.415), (0.125, 0.21, 2.2, 0.41), (0.1, 0.17, 2, 0.3)], "white", 32)
    m.loft((0, 0.4), [(0.105, 0.18, 2, 0.33), (0.1, 0.17, 2, 0.335)], "water", 28)
    seat = m.loft((0, 0.4), [(0.19, 0.29, 2.3, 0.415), (0.19, 0.29, 2.3, 0.435), (0.12, 0.2, 2.2, 0.435), (0.12, 0.2, 2.2, 0.415)], "white", 32, close=False)
    assert seat
    return m.finish()


def bath():
    m = Model("bath")
    m.loft((0, 0.37), [(0.84, 0.36, 9, 0), (0.85, 0.37, 9, 0.54), (0.85, 0.37, 9, 0.56), (0.76, 0.29, 5, 0.56), (0.74, 0.27, 4.5, 0.5), (0.68, 0.23, 4, 0.16), (0.6, 0.18, 3, 0.12)], "white", 64)
    m.loft((0, 0.37), [(0.725, 0.262, 4.4, 0.4), (0.72, 0.258, 4.4, 0.405)], "water", 48)
    m.box((-0.8, -0.77), (0.355, 0.385), (0.55, 0.68), "steel", 0.01)
    m.box((-0.8, -0.65), (0.355, 0.385), (0.66, 0.685), "steel", 0.01)
    return m.finish()


def shower():
    m = Model("shower")
    m.box((-0.45, 0.45), (0, 0.9), (0, 0.06), "white", 0.015, cuts=1)
    m.loft((0, 0.45), [(0.4, 0.4, 9, 0.061), (0.38, 0.38, 9, 0.05), (0.05, 0.05, 2, 0.045)], "stone", 40)
    m.loft((0, 0.45), [(0.04, 0.04, 2, 0.05), (0.04, 0.04, 2, 0.056)], "steel", 16)
    m.box((-0.012, 0.012), (0.03, 0.054), (0.8, 2.0), "steel", 0.01)
    m.box((-0.012, 0.012), (0.04, 0.36), (1.98, 2.0), "steel", 0.008)
    m.loft((0, 0.36), [(0.11, 0.11, 2, 1.95), (0.11, 0.11, 2, 1.965), (0.02, 0.02, 2, 1.98)], "steel", 24)
    return m.finish()


def plant():
    m = Model("plant")
    rand = random.Random(7)
    m.loft((0, 0.3), [(0.1, 0.1, 2, 0), (0.15, 0.15, 2, 0.27), (0.16, 0.16, 2, 0.3), (0.14, 0.14, 2, 0.3), (0.135, 0.135, 2, 0.26)], "pot", 24)
    m.loft((0, 0.3), [(0.137, 0.137, 2, 0.262), (0.1, 0.1, 2, 0.275)], "soil", 18)
    bm = bmesh.new()
    for i in range(26):
        way, reach, height = i * 2.4 + rand.uniform(-0.2, 0.2), rand.uniform(0.17, 0.29), rand.uniform(0.55, 1.12) * (1 - 0.25 * (i % 3 == 0))
        width = rand.uniform(0.05, 0.085)
        rows, count = [], 7
        for j in range(count + 1):
            t = j / count
            out, up = reach * t ** 1.6, 0.27 + (height - 0.27) * (1 - (1 - t) ** 1.7) - 0.14 * t ** 4
            w = 0.006 if t < 0.35 else width * math.sin(math.pi * min(1, (t - 0.35) / 0.65)) ** 0.7 + 0.002
            center = Vector((math.cos(way) * out, -0.3 + math.sin(way) * out, up))
            side = Vector((-math.sin(way), math.cos(way), 0)) * w
            rows.append([bm.verts.new(center - side + Vector((0, 0, w * 0.35))), bm.verts.new(center), bm.verts.new(center + side + Vector((0, 0, w * 0.35)))])
        for low, high in zip(rows, rows[1:]):
            for k in (0, 1):
                bm.faces.new((low[k], low[k + 1], high[k + 1], high[k]))
    leaves = m.add(bm, "main", 80)
    thick = leaves.modifiers.new("thick", "SOLIDIFY")
    thick.thickness = 0.004
    bpy.context.view_layer.objects.active = leaves
    bpy.ops.object.modifier_apply(modifier="thick")
    return m.finish()


def tree():
    m = Model("tree")
    rand = random.Random(3)
    m.loft((0, 0.45), [(0.14, 0.14, 2, 0), (0.17, 0.17, 2, 0.2), (0.155, 0.155, 2, 0.2)], "pot", 20)
    m.leg(0, 0.45, 1.6, "darkwood", 0.035)
    bm = bmesh.new()
    layers = 13
    for k in range(layers):
        t = k / (layers - 1)
        r, z, points = 0.44 * (1 - t) ** 0.9 + 0.035, 0.28 + 1.42 * t, max(7, round(17 * (1 - t) + 5))
        tip = bm.verts.new((0, -0.45, z + 0.24 - 0.07 * t))
        ring = []
        for i in range(points * 2):
            way = math.pi * i / points + k * 0.7
            far = r * (rand.uniform(0.9, 1.05) if i % 2 == 0 else rand.uniform(0.55, 0.68))
            ring.append(bm.verts.new((math.cos(way) * far, -0.45 + math.sin(way) * far, z - (0.05 if i % 2 == 0 else -0.03) + rand.uniform(-0.015, 0.015))))
        under = bm.verts.new((0, -0.45, z + 0.08))
        for i in range(len(ring)):
            bm.faces.new((tip, ring[i], ring[(i + 1) % len(ring)]))
            bm.faces.new((under, ring[(i + 1) % len(ring)], ring[i]))
        for i in range(0, len(ring), 5 if k % 2 else 7):
            if k < layers - 2:
                spot = ring[i].co
                m.loft((spot.x * 0.97, -(spot.y + 0.45) * 0.97 + 0.45), [(0.004, 0.004, 2, spot.z - 0.05), (0.024, 0.024, 2, spot.z - 0.03), (0.024, 0.024, 2, spot.z - 0.01), (0.004, 0.004, 2, spot.z + 0.01)], rand.choice(["gold", "book1", "white"]), 8)
    m.add(bm, "main", 25)
    m.loft((0, 0.45), [(0.005, 0.005, 2, 1.8), (0.05, 0.05, 2, 1.86), (0.005, 0.005, 2, 1.93)], "gold", 5)
    return m.finish()


def rug():
    m = Model("rug")
    m.box((-1, 1), (0, 1.4), (0, 0.012), "main", 0.005, cuts=3)
    m.box((-0.9, 0.9), (0.1, 1.3), (0.004, 0.014), "linen", 0.003, cuts=3)
    m.box((-0.87, 0.87), (0.13, 1.27), (0.006, 0.016), "main", 0.003, cuts=3)
    return m.finish()


def bake(models):
    """Stores how much each corner is shaded by its surroundings, floor included, in the color of its corners."""
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 96
    scene.world = bpy.data.worlds.new("world")
    scene.world.light_settings.distance = 0.6
    bpy.ops.mesh.primitive_plane_add(size=8, location=(0, 0, -0.002))
    floor = bpy.context.active_object
    for model in models:
        for other in models:
            other.hide_render = other is not model
        bpy.ops.object.select_all(action="DESELECT")
        model.select_set(True)
        bpy.context.view_layer.objects.active = model
        bpy.ops.object.bake(type="AO", target="VERTEX_COLORS")
    bpy.data.objects.remove(floor)
    for model in models:
        model.hide_render = False


bpy.ops.wm.read_factory_settings(use_empty=True)
models = [
    bed("bed1", 1.0, 1), bed("bed2", 1.6, 2), sofa("sofa1", 1), sofa("sofa2", 2), sofa("sofa3", 3), chair(), table(), round_table(), desk(), tv(), cabinet(), shelf(),
    kitchen("counter"), kitchen("sink"), kitchen("stove"), fridge(), washer(), toilet(), bath(), shower(), plant(), tree(), rug(),
]
bake(models)
for m in models:
    print(m.name, [round(d, 2) for d in m.dimensions], len(m.data.polygons))
bpy.ops.export_scene.gltf(filepath=OUT, export_format="GLB", export_yup=True, export_texcoords=False, export_vertex_color="ACTIVE", export_all_vertex_colors=False, export_animations=False, export_skins=False, export_morph=False)
if "--blend" in sys.argv:
    bpy.ops.wm.save_as_mainfile(filepath=OUT.replace(".glb", ".blend"))
