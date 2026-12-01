"""
Tríada de Anticitera — generador procedural para Blender 5.x
Athena (CAO) · Eloy López (COO) · Arquímedes (CEA)

Uso (headless):
  blender -b -P triada_build.py -- <salida.blend> <render.png> [CYCLES|EEVEE] [muestras] [all|heads]

Estilo: figura estilizada tipo "designer toy" con mallas continuas
(modificador Skin + Subdivision), cabezas esculpidas por código y
pelo/barba como capas. Todo queda editable: cada personaje cuelga de un
Empty (mover/rotar en bloque) y los cuerpos siguen siendo esqueletos Skin
(mover un vértice = cambiar la proporción).
"""
import bpy, bmesh, math, sys
from mathutils import Vector, Euler
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT_BLEND = argv[0] if len(argv) > 0 else None
OUT_PNG = argv[1] if len(argv) > 1 else None
ENGINE = argv[2] if len(argv) > 2 else "CYCLES"
SAMPLES = int(argv[3]) if len(argv) > 3 else 96
FRAMING = argv[4] if len(argv) > 4 else "all"

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# --------------------------------------------------------------------------
# Materiales
# --------------------------------------------------------------------------
def make_mat(name, color, rough=0.5, sss=0.0, metal=0.0, coat=0.0, sheen=0.0,
             tex=None, scale=200.0, bump=0.0, color2=None, ramp=(0.35, 0.65),
             wave_dir='X'):
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    b = N.get("Principled BSDF")

    def si(k, v):
        if k in b.inputs:
            b.inputs[k].default_value = v

    si("Base Color", (*color, 1))
    si("Roughness", rough)
    si("Metallic", metal)
    if sss:
        si("Subsurface Weight", sss)
        si("Subsurface Radius", (1.0, 0.4, 0.25))
        si("Subsurface Scale", 0.006)
    if coat:
        si("Coat Weight", coat)
    if sheen:
        si("Sheen Weight", sheen)
    if tex:
        tc = N.new("ShaderNodeTexCoord")
        if tex == "wave":
            t = N.new("ShaderNodeTexWave")
            t.wave_type = 'BANDS'
            t.bands_direction = wave_dir
            t.inputs["Distortion"].default_value = 3.0
            t.inputs["Detail"].default_value = 4.0
        else:
            t = N.new("ShaderNodeTexNoise")
            t.inputs["Detail"].default_value = 10.0
        t.inputs["Scale"].default_value = scale
        L.new(tc.outputs["Object"], t.inputs["Vector"])
        if color2 is not None:
            cr = N.new("ShaderNodeValToRGB")
            cr.color_ramp.elements[0].position = ramp[0]
            cr.color_ramp.elements[0].color = (*color, 1)
            cr.color_ramp.elements[1].position = ramp[1]
            cr.color_ramp.elements[1].color = (*color2, 1)
            L.new(t.outputs["Fac"], cr.inputs["Fac"])
            L.new(cr.outputs["Color"], b.inputs["Base Color"])
        if bump:
            bp = N.new("ShaderNodeBump")
            bp.inputs["Strength"].default_value = bump
            bp.inputs["Distance"].default_value = 1.0 / scale
            L.new(t.outputs["Fac"], bp.inputs["Height"])
            L.new(bp.outputs["Normal"], b.inputs["Normal"])
    return m


# --------------------------------------------------------------------------
# Utilidades de geometría
# --------------------------------------------------------------------------
def new_obj(name, me, coll, mat=None, parent=None, smooth=True):
    if smooth:
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    if mat:
        ob.data.materials.append(mat)
    if parent:
        ob.parent = parent
    return ob


def add_subsurf(ob, lv=2):
    s = ob.modifiers.new("Subdivision", 'SUBSURF')
    s.levels = lv
    s.render_levels = lv
    return s


def skin(name, pts, edges, radii, coll, mat, parent, root=0, lv=2):
    me = bpy.data.meshes.new(name)
    me.from_pydata([Vector(p) for p in pts], edges, [])
    ob = new_obj(name, me, coll, mat, parent, smooth=False)
    m = ob.modifiers.new("Skin", 'SKIN')
    m.use_smooth_shade = True
    m.branch_smoothing = 0.5
    sv = me.skin_vertices[0].data
    for i, r in enumerate(radii):
        sv[i].radius = (r, r) if isinstance(r, (int, float)) else r
        sv[i].use_root = (i == root)
    add_subsurf(ob, lv)
    return ob


def blob(name, loc, scale, coll, mat, parent, rot=(0, 0, 0), segs=(32, 20)):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs[0], v_segments=segs[1], radius=1.0)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = new_obj(name, me, coll, mat, parent)
    ob.location = loc
    ob.scale = scale
    ob.rotation_euler = rot
    return ob


def ring(name, loc, rx, ry, minor, coll, mat, parent, segs=48, ms=12, rot=(0, 0, 0)):
    v, f = [], []
    for i in range(segs):
        a = 2 * math.pi * i / segs
        for j in range(ms):
            bb = 2 * math.pi * j / ms
            o = minor * math.cos(bb)
            v.append(((rx + o) * math.cos(a), (ry + o) * math.sin(a), minor * math.sin(bb)))
    for i in range(segs):
        for j in range(ms):
            i2, j2 = (i + 1) % segs, (j + 1) % ms
            f.append((i * ms + j, i2 * ms + j, i2 * ms + j2, i * ms + j2))
    me = bpy.data.meshes.new(name)
    me.from_pydata(v, [], f)
    ob = new_obj(name, me, coll, mat, parent)
    ob.location = loc
    ob.rotation_euler = rot
    return ob


def cone(name, loc, r1, r2, depth, coll, mat, parent, segs=32, rot=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r1, radius2=r2, depth=depth)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = new_obj(name, me, coll, mat, parent)
    ob.location = loc
    ob.rotation_euler = rot
    return ob


def bvh_of(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    return BVHTree.FromObject(ob.evaluated_get(dg), dg)


def hit_front(bvh, x, z, off=0.0):
    loc, n, _, _ = bvh.ray_cast(Vector((x, -2.0, z)), Vector((0, 1, 0)))
    if loc is None:
        return None
    return loc + n * off


def projected_patch(name, bvh, fn, ns, nt, off, coll, mat, parent, thick=0.0, lv=1):
    """Malla proyectada sobre una superficie: fn(s,t)->(x,z), s,t en [0,1]."""
    verts, faces = [], []
    for j in range(nt + 1):
        for i in range(ns + 1):
            x, z = fn(i / ns, j / nt)
            p = hit_front(bvh, x, z, off)
            if p is None:
                p = Vector((x, -0.2, z))
            verts.append(p)
    for j in range(nt):
        for i in range(ns):
            a = j * (ns + 1) + i
            faces.append((a, a + 1, a + ns + 2, a + ns + 1))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    ob = new_obj(name, me, coll, mat, parent)
    if thick:
        s = ob.modifiers.new("Solidify", 'SOLIDIFY')
        s.thickness = thick
        s.offset = 1.0
    if lv:
        add_subsurf(ob, lv)
    return ob


# --------------------------------------------------------------------------
# Cabeza esculpida por código
# --------------------------------------------------------------------------
def head_shape(u, P):
    x, y, z = u
    w, d, h = P["w"], P["d"], P["h"]
    X, Y, Z = x * w, y * d, z * h
    if y > 0:                                   # occipital más lleno
        Y *= 1.0 + 0.07 * max(0.0, z + 0.2)
    if z < 0.15:                                # mandíbula: estrecha hacia el mentón
        t = min(1.0, (0.15 - z) / 1.15)
        X *= 1 - (1 - P["jaw"]) * t ** 1.3
        Y *= (1 - 0.50 * t) if y > 0 else (1 - 0.10 * t)
    if y < 0:                                   # cara algo más plana
        Y *= 0.94
        if -0.35 < z < 0.25 and abs(x) > 0.45:  # pómulos
            X *= 1.03
    if z > 0.55 and y < 0:                      # frente
        Y *= 0.98
    if z < -0.55 and y < 0:                     # mentón
        Y -= P["chin"] * ((-z - 0.55) / 0.45) * (-y)
    return Vector((X, Y, Z))


def shell(name, P, keep, pos, thick, coll, mat, parent, loc, segs=(128, 96), lv=2, axis=None, smooth_edge=12):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs[0], v_segments=segs[1], radius=1.0)
    if axis is not None:          # polo de la esfera alineado con la línea de pelo
        q = Vector((0, 0, 1)).rotation_difference(Vector(axis).normalized())
        for v in bm.verts:
            v.co = q @ v.co
    dead = [v for v in bm.verts if not keep(v.co.copy())]
    for v in bm.verts:
        v.co = pos(v.co.copy())
    bmesh.ops.delete(bm, geom=dead, context='VERTS')
    # suavizado del contorno cortado (elimina los escalones de la rejilla)
    bverts = [v for v in bm.verts if v.is_boundary]
    for _ in range(smooth_edge):
        new = {}
        for v in bverts:
            nb = [e.other_vert(v) for e in v.link_edges if e.is_boundary]
            if len(nb) == 2:
                new[v] = v.co * 0.4 + (nb[0].co + nb[1].co) * 0.3
        for v, c in new.items():
            v.co = c
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = new_obj(name, me, coll, mat, parent)
    ob.location = loc
    s = ob.modifiers.new("Solidify", 'SOLIDIFY')
    s.thickness = thick
    s.offset = -1.0
    s.use_even_offset = True
    add_subsurf(ob, lv)
    return ob


def outward(P, u, extra, scale=1.0):
    p = head_shape(u, P) * scale
    return p + p.normalized() * extra


def build_head(P, M, coll, parent, hc):
    """hc = centro de la cabeza (mundo). Devuelve el objeto cabeza."""
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=72, v_segments=48, radius=1.0)
    for v in bm.verts:
        v.co = head_shape(v.co.copy(), P)
    bvh = BVHTree.FromBMesh(bm)
    me = bpy.data.meshes.new(P["name"] + "_Cabeza")
    bm.to_mesh(me)
    bm.free()
    head = new_obj(P["name"] + "_Cabeza", me, coll, M.get("head", M["skin"]), parent)
    head.location = hc
    add_subsurf(head, 1)
    w, h = P["w"], P["h"]
    n = P["name"]

    def S(x, z, off=0.0):  # punto de superficie frontal (local)
        p = hit_front(bvh, x, z, off)
        return p if p is not None else Vector((x, -P["d"], z))

    def L(p):  # local -> mundo
        return Vector(hc) + Vector(p)

    # Ojos
    ex, ez, er = P["eye_x"], P["eye_z"], P["eye_r"]
    for sgn in (-1, 1):
        s = S(sgn * ex, ez)
        c = s + Vector((0, er * 0.55, 0))
        blob(f"{n}_Ojo{sgn:+d}", L(c), (er, er, er), coll, M["eye"], parent)
        blob(f"{n}_Iris{sgn:+d}", L(c + Vector((0, -er * 0.93, 0))),
             (er * 0.64, er * 0.18, er * 0.64), coll, M["iris"], parent)
        blob(f"{n}_Pupila{sgn:+d}", L(c + Vector((0, -er * 1.02, 0))),
             (er * 0.26, er * 0.1, er * 0.26), coll, M["pupil"], parent)
        # párpado superior: media esfera de piel que tapa la parte alta del ojo
        lid = blob(f"{n}_Parpado{sgn:+d}", L(c + Vector((0, -er * 0.05, er * 0.10))),
                   (er * 1.12, er * 1.10, er * 1.05), coll, M["skin"], parent,
                   rot=(math.radians(P.get("lid", 10)), 0, 0))
        bm = bmesh.new()
        bm.from_mesh(lid.data)
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < 0.05], context='VERTS')
        bm.to_mesh(lid.data)
        bm.free()
        lid.modifiers.new("Solidify", 'SOLIDIFY').thickness = 0.1
        # párpado inferior sutil
        lo = blob(f"{n}_ParpadoInf{sgn:+d}", L(c + Vector((0, -er * 0.02, -er * 0.05))),
                  (er * 1.08, er * 1.06, er * 1.02), coll, M["skin"], parent,
                  rot=(math.radians(25), 0, 0))
        bm = bmesh.new()
        bm.from_mesh(lo.data)
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z > -0.55], context='VERTS')
        bm.to_mesh(lo.data)
        bm.free()
        lo.modifiers.new("Solidify", 'SOLIDIFY').thickness = 0.1
        # ceja
        bx = [sgn * (ex - er * 1.1), sgn * ex, sgn * (ex + er * 1.25)]
        bz = [ez + er * 1.75, ez + er * 2.15 + P.get("arch", 0), ez + er * 1.75]
        pts = [L(S(bx[i], bz[i], 0.0012)) for i in range(3)]
        br = P["brow_r"]
        skin(f"{n}_Ceja{sgn:+d}", pts, [(0, 1), (1, 2)],
             [(br * 1.2, br * 0.55), (br, br * 0.5), (br * 0.5, br * 0.3)],
             coll, M["brow"], parent, lv=1)
        # oreja
        blob(f"{n}_Oreja{sgn:+d}", L((sgn * w * 0.97, 0.008, -0.012)),
             (0.007, 0.017, 0.027), coll, M["skin"], parent,
             rot=(0, sgn * math.radians(-12), sgn * math.radians(-18)))

    # Nariz (cadena Skin): puente -> punta -> base, con aletas
    nz = P["nose_z"]
    nl = P["nose_len"]
    nr = P["nose_r"]
    p0 = S(0, ez + 0.002, 0.000)
    p1 = S(0, nz + nl * 0.55, nl * 0.16)
    p2 = S(0, nz, nl * 0.36)
    p3 = S(0, nz - 0.008, nl * 0.12)
    pa = S(-nr * 1.35, nz - 0.005, nl * 0.05)
    pb = S(nr * 1.35, nz - 0.005, nl * 0.05)
    skin(f"{n}_Nariz", [L(p0), L(p1), L(p2), L(p3), L(pa), L(pb)],
         [(0, 1), (1, 2), (2, 3), (3, 4), (3, 5)],
         [nr * 0.55, nr * 0.7, nr, nr * 0.8, nr * 0.62, nr * 0.62],
         coll, M["skin"], parent)

    # Boca
    mz = P["mouth_z"]
    mw = P["mouth_w"]
    up = S(0, mz + 0.004, 0.0005)
    lo = S(0, mz - 0.005, 0.0005)
    blob(f"{n}_LabioSup", L(up), (mw, 0.005, 0.0030), coll, M["lip"], parent)
    blob(f"{n}_LabioInf", L(lo), (mw * 0.84, 0.0058, 0.0040), coll, M["lip"], parent)
    blob(f"{n}_Comisura", L(S(0, mz, 0.0)), (mw * 1.02, 0.004, 0.0012), coll, M["mouthline"], parent)
    return head


# --------------------------------------------------------------------------
# Peinados y barbas (predicados sobre la esfera unitaria)
# --------------------------------------------------------------------------
def hair_buzz(P, M, coll, parent, hc):
    def keep(u):
        line = -0.30 + 0.85 * max(0.0, -u.y) ** 1.6
        if abs(u.x) > 0.80 and u.y < 0.2:   # zona de la oreja/patilla
            line = max(line, -0.05)
        return u.z > line
    return shell(P["name"] + "_Pelo", P, keep, lambda u: outward(P, u, 0.0016),
                 0.0015, coll, M["hair"], parent, hc)


HAIR_AXIS = Vector((0, 0.417, 0.909))


def hair_swept(P, M, coll, parent, hc):
    c0 = P.get("hairline", 0.02)

    def side(u):  # patillas por delante de la oreja y sienes
        return abs(u.x) > 0.80 and -0.42 < u.y < 0.25 and u.z > -0.30

    def keep(u):
        d = u.dot(HAIR_AXIS)
        if -0.62 < u.y < -0.20 and abs(u.x) > 0.55 and 0.25 < u.z < 0.62:
            d -= 0.12                                    # entradas en las sienes
        return d > c0 or side(u)

    def pos(u):
        dd = min(1.0, max(0.0, (u.dot(HAIR_AXIS) - c0) / 0.30))
        sm = dd * dd * (3 - 2 * dd)
        front = max(0.0, -u.y) * max(0.0, u.z)          # tupé peinado hacia atrás
        lift = 0.0015 + sm * (0.006 + 0.005 * max(0.0, u.z) + 0.010 * front)
        return outward(P, u, lift)
    return shell(P["name"] + "_Pelo", P, keep, pos, 0.004, coll, M["hair"], parent, hc,
                 axis=HAIR_AXIS)


def hair_none(P, M, coll, parent, hc):
    return None


def hair_bob(P, M, coll, parent, hc):
    w, d, h = P["w"], P["d"], P["h"]

    def keep(u):
        if u.z < -0.62:
            return False
        if u.y < -0.30 and abs(u.x) < 0.66:
            fringe = 0.50 + 0.22 * u.x       # raya al lado: flequillo barrido
            return u.z > fringe
        return True

    def pos(u):
        if u.z >= 0.0:
            p = Vector((u.x * w * 1.17, u.y * d * 1.10, u.z * h * 1.10))
            p.z += 0.008 * u.z
            return p
        r = math.hypot(u.x, u.y) or 1e-6
        nx, ny = u.x / r, u.y / r
        t = -u.z / 0.62
        flare = 1.17 + 0.10 * t ** 1.5 - 0.06 * max(0.0, t - 0.85) / 0.15
        return Vector((nx * w * flare, ny * d * (1.10 + 0.05 * t),
                       u.z * h * 1.22))
    return shell(P["name"] + "_Pelo", P, keep, pos, 0.012, coll, M["hair"], parent, hc)


def mouth_hole(u, P, wx=0.27):
    mzu = P["mouth_z"] / P["h"]
    return abs(u.x) < wx and (mzu - 0.08) < u.z < (mzu + 0.075) and u.y < -0.4


def beard_full(P, M, coll, parent, hc):
    def keep(u):
        if mouth_hole(u, P):
            return False
        if u.y > 0.30:
            return False
        ax = abs(u.x)
        top = -0.44 + 0.36 * min(1.0, max(0.0, (ax - 0.45) / 0.40))   # línea de mejilla
        if ax > 0.82 and -0.30 < u.y < 0.25:
            top = 0.02                                                # patillas
        if ax < 0.34 and u.y < -0.5:
            top = (P["nose_z"] - 0.010) / P["h"]                      # bigote
        return u.z < top

    def pos(u):
        ex = 0.006 + 0.010 * max(0.0, -u.z - 0.3)
        p = outward(P, u, ex)
        if u.z < -0.55 and u.y < 0.1:
            k = (-u.z - 0.55) / 0.45
            p.z -= 0.030 * k
            p.y -= 0.010 * k
        return p
    return shell(P["name"] + "_Barba", P, keep, pos, 0.012, coll, M["beard"], parent, hc)


def beard_goatee(P, M, coll, parent, hc):
    mzu = P["mouth_z"] / P["h"]

    def keep(u):
        if u.y > -0.35 or mouth_hole(u, P, 0.25):
            return False
        nose = (P["nose_z"] - 0.012) / P["h"]
        if u.z > nose:
            return False
        if u.z > mzu + 0.075:              # bigote
            return abs(u.x) < 0.36
        if u.z > mzu - 0.08:               # laterales de la boca
            return abs(u.x) < 0.36
        return abs(u.x) < 0.40             # perilla en el mentón

    def pos(u):
        p = outward(P, u, 0.0035)
        if u.z < -0.6:
            p.z -= 0.006 * (-u.z - 0.6) / 0.4
        return p
    return shell(P["name"] + "_Barba", P, keep, pos, 0.004, coll, M["beard"], parent, hc)


# --------------------------------------------------------------------------
# Cuerpo
# --------------------------------------------------------------------------
def build_character(P, M, x_world):
    coll = bpy.data.collections.new(P["name"])
    scene.collection.children.link(coll)
    root = bpy.data.objects.new(P["name"], None)
    root.empty_display_type = 'PLAIN_AXES'
    root.empty_display_size = 0.3
    coll.objects.link(root)

    for key in ("w", "d", "h", "eye_x", "eye_z", "eye_r", "brow_r", "arch", "nose_z",
                "nose_len", "nose_r", "mouth_z", "mouth_w"):
        P[key] *= HEAD_SCALE
    k = P["H"] / 1.78
    lift = P.get("lift", 0.0)
    Z = lambda z: z * k + lift
    sx = P["shx"]
    n = P["name"]

    # --- Prenda superior (jersey / americana) ---
    hem = P.get("hem_z", 0.93)
    tp = [(0, 0, Z(hem)), (0, 0, Z(1.05)), (0, -0.006, Z(1.20)), (0, 0, Z(1.32)),
          (0, 0.012, Z(1.44)), (0, 0.012, Z(P.get("collar_z", 1.52)))]
    tr = [P["hem"], P["waist"], P["belly"], P["chest"], P["shoulder"], P["collar"]]
    te = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]
    for sgn in (-1, 1):
        i = len(tp)
        tp += [(sgn * sx, 0.012, Z(1.425)), (sgn * (sx + 0.04), 0.03, Z(1.15)),
               (sgn * (sx + 0.065), -0.005, Z(0.905))]
        tr += list(P["arm"])
        te += [(4, i), (i, i + 1), (i + 1, i + 2)]
    top = skin(n + "_" + P["top_name"], tp, te, tr, coll, M["top"], root)

    # Puños y bajo
    for sgn in (-1, 1):
        ring(f"{n}_Puno{sgn:+d}", (sgn * (sx + 0.065), -0.005, Z(0.912)),
             P["arm"][2] * 0.80, P["arm"][2] * 0.80, P.get("cuff", 0.010),
             coll, M["top"], root)

    # --- Pantalón ---
    lx = P["legx"]
    pp = [(0, 0, Z(1.00)), (0, 0, Z(0.89))]
    pr = [P["pwaist"], P["hip"]]
    pe = [(0, 1)]
    for sgn in (-1, 1):
        i = len(pp)
        pp += [(sgn * lx, 0.0, Z(0.82)), (sgn * lx * 1.03, -0.008, Z(0.50)),
               (sgn * lx * 1.0, 0.012, Z(0.075) - lift * 0.55)]
        pr += list(P["leg"])
        pe += [(1, i), (i, i + 1), (i + 1, i + 2)]
    skin(n + "_Pantalon", pp, pe, pr, coll, M["bottom"], root)

    # --- Calzado ---
    for sgn in (-1, 1):
        fx = sgn * lx * 1.05
        if P.get("heels"):
            sp = [(fx, 0.035, 0.115), (fx, -0.035, 0.060), (fx, -0.105, 0.020), (fx, -0.125, 0.016)]
            sr = [(0.032, 0.034), (0.034, 0.030), (0.026, 0.017), (0.012, 0.010)]
            skin(f"{n}_Zapato{sgn:+d}", sp, [(0, 1), (1, 2), (2, 3)], sr, coll, M["shoe"], root)
            cone(f"{n}_Tacon{sgn:+d}", (fx, 0.045, 0.040), 0.006, 0.013, 0.080, coll, M["shoe"], root)
        else:
            sp = [(fx, 0.045, 0.055), (fx, -0.05, 0.045), (fx, -0.145, 0.036)]
            sr = [(0.055, 0.058), (0.060, 0.050), (0.048, 0.036)]
            skin(f"{n}_Zapato{sgn:+d}", sp, [(0, 1), (1, 2)], sr, coll, M["shoe"], root)
            ring(f"{n}_Suela{sgn:+d}", (fx, -0.045, 0.012), 0.045, 0.105, 0.010,
                 coll, M["sole"], root)

    # --- Manos ---
    for sgn in (-1, 1):
        wx = sgn * (sx + 0.068)
        hp = [(wx, -0.006, Z(0.93)), (wx + sgn * 0.004, -0.008, Z(0.86)),
              (wx + sgn * 0.006, -0.010, Z(0.80)), (wx + sgn * 0.004, -0.012, Z(0.765)),
              (wx - sgn * 0.004, -0.040, Z(0.875)), (wx - sgn * 0.006, -0.050, Z(0.835))]
        hr = [P["hand"] * 0.75, (P["hand"] * 0.55, P["hand"]), (P["hand"] * 0.45, P["hand"] * 0.85),
              (P["hand"] * 0.35, P["hand"] * 0.6), P["hand"] * 0.38, P["hand"] * 0.30]
        skin(f"{n}_Mano{sgn:+d}", hp, [(0, 1), (1, 2), (2, 3), (1, 4), (4, 5)], hr,
             coll, M["skin"], root)

    # --- Cuello y cabeza ---
    hc = (0, -0.004, P["H"] + lift - P["h"])
    skin(n + "_Cuello", [(0, 0.012, Z(1.44)), (0, 0.006, hc[2] - P["h"] * 0.35)],
         [(0, 1)], [P["neck"], P["neck"] * 0.92], coll, M["skin"], root)
    build_head(P, M, coll, root, hc)
    P["hair_fn"](P, M, coll, root, hc)
    if P.get("beard_fn"):
        P["beard_fn"](P, M, coll, root, hc)

    # --- Extras por personaje ---
    for fn in P.get("extras", []):
        fn(P, M, coll, root, top, Z)

    root.location.x = x_world
    return root


# --------------------------------------------------------------------------
# Extras de vestuario
# --------------------------------------------------------------------------
def quarter_zip(P, M, coll, root, top, Z):
    n = P["name"]
    cz = Z(P.get("collar_z", 1.50))
    cone(n + "_CuelloAlto", (0, 0.010, cz + 0.010), P["neck"] * 1.32,
         P["neck"] * 1.22, 0.050, coll, M["top"], root)
    add_subsurf(bpy.data.objects[n + "_CuelloAlto"], 1)
    bvh = bvh_of(top)
    projected_patch(n + "_Cremallera", bvh,
                    lambda s, t: (-0.0035 + 0.007 * s, Z(1.33) + t * (Z(1.47) - Z(1.33))),
                    1, 10, 0.0015, coll, M["metal"], root, thick=0.002, lv=0)
    zc = hit_front(bvh, 0, Z(1.455), 0.008)
    cone(n + "_Cursor", zc, 0.004, 0.006, 0.022, coll, M["metal"], root)


def watch(P, M, coll, root, top, Z):
    sx = P["shx"]
    x = sx + 0.068
    ring(P["name"] + "_Correa", (x, -0.007, Z(0.935)), 0.030, 0.034, 0.0065,
         coll, M["strap"], root)
    blob(P["name"] + "_Esfera", (x + 0.028, -0.010, Z(0.935)), (0.006, 0.019, 0.019),
         coll, M["strap"], root)


def crew_neck(P, M, coll, root, top, Z):
    ring(P["name"] + "_CuelloRedondo", (0, 0.012, Z(1.505)),
         P["collar"][0] * 0.95, P["collar"][1] * 0.95, 0.011, coll, M["top"], root)
    for sgn in (-1, 1):
        pass


def hem_rib(P, M, coll, root, top, Z):
    ring(P["name"] + "_Bajo", (0, 0, Z(P.get("hem_z", 0.93)) + 0.01),
         P["hem"][0] * 0.86, P["hem"][1] * 0.86, 0.013, coll, M["top"], root)


def gear_pin(P, M, coll, root, top, Z):
    bvh = bvh_of(top)
    x = 0.11
    p = hit_front(bvh, x, Z(1.36), 0.003)
    teeth = 12
    v, f = [(0, 0, 0)], []
    for i in range(teeth * 2):
        a = 2 * math.pi * i / (teeth * 2)
        r = 0.011 if i % 2 == 0 else 0.0085
        v.append((r * math.cos(a), 0, r * math.sin(a)))
    for i in range(teeth * 2):
        f.append((0, 1 + i, 1 + (i + 1) % (teeth * 2)))
    me = bpy.data.meshes.new("Engranaje")
    me.from_pydata(v, [], f)
    ob = new_obj(P["name"] + "_Engranaje", me, coll, M["bronze"], root, smooth=False)
    ob.location = p
    sd = ob.modifiers.new("Solidify", 'SOLIDIFY')
    sd.thickness = 0.003


def blazer(P, M, coll, root, top, Z):
    n = P["name"]
    bvh = bvh_of(top)
    zb, zt, xt = Z(1.20), Z(1.43), 0.058
    # Interior (top oscuro) en V
    projected_patch(n + "_Interior", bvh,
                    lambda s, t: ((s - 0.5) * 2 * xt * (0.15 + 0.85 * t), zb + t * (zt - zb)),
                    6, 10, 0.0015, coll, M["inner"], root, lv=1)

    # Solapas
    def lapel(sgn):
        def fn(s, t):
            xi = sgn * (0.004 + (xt - 0.004) * t)
            z = zb + t * (zt - zb)
            if t < 0.72:
                wdt = 0.010 + 0.050 * (t / 0.72)
            elif t < 0.78:
                wdt = 0.022                      # muesca
            else:
                wdt = 0.030 - 0.012 * (t - 0.78) / 0.22
            return xi + sgn * wdt * s, z + wdt * s * 0.45
        return fn
    for sgn in (-1, 1):
        projected_patch(f"{n}_Solapa{sgn:+d}", bvh, lapel(sgn), 3, 14, 0.0035,
                        coll, M["lapel"], root, thick=0.003, lv=1)
        # bolsillo
        projected_patch(f"{n}_Bolsillo{sgn:+d}", bvh,
                        lambda s, t, sg=sgn: (sg * (0.055 + 0.075 * s), Z(0.985) + 0.006 * t),
                        4, 1, 0.003, coll, M["lapel"], root, thick=0.002, lv=0)
    # Botón
    b = hit_front(bvh, 0.0, zb - 0.012, 0.004)
    blob(n + "_Boton", b, (0.009, 0.004, 0.009), coll, M["inner"], root)
    # Insignia "A" en la solapa izquierda (lado +X)
    cu = bpy.data.curves.new(n + "_InsigniaA", 'FONT')
    cu.body = "A"
    cu.size = 0.026
    cu.extrude = 0.0012
    cu.align_x = 'CENTER'
    ob = bpy.data.objects.new(n + "_InsigniaA", cu)
    coll.objects.link(ob)
    ob.parent = root
    ob.data.materials.append(M["silver"])
    p = hit_front(bvh, 0.075, Z(1.335), 0.006)
    ob.location = p
    ob.rotation_euler = (math.radians(90), 0, math.radians(8))


# --------------------------------------------------------------------------
# Paletas
# --------------------------------------------------------------------------
def common(prefix, skin_c, iris_c, lip_c, hair_c, hair_c2, brow_c):
    return {
        "skin": make_mat(prefix + "Piel", skin_c, 0.48, sss=0.25, tex="noise", scale=900,
                         bump=0.06),
        "eye": make_mat(prefix + "Esclerotica", (0.88, 0.87, 0.84), 0.15),
        "iris": make_mat(prefix + "Iris", iris_c, 0.2, coat=0.6),
        "pupil": make_mat(prefix + "Pupila", (0.01, 0.01, 0.01), 0.1, coat=1.0),
        "lip": make_mat(prefix + "Labio", lip_c, 0.4, sss=0.2),
        "mouthline": make_mat(prefix + "Comisura", tuple(c * 0.35 for c in lip_c), 0.6),
        "hair": make_mat(prefix + "Pelo", hair_c, 0.45, tex="wave", scale=260, bump=0.35,
                         color2=hair_c2, wave_dir='X'),
        "brow": make_mat(prefix + "Ceja", brow_c, 0.7),
    }


SHARED = {
    "metal": make_mat("Metal", (0.62, 0.62, 0.62), 0.25, metal=1.0),
    "silver": make_mat("Plata", (0.85, 0.86, 0.88), 0.18, metal=1.0),
    "bronze": make_mat("Bronce", (0.62, 0.42, 0.18), 0.30, metal=1.0),
    "strap": make_mat("CorreaReloj", (0.03, 0.03, 0.035), 0.35, coat=0.5),
    "sole": make_mat("Suela", (0.06, 0.05, 0.045), 0.7),
}

jeans = dict(tex="wave", scale=900, bump=0.25, wave_dir='Z')

M_ATH = {**SHARED, **common("Athena_", (0.86, 0.66, 0.55), (0.30, 0.40, 0.33),
                            (0.62, 0.30, 0.30), (0.16, 0.075, 0.035), (0.30, 0.15, 0.07),
                            (0.12, 0.06, 0.03)),
         "top": make_mat("Athena_Americana", (0.035, 0.050, 0.11), 0.65, sheen=0.15,
                         tex="noise", scale=600, bump=0.08),
         "lapel": make_mat("Athena_Solapa", (0.030, 0.042, 0.095), 0.35, sheen=0.4),
         "inner": make_mat("Athena_TopInterior", (0.012, 0.014, 0.025), 0.6),
         "bottom": make_mat("Athena_Pantalon", (0.035, 0.050, 0.11), 0.55, sheen=0.2),
         "shoe": make_mat("Athena_Zapatos", (0.02, 0.025, 0.055), 0.12, coat=1.0)}

M_ELOY = {**SHARED, **common("Eloy_", (0.78, 0.55, 0.42), (0.16, 0.08, 0.035),
                             (0.58, 0.33, 0.28), (0.08, 0.065, 0.055), (0.55, 0.42, 0.34),
                             (0.07, 0.05, 0.04)),
          "beard": make_mat("Eloy_Perilla", (0.10, 0.085, 0.075), 0.8, tex="noise", scale=500,
                            color2=(0.40, 0.36, 0.33), ramp=(0.30, 0.75), bump=0.2),
          "top": make_mat("Eloy_Jersey", (0.70, 0.60, 0.47), 0.85, sheen=0.5,
                          tex="noise", scale=700, bump=0.35),
          "bottom": make_mat("Eloy_Vaquero", (0.07, 0.11, 0.20), 0.75, **jeans),
          "shoe": make_mat("Eloy_Zapatos", (0.24, 0.12, 0.05), 0.35, coat=0.6)}

M_ARQ = {**SHARED, **common("Arq_", (0.76, 0.54, 0.42), (0.30, 0.42, 0.50),
                            (0.55, 0.32, 0.27), (0.12, 0.085, 0.06), (0.42, 0.38, 0.34),
                            (0.10, 0.075, 0.06)),
         "beard": make_mat("Arq_Barba", (0.16, 0.12, 0.09), 0.8, tex="noise", scale=900,
                           color2=(0.58, 0.56, 0.53), ramp=(0.35, 0.70), bump=0.25),
         "top": make_mat("Arq_Jersey", (0.035, 0.045, 0.095), 0.85, sheen=0.5,
                         tex="wave", scale=500, bump=0.3, wave_dir='X'),
         "bottom": make_mat("Arq_Vaquero", (0.05, 0.08, 0.16), 0.75, **jeans),
         "shoe": make_mat("Arq_Botas", (0.22, 0.11, 0.05), 0.4, coat=0.4)}

# Arquímedes: pelo sal y pimienta
M_ARQ["hair"] = make_mat("Arq_Pelo", (0.035, 0.026, 0.020), 0.42, tex="wave", scale=320,
                         bump=0.25, color2=(0.30, 0.28, 0.26), ramp=(0.62, 0.95), wave_dir='X')
def buzz_head_mat(name, skin_c, hair_c, axis, c, soft=0.05):
    m = make_mat(name, skin_c, 0.48, sss=0.25, tex="noise", scale=900, bump=0.06)
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    skin_bsdf = N.get("Principled BSDF")
    out = N.get("Material Output")
    hb = N.new("ShaderNodeBsdfPrincipled")
    hb.inputs["Roughness"].default_value = 0.85
    tc = N.new("ShaderNodeTexCoord")
    nz = N.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 2500
    nz.inputs["Detail"].default_value = 6
    L.new(tc.outputs["Object"], nz.inputs["Vector"])
    cr = N.new("ShaderNodeValToRGB")
    cr.color_ramp.elements[0].position = 0.40
    cr.color_ramp.elements[0].color = (*hair_c, 1)
    cr.color_ramp.elements[1].position = 0.70
    cr.color_ramp.elements[1].color = (*[0.45 * a + 0.55 * b for a, b in zip(hair_c, skin_c)], 1)
    L.new(nz.outputs["Fac"], cr.inputs["Fac"])
    L.new(cr.outputs["Color"], hb.inputs["Base Color"])
    bp = N.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.25
    bp.inputs["Distance"].default_value = 1 / 2500
    L.new(nz.outputs["Fac"], bp.inputs["Height"])
    L.new(bp.outputs["Normal"], hb.inputs["Normal"])
    vn = N.new("ShaderNodeVectorMath"); vn.operation = 'NORMALIZE'
    L.new(tc.outputs["Object"], vn.inputs[0])
    dp = N.new("ShaderNodeVectorMath"); dp.operation = 'DOT_PRODUCT'
    dp.inputs[1].default_value = tuple(Vector(axis).normalized())
    L.new(vn.outputs["Vector"], dp.inputs[0])
    mr = N.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = c - soft
    mr.inputs["From Max"].default_value = c + soft
    L.new(dp.outputs["Value"], mr.inputs["Value"])
    mx = N.new("ShaderNodeMixShader")
    L.new(mr.outputs["Result"], mx.inputs[0])
    L.new(skin_bsdf.outputs[0], mx.inputs[1])
    L.new(hb.outputs[0], mx.inputs[2])
    L.new(mx.outputs[0], out.inputs["Surface"])
    return m


M_ELOY["head"] = buzz_head_mat("Eloy_CabezaRapada", (0.78, 0.55, 0.42), (0.06, 0.048, 0.040),
                               (0, 0.45, 0.89), 0.14, soft=0.10)
# Eloy: rapado (mezcla de pelo y piel)
M_ELOY["hair"] = make_mat("Eloy_Rapado", (0.10, 0.08, 0.07), 0.8, tex="noise", scale=2500,
                          color2=(0.42, 0.30, 0.24), ramp=(0.30, 0.70), bump=0.15)

# --------------------------------------------------------------------------
# Personajes
# --------------------------------------------------------------------------
ATHENA = dict(
    name="Athena", H=1.60, lift=0.05, top_name="Americana",
    w=0.070, d=0.088, h=0.104, jaw=0.78, chin=0.004,
    eye_x=0.029, eye_z=0.004, eye_r=0.0115, lid=5, brow_r=0.0032, arch=0.0035,
    nose_z=-0.030, nose_len=0.022, nose_r=0.0075, mouth_z=-0.056, mouth_w=0.0175,
    shx=0.165, hem_z=0.86, collar_z=1.53,
    hem=(0.185, 0.130), waist=(0.140, 0.100), belly=(0.150, 0.105), chest=(0.165, 0.118),
    shoulder=(0.115, 0.090), collar=(0.060, 0.056), arm=(0.062, 0.042, 0.034),
    pwaist=(0.140, 0.100), hip=(0.172, 0.120), legx=0.080, leg=(0.085, 0.056, 0.046),
    hand=0.036, neck=0.054, heels=True,
    hair_fn=hair_bob, extras=[blazer],
)

ELOY = dict(
    name="Eloy", H=1.76, top_name="Jersey",
    w=0.087, d=0.099, h=0.112, jaw=0.93, chin=0.003,
    eye_x=0.031, eye_z=0.004, eye_r=0.0115, lid=4, brow_r=0.0042, arch=0.001,
    nose_z=-0.034, nose_len=0.024, nose_r=0.0098, mouth_z=-0.062, mouth_w=0.019,
    shx=0.185, hem_z=0.92,
    hem=(0.185, 0.140), waist=(0.188, 0.140), belly=(0.195, 0.140), chest=(0.200, 0.130),
    shoulder=(0.125, 0.100), collar=(0.072, 0.068), arm=(0.076, 0.054, 0.044),
    pwaist=(0.175, 0.125), hip=(0.180, 0.125), legx=0.092, leg=(0.095, 0.064, 0.060),
    hand=0.042, neck=0.062,
    hair_fn=hair_none, beard_fn=beard_goatee, extras=[quarter_zip, watch, hem_rib],
)

ARQ = dict(
    name="Arquimedes", H=1.83, top_name="Jersey",
    w=0.078, d=0.097, h=0.118, jaw=0.90, chin=0.008,
    eye_x=0.030, eye_z=0.006, eye_r=0.0110, lid=6, brow_r=0.0045, arch=-0.001,
    nose_z=-0.036, nose_len=0.027, nose_r=0.0092, mouth_z=-0.064, mouth_w=0.019,
    shx=0.205, hem_z=0.93,
    hem=(0.170, 0.120), waist=(0.165, 0.115), belly=(0.180, 0.120), chest=(0.212, 0.130),
    shoulder=(0.135, 0.105), collar=(0.066, 0.062), arm=(0.078, 0.054, 0.042),
    pwaist=(0.160, 0.115), hip=(0.168, 0.118), legx=0.092, leg=(0.092, 0.062, 0.058),
    hand=0.043, neck=0.060,
    hair_fn=hair_swept, beard_fn=beard_full, extras=[crew_neck, hem_rib, gear_pin],
)

HEAD_SCALE = 1.10
SPACING = 0.72
build_character(ATHENA, M_ATH, -SPACING)
build_character(ELOY, M_ELOY, 0.0)
build_character(ARQ, M_ARQ, SPACING)

# --------------------------------------------------------------------------
# Escenario: ciclorama + luz de estudio cálida
# --------------------------------------------------------------------------
env = bpy.data.collections.new("Escenario")
scene.collection.children.link(env)

prof = []
R = 2.5
for i in range(0, 13):
    prof.append((-8.0 + i * (8.0 + 1.0) / 12, 0.0))
for i in range(1, 17):
    a = (math.pi / 2) * i / 16
    prof.append((1.0 + R * math.sin(a), R * (1 - math.cos(a))))
prof.append((1.0 + R, R + 6.0))
v, f = [], []
xs = [-12.0, 12.0]
for xv in xs:
    for (yy, zz) in prof:
        v.append((xv, yy, zz))
npf = len(prof)
for i in range(npf - 1):
    f.append((i, i + 1, npf + i + 1, npf + i))
me = bpy.data.meshes.new("Ciclorama")
me.from_pydata(v, [], f)
cyc = new_obj("Ciclorama", me, env, make_mat("Fondo", (0.10, 0.13, 0.18), 0.9))

# Peana
cone("Peana", (0, 0, -0.03), 1.55, 1.50, 0.06, env,
     make_mat("Peana", (0.55, 0.53, 0.50), 0.6, tex="noise", scale=8,
              color2=(0.68, 0.66, 0.62), bump=0.05), None, segs=96)
add_subsurf(bpy.data.objects["Peana"], 2).levels = 1


def area(name, loc, rot, size, energy, color):
    ld = bpy.data.lights.new(name, 'AREA')
    ld.size = size
    ld.energy = energy
    ld.color = color
    ob = bpy.data.objects.new(name, ld)
    env.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = Euler([math.radians(a) for a in rot])
    return ob


area("Clave", (-2.6, -3.2, 3.4), (52, 0, -38), 2.5, 260, (1.0, 0.93, 0.85))
area("Relleno", (3.2, -3.0, 1.8), (75, 0, 46), 3.0, 90, (0.85, 0.90, 1.0))
area("Contra", (0.0, 2.2, 3.2), (-45, 0, 0), 3.5, 260, (1.0, 0.85, 0.65))

w = bpy.data.worlds.new("Mundo")
scene.world = w
try:
    w.use_nodes = True
except Exception:
    pass
w.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.06, 0.08, 1)
w.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0

# Cámara
cd = bpy.data.cameras.new("Camara")
cam = bpy.data.objects.new("Camara", cd)
env.objects.link(cam)
scene.camera = cam
if FRAMING == "heads":
    cd.lens = 40
    cam.location = (0, -2.3, 1.66)
    target = Vector((0, 0, 1.64))
else:
    cd.lens = 50
    cam.location = (0, -5.6, 1.15)
    target = Vector((0, 0, 0.93))
cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()

r = scene.render
r.resolution_x, r.resolution_y = 1280, 720
if FRAMING == "heads":
    r.resolution_x, r.resolution_y = 1600, 700
r.film_transparent = False
try:
    scene.view_settings.view_transform = 'AgX'
except Exception:
    pass
if ENGINE == "CYCLES":
    r.engine = 'CYCLES'
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.device = 'CPU'
else:
    for e in ('BLENDER_EEVEE', 'BLENDER_EEVEE_NEXT'):
        try:
            r.engine = e
            break
        except Exception:
            pass

if OUT_BLEND:
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
if OUT_PNG:
    r.filepath = OUT_PNG
    bpy.ops.render.render(write_still=True)
print("TRIADA_OK")
