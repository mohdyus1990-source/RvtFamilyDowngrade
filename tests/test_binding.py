"""Offline tests of what a rebuilt constraint is attached to (no Revit needed): the whole circle or nothing,
the right end of a path that runs the other way, owners of a picked line, the array shortcut, faces at the
same place, and the stand-in dimension guard.  Run:  python tests/test_binding.py"""
import sys, os, types, math

class _Any(types.ModuleType):
    __all__ = []
    def __getattr__(self, n):
        if n.startswith('__'):
            raise AttributeError(n)
        return type(n, (object,), {})
for m in ('Autodesk', 'Autodesk.Revit', 'Autodesk.Revit.DB', 'System', 'System.Collections', 'System.Collections.Generic', 'System.IO', 'clr',
          'Autodesk.Revit.DB.Plumbing', 'Autodesk.Revit.DB.Mechanical', 'Autodesk.Revit.DB.Electrical', 'Autodesk.Revit.DB.Structure'):
    sys.modules[m] = _Any(m); sys.modules[m].__path__ = []
sys.modules['Autodesk'].Revit = sys.modules['Autodesk.Revit']
sys.modules['Autodesk.Revit'].DB = sys.modules['Autodesk.Revit.DB']
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'lib'))
from rfd import constraints as C
from rfd import package as PK
from rfd import verify as V
import builtins
for mod in (C, PK, V):
    for n in dir(builtins):
        if n in mod.__dict__ and mod.__dict__[n] is not getattr(builtins, n):
            mod.__dict__[n] = getattr(builtins, n)

bad = 0
def check(name, cond):
    global bad
    bad += not cond
    print('%-4s %s' % ('ok' if cond else 'BAD', name))


# ---------- a small fake of the geometry the code reads ----------
class P(object):
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = float(x), float(y), float(z)
    def __add__(self, o): return P(self.X + o.X, self.Y + o.Y, self.Z + o.Z)
    def __sub__(self, o): return P(self.X - o.X, self.Y - o.Y, self.Z - o.Z)
    def Multiply(self, k): return P(self.X * k, self.Y * k, self.Z * k)
    def DotProduct(self, o): return self.X * o.X + self.Y * o.Y + self.Z * o.Z
    def GetLength(self): return math.sqrt(self.DotProduct(self))
    def DistanceTo(self, o): return (self - o).GetLength()
    def Normalize(self):
        l = self.GetLength(); return P(self.X / l, self.Y / l, self.Z / l)
    def Negate(self): return self.Multiply(-1)

class FArc(object):
    """An arc on a circle in the XY plane, anticlockwise from a0 to a1 (radians)."""
    def __init__(self, a0, a1, r=1.0, c=(0, 0, 0), bound=True, bad_mid=False, flip=False):
        self.a0, self.a1, self.Radius, self.Center, self.IsBound = a0, a1, r, P(*c), bound
        self.Normal = P(0, 0, 1); self.bad_mid = bad_mid; self.flip = flip
        self.XDirection = P(1, 0, 0)
        self.Reference = ('curve', id(self))
    def _at(self, a):
        return P(self.Center.X + self.Radius * math.cos(a), self.Center.Y + self.Radius * math.sin(a), self.Center.Z)
    def GetEndPoint(self, k):
        if self.flip:
            k = 1 - k
        return self._at(self.a0 if k == 0 else self.a1)
    def Evaluate(self, t, norm):
        if self.bad_mid:
            raise Exception('cannot read the midpoint')
        return self._at(self.a0 + (self.a1 - self.a0) * t)

class FLine(object):
    IsBound = True
    def __init__(self, p0, p1):
        self.p = (P(*p0), P(*p1)); self.Reference = ('line', id(self))
    def GetEndPoint(self, k): return self.p[k]
    def Evaluate(self, t, norm): return self.p[0] + (self.p[1] - self.p[0]).Multiply(t)
    def GetEndPointReference(self, k): return ('end', k, (self.p[k].X, self.p[k].Y, self.p[k].Z))
    @staticmethod
    def CreateBound(a, c): return FLine((a.X, a.Y, a.Z), (c.X, c.Y, c.Z))
    @property
    def Direction(self): return (self.p[1] - self.p[0]).Normalize()

class RArr(object):
    def __init__(self): self.items = []
    def Append(self, r): self.items.append(r)

class El(object):
    """A rebuilt curve element. `geom` may be an exception to raise when it is read."""
    def __init__(self, geom):
        self._g = geom
    @property
    def GeometryCurve(self):
        if isinstance(self._g, Exception):
            raise self._g
        return self._g

class Sk(object):
    def __init__(self, els): self.els = els
    def GetAllElements(self): return list(self.els)

class Form(object):
    def __init__(self, **sketches):
        for k, v in sketches.items():
            setattr(self, k, Sk(v))

class View(object):
    ViewDirection = P(0, 0, 1)
    Origin = P(0, 0, 0)
    Name = 'Plan'; ViewType = 'FloorPlan'

class Created(object):
    NumberOfSegments = 0
    def __init__(self, i, refs=()):
        self.Id = i; self.FamilyLabel = None; self.IsLocked = False; self.AreSegmentsEqual = False; self.References = list(refs)

class World(object):
    def __init__(self, fail_at=None):
        self.alive = set(); self.stack = []; self.n = 100; self.fail_at = fail_at; self.calls = 0

class Group(object):
    def __init__(self, doc, name): self.w = doc.w
    def Start(self): self.w.stack.append(set(self.w.alive))
    def RollBack(self): self.w.alive = self.w.stack.pop()
    def Assimilate(self): self.w.stack.pop()

class Doc(object):
    def __init__(self, w):
        self.w = w
        self.FamilyCreate = self
    def GetElement(self, i):
        if isinstance(i, El):
            return i
        return object() if i in self.w.alive else None
    def _new(self):
        self.w.calls += 1
        if self.w.fail_at == self.w.calls:
            raise Exception('Revit refused')
        self.w.n += 1; self.w.alive.add(self.w.n)
        return Created(self.w.n)
    def NewRadialDimension(self, v, ref, pt): return self._new()
    def NewAlignment(self, v, r0, r1): return self._new()
    def NewDimension(self, v, line, ra): return self._new()
    def Regenerate(self): pass

def fake_run(doc, name, fn, h=None):
    keep = set(doc.w.alive)
    try:
        return fn(), None
    except Exception as ex:
        doc.w.alive = keep
        return None, str(ex)

class B(object):
    pass

def builder(form_map=None, free_map=None, D=None, fail_at=None):
    w = World(fail_at)
    b = B(); b.doc = Doc(w); b.form_map = form_map or {}; b.free_map = free_map or {}; b.D = D or {}
    b.created_constraints = []; b.created_src = {}; b.extra_forms = {}; b.rp_map = {}; b.rl_map = {}
    b.views = lambda: [View()]
    C.DB.TransactionGroup = Group
    C.ElementId = lambda i: i
    C.eid = lambda i: i.Value if hasattr(i, 'Value') else i
    C.txn.run = fake_run
    C.Arc = FArc; C.Line = FLine; C.ReferenceArray = RArr
    C.X = lambda v: P(*v)
    return w, b

PI = math.pi
CIRCLE = {'type': 'Arc', 'center': [0, 0, 0], 'radius': 1.0, 'normal': [0, 0, 1]}
half1 = lambda **k: FArc(0, PI, **k)
half2 = lambda **k: FArc(PI, 2 * PI, **k)

# ---------- C: the whole circle, once ----------
check('circle: two halves that join are the whole circle', C.circle_cover(CIRCLE, [half1(), half2()]))
check('circle: halves given the other way round, or drawn clockwise', C.circle_cover(CIRCLE, [half2(), half1()])
      and C.circle_cover(CIRCLE, [half1(flip=True), half2(flip=True)]))
check('circle: one half is not the circle', not C.circle_cover(CIRCLE, [half1()]))
check('circle: the same half twice is not the circle', not C.circle_cover(CIRCLE, [half1(), half1()]))
check('circle: three thirds', C.circle_cover(CIRCLE, [FArc(0, 2 * PI / 3), FArc(2 * PI / 3, 4 * PI / 3), FArc(4 * PI / 3, 2 * PI)]))
check('circle: a gap', not C.circle_cover(CIRCLE, [FArc(0, PI), FArc(PI, 1.9 * PI)]))
check('circle: an overlap', not C.circle_cover(CIRCLE, [FArc(0, 1.2 * PI), FArc(PI, 2 * PI)]))
check('circle: a half with another centre', not C.circle_cover(CIRCLE, [half1(), half2(c=(0.01, 0, 0))]))
check('circle: a half with another radius', not C.circle_cover(CIRCLE, [half1(), half2(r=1.01)]))
check('circle: one unbound circle', C.circle_cover(CIRCLE, [FArc(0, 2 * PI, bound=False)]))

RDIM = {'id': 5, 'class': 'RadialDimension', 'label': 'Radius', 'refs': [{'t': 'sketch', 'form': 7, 'sketch_attr': 'Sketch', 'curve': CIRCLE, 'end': None}]}
def radial(els, fail_at=None):
    w, b = builder({7: Form(Sketch=els)}, fail_at=fail_at)
    rep = {'dims_ok': 0, 'labels_ok': 0}
    made = C._radial(b, RDIM, 'Radius', rep)
    return w, b, rep, made

w, b, rep, made = radial([El(half1()), El(half2())])
check('radius label: both halves labelled and registered', made is True and len(w.alive) == 2 and len(b.created_constraints) == 2 and rep['labels_ok'] == 1)
w, b, rep, made = radial([El(half1()), El(Exception('cannot read'))])
check('radius label: second half unreadable - nothing made, reported as not confirmed',
      made is False and not w.alive and not b.created_constraints and rep['labels_ok'] == 0 and getattr(b, 'unverified', None))
w, b, rep, made = radial([El(half1()), El(half1())])
check('radius label: the same half twice - nothing made', made is False and not w.alive and not b.created_constraints)
w, b, rep, made = radial([El(half1())])
check('radius label: one half only - nothing made', made is False and not w.alive)
w, b, rep, made = radial([El(half1()), El(half2(bad_mid=True))])
check('radius label: midpoint of the second half unreadable - nothing made, nothing left behind',
      made is False and not w.alive and not b.created_constraints and getattr(b, 'unverified', None))
w, b, rep, made = radial([El(half1()), El(half2())], fail_at=2)
check('radius label: second dimension refused - the first is undone too', made is False and not w.alive and not b.created_constraints)

# a lock (not a radius) on a full circle: both halves are owners, but only when they are the whole circle
CREF = {'t': 'sketch', 'form': 7, 'sketch_attr': 'Sketch', 'curve': CIRCLE, 'end': None}
h1, h2 = El(half1()), El(half2())
w, b = builder({7: Form(Sketch=[h1, h2])})
check('lock on a circle: first half, the other half is a twin', C._sketch_curve(b, CREF) is h1 and C._twins(b, CREF) == [h2])
w, b = builder({7: Form(Sketch=[h1, El(half1())])})
check('lock on a circle: the same half twice is not bound', C._sketch_curve(b, CREF) is None and C._twins(b, CREF) == [] and getattr(b, 'unverified', None))
SEG = {'type': 'Line', 'p0': [0, 0, 0], 'p1': [7, 0, 0]}
w, b = builder({7: Form(Sketch=[El(FLine((0, 0, 0), (7, 0, 0))), El(FLine((7, 0, 0), (0, 0, 0)))])})
check('two identical lines in one sketch: not bound', C._sketch_curve(b, {'t': 'sketch', 'form': 7, 'sketch_attr': 'Sketch', 'curve': SEG, 'end': 0}) is None)

# ---------- B: the right end, the right owner ----------
LINE = {'type': 'Line', 'p0': [0, 0, 0], 'p1': [7, 0, 0]}
fwd = FLine((0, 0, 0), (7, 0, 0)); rev = FLine((7, 0, 0), (0, 0, 0))
check('end: same direction', C.end_index(LINE, fwd, 0) == 0 and C.end_index(LINE, fwd, 1) == 1)
check('end: rebuilt line runs the other way', C.end_index(LINE, rev, 0) == 1 and C.end_index(LINE, rev, 1) == 0)
check('end: a closed curve cannot be told', C.end_index({'type': 'Line', 'p0': [0, 0, 0], 'p1': [0, 0, 0]}, FLine((0, 0, 0), (0, 0, 0)), 0) is None)
check('end: no end index recorded', C.end_index(LINE, fwd, None) is None)

REF = {'t': 'sketch', 'elem_id': 50, 'curve': LINE, 'end': 0}
SWEEP = lambda i: {'id': i, 'kind': 'Sweep', 'path_3d': [[LINE]]}
w, b = builder({1: Form(PathSketch=[El(rev)])}, D={'forms': [SWEEP(1)]})
check('path: end 0 of the original is found on a reversed rebuilt path', C.resolve(b, REF) == ('end', 1, (0.0, 0.0, 0.0)))

# two sweeps picked from the same line: both are owners, in the order of the package, whatever the map order
pa, pb = El(FLine((0, 0, 0), (7, 0, 0))), El(FLine((0, 0, 0), (7, 0, 0)))
for order in ((1, 2), (2, 1)):
    fm = {}
    for k in order:
        fm[k] = Form(PathSketch=[pa if k == 1 else pb])
    w, b = builder(fm, D={'forms': [SWEEP(1), SWEEP(2)]})
    check('path: two sweeps picked at one place and no identity, map order %s: not resolved, reported' % (order,),
          C._sketch_curve(b, REF) is None and C._twins(b, REF) == [] and getattr(b, 'unverified', None))
# the picked model line itself is also rebuilt: it is found by id and gets the constraint too
free = El(FLine((0, 0, 0), (7, 0, 0)))
w, b = builder({1: Form(PathSketch=[pa])}, free_map={50: free}, D={'forms': [SWEEP(1)]})
check('line with locks, and a sweep picked at its place: the line by its id only; that the sweep was left out is reported',
      C._sketch_curve(b, REF) is free and C._twins(b, REF) == [] and getattr(b, 'unverified', None))
# no owner recorded: two candidates at the same place cannot be told apart
for order in ((1, 2), (2, 1)):
    fm = {}
    for k in order:
        fm[k] = Form(PathSketch=[pa if k == 1 else pb])
    w, b = builder(fm, D={'forms': []})
    check('path: two paths at one place and no owner recorded, map order %s: not bound, reported' % (order,),
          C._sketch_curve(b, REF) is None and C.resolve(b, REF) is None and getattr(b, 'unverified', None))
w, b = builder({1: Form(PathSketch=[pa])}, D={'forms': []})
check('path: one candidate and no owner recorded: bound, reported as by position', C._sketch_curve(b, REF) is pa and getattr(b, 'unverified', None))
# identity: the sweep whose path element is this very line
IDSWEEP = lambda i, src: {'id': i, 'kind': 'Sweep', 'path_3d': [[LINE]], 'path_src': [src]}
w, b = builder({1: Form(PathSketch=[pa]), 2: Form(PathSketch=[pb])}, D={'forms': [IDSWEEP(1, 50), IDSWEEP(2, 60)]})
check('path: the owner by identity only - a second sweep at the same place with another path element gets nothing, and that is reported',
      C._sketch_curve(b, REF) is pa and C._twins(b, REF) == [] and getattr(b, 'unverified', None))
w, b = builder({1: Form(PathSketch=[pa]), 2: Form(PathSketch=[pb])}, D={'forms': [IDSWEEP(1, 50), IDSWEEP(2, 50)]})
check('path: two sweeps that share the path element: both are owners, proven', C._sketch_curve(b, REF) is pa and C._twins(b, REF) == [pb]
      and not getattr(b, 'unverified', None))
w, b = builder({1: Form(PathSketch=[pa])}, D={'forms': [SWEEP(1)]})
C._sketch_curve(b, REF)
check('path: one sweep picked there and no identity: bound, and the inferred owner is recorded',
      C._sketch_curve(b, REF) is pa and b.inferred and b.inferred[0]['owner'] == 'sweep 1' and b.inferred[0]['reference'] == 50)
far = {'type': 'Line', 'p0': [0, 5, 0], 'p1': [7, 5, 0]}
w, b = builder({1: Form(PathSketch=[pa]), 2: Form(PathSketch=[pb])},
               D={'forms': [IDSWEEP(1, 50), {'id': 2, 'kind': 'Sweep', 'path_3d': [[far]], 'path_src': [60]}]})
check('path: owner by identity, nothing else at that place in the package: proven, nothing reported',
      C._sketch_curve(b, REF) is pa and C._twins(b, REF) == [] and not getattr(b, 'unverified', None))
w, b = builder({1: Form(PathSketch=[pa, pb])}, D={'forms': [IDSWEEP(1, 50)]})
check('path: the same line twice inside one path is not two owners', C._sketch_curve(b, REF) is None and getattr(b, 'unverified', None))
w, b = builder({}, free_map={50: free, 51: El(FLine((0, 0, 0), (7, 0, 0)))}, D={'forms': []})
check('free line: found by its id, not by position', C._sketch_curve(b, REF) is free and C._twins(b, REF) == [])

# ---------- E: the array shortcut ----------
G = lambda i: {'t': 'other', 'elem_class': 'Group', 'elem_id': i}
ARR = {'id': 1, 'state': 'fixed', 'label': None, 'members': [10, 11, 12], 'members_read': True}
check('array: dimension between members of one array', C.same_array({'array_info': [ARR]}, {'refs': [G(10), G(11)]}))
check('array: groups that are not members of the array', not C.same_array({'array_info': [ARR]}, {'refs': [G(20), G(21)]}))
check('array: one member and one other group', not C.same_array({'array_info': [ARR]}, {'refs': [G(10), G(21)]}))
check('array: members of two different arrays', not C.same_array({'array_info': [ARR, dict(ARR, id=2, members=[30, 31])]}, {'refs': [G(10), G(30)]}))
check('array: members not read', not C.same_array({'array_info': [dict(ARR, members_read=False)]}, {'refs': [G(10), G(11)]}))
check('array: package without member ids', not C.same_array({'arrays': 1}, {'refs': [G(10), G(11)]}))

def rebuilt(dim, D):
    w, b = builder(D=dict(D, dimensions=[dim]))
    b.fm = object(); b.param = lambda n: object(); b.template_ids = set(); b.form_data = {}; b.inst_map = {}
    return C.rebuild(b)
WIDTH = {'id': 1, 'class': 'LinearDimension', 'label': 'Width', 'locked': False, 'equal': 'False', 'view': 'Front', 'refs': [G(20), G(21)]}
EQD = dict(WIDTH, label=None, equal='True')
r0 = rebuilt(WIDTH, {})
r1 = rebuilt(WIDTH, {'arrays': 1, 'array_info': [ARR]})
check('array: a lost label between other groups is a lost driver, with or without an array elsewhere',
      len(r0['driving_lost']) == 1 and len(r1['driving_lost']) == 1 and not r1.get('array_dims_skipped'))
r0 = rebuilt(EQD, {}); r1 = rebuilt(EQD, {'arrays': 1, 'array_info': [ARR]})
check('array: a lost EQ between other groups is lost, with or without an array elsewhere',
      len(r0['eq_lost']) == 1 and len(r1['eq_lost']) == 1 and not r1.get('array_dims_skipped'))
r1 = rebuilt(dict(WIDTH, refs=[G(10), G(11)]), {'arrays': 1, 'array_info': [ARR]})
check('array: a label between members of the array is still a lost driver', len(r1['driving_lost']) == 1)
r1 = rebuilt(dict(EQD, refs=[G(10), G(11), G(12)]), {'arrays': 1, 'array_info': [ARR]})
check('array: an EQ over every member of one array is counted with the array', r1.get('array_dims_skipped') == 1 and not r1['eq_lost'])
r1 = rebuilt(dict(EQD, refs=[G(10), G(11)]), {'arrays': 1, 'array_info': [ARR]})
check('array: an EQ over some members is neither counted with the array nor called lost: not known', r1.get('array_eq_unsure') == 1 and not r1.get('array_dims_skipped'))

S = PK.array_states
check('array state: fixed', S({'array_info': [ARR]}, 1) == ([], 0))
check('array state: driven', S({'array_info': [dict(ARR, state='driven', label='Count')]}, 1) == (['Count'], 0))
check('array state: unreadable is unknown, not driven', S({'array_info': [dict(ARR, state='unread')]}, 1) == ([], 1))
check('array state: an array missing from the record is unknown', S({'array_info': []}, 2) == ([], 2))
check('array state, older package: a label that could not be read is unknown', S({'array_labels': [None]}, 1) == ([], 1))
check('array state, older package: driven', S({'array_labels': ['Count']}, 1) == (['Count'], 0))
check('array state, older package without labels: unknown', S({}, 3) == ([], 3))

# ---------- faces at the same place ----------
class Face(object):
    def __init__(self, name, area): self.name, self.Area = name, area
f8, f9 = Face(8, 2.0), Face(9, 5.0)
def face_builder(order):
    w, b = builder()
    def find_face(o, n, els, tol=1e-4, near=0.0, hits=None):
        if hits is not None:
            hits.extend(order)
        return order[0]
    b.find_face = find_face
    return b
R = {'t': 'face', 'origin': [0, 0, 0], 'normal': [0, 0, 1]}
got = []
for order in ([f8, f9], [f9, f8]):
    b = face_builder(order)
    got.append((C._strict_face(b, R, None), bool(getattr(b, 'unverified', None))))
check('face: two faces at one place and nothing to tell them apart: not bound, in either order, and reported',
      got == [(None, True), (None, True)])
got = [C._strict_face(face_builder(order), dict(R, area=5.0), None) for order in ([f8, f9], [f9, f8])]
check('face: the exported area picks the same face in either order', got == [f9, f9])
got = [C._strict_face(face_builder(order), dict(R, area=3.3), None) for order in ([f8, f9], [f9, f8])]
check('face: an area that fits neither: not bound', got == [None, None])
b = face_builder([f8])
check('face: a single face is taken', C._strict_face(b, R, None) is f8 and not getattr(b, 'unverified', None))
w, b = builder({1: 'A', 2: 'B', 3: 'C'}, D={'combinations': [{'id': 70, 'members': [1, 2]}, {'id': 71, 'members': [3]}]})
check('face: only the solids of its own join group are searched', C._combo_forms(b, {'elem_id': 70}) == ['A', 'B'] and C._combo_forms(b, {'elem_id': 99}) is None)

# ---------- fifth review: the reviewer's four checks ----------
w, b = builder({7: Form(Sketch=[El(half1()), El(Exception("read failed"))])})
check("ordinary circle lock needs complete coverage",
      C._sketch_curve(b, CREF) is None and bool(getattr(b, "unverified", [])))
w, b = builder({1: Form(PathSketch=[pa]), 2: Form(PathSketch=[])},
               D={"forms": [SWEEP(1), SWEEP(2)]})
C._sketch_curve(b, REF)
check("one missing path must be reported", bool(getattr(b, "unverified", [])) and C._sketch_curve(b, REF) is None)
w, b = builder({1: Form(PathSketch=[]), 9: Form(PathSketch=[pb])},
               D={"forms": [SWEEP(1)]})
check("a missing mapped path cannot be replaced by a coincident stranger",
      C._sketch_curve(b, REF) is None)
w, b = builder(D={"dimensions": [dict(WIDTH, refs=[R, dict(R, origin=[0,0,1])])]})
b.created_constraints = [(101, "Width", set(), False)]
b.created_src = {101: WIDTH["id"]}
b.pre_built = {WIDTH["id"]}
b.doc.GetElement = lambda i: types.SimpleNamespace(References=[])
C.attached(b, {})
check("empty readback is unverified", bool(getattr(b, "unverified", [])))
w, b = builder({7: Form(Sketch=[El(half1())])})
check('ordinary circle lock: one readable half and nothing else is not the circle', C._sketch_curve(b, CREF) is None)

# ---------- one-to-one readback after the join ----------
class PF(object):
    """A planar face at height z. `far` puts its patch away from the origin (same plane, another place)."""
    def __init__(self, z, far=False): self.Origin = P(0, 0, z); self.FaceNormal = P(0, 0, 1); self.far = far
    def Project(self, o): return None if self.far else types.SimpleNamespace(Distance=abs(o.Z - self.Origin.Z))
class Host(object):
    def __init__(self, i, faces): self.Id = i; self.faces = faces
    def GetGeometryObjectFromReference(self, rf): return self.faces.get(rf.key)
class Rf(object):
    def __init__(self, host, key): self.ElementId = host; self.key = key
    def ConvertToStableRepresentation(self, doc): return '%s:%s' % (self.ElementId, self.key)
def readback(refs, hosts, form_map=None, made='same'):
    F0 = {'t': 'face', 'elem_id': 1, 'origin': [0, 0, 0], 'normal': [0, 0, 1]}
    F1 = {'t': 'face', 'elem_id': 2, 'origin': [0, 0, 1], 'normal': [0, 0, 1]}
    w, b = builder(form_map if form_map is not None else {1: Host(1, {}), 2: Host(2, {})}, D={'dimensions': [dict(WIDTH, refs=[F0, F1])]})
    C.PlanarFace = PF; C.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: [])
    b.created_constraints = [(101, 'Width', set(), False)]; b.created_src = {101: WIDTH['id']}; b.pre_built = {WIDTH['id']}
    if made == 'same':
        made = sorted(rf.ConvertToStableRepresentation(None) for rf in refs)
    b.created_reps = {101: made}
    dim = types.SimpleNamespace(References=refs)
    b.doc.GetElement = lambda i: dim if i == 101 else hosts.get(i)
    C.attached(b, {})
    return bool(getattr(b, 'unverified', None))
h1 = Host(1, {'a': PF(0), 'x': PF(0), 'p': PF(0, far=True)}); h2 = Host(2, {'b': PF(1), 'c': PF(2)}); h3 = Host(3, {'s': PF(0)})
hosts = {1: h1, 2: h2, 3: h3}
check('readback: both faces, each on its own form and plane: confirmed', not readback([Rf(1, 'a'), Rf(2, 'b')], hosts))
check('readback: no references', readback([], hosts))
check('readback: one reference', readback([Rf(1, 'a')], hosts))
check('readback: both on the first plane', readback([Rf(1, 'a'), Rf(1, 'x')], hosts))
check('readback: a different host on the same plane', readback([Rf(3, 's'), Rf(2, 'b')], hosts))
check('readback: a face on a third plane', readback([Rf(1, 'a'), Rf(2, 'c')], hosts))
check('readback: a face the join removed cannot be read back', readback([Rf(1, 'gone'), Rf(2, 'b')], hosts))
check('readback: not the references it was made with', readback([Rf(1, 'a'), Rf(2, 'b')], hosts, made=['1:a', '2:zzz']))
check('readback: the references it was made with', not readback([Rf(1, 'a'), Rf(2, 'b')], hosts, made=['1:a', '2:b']))
check('readback: no record of what it was made on', readback([Rf(1, 'a'), Rf(2, 'b')], hosts, made=None))
check('readback: a patch in the same plane of the same solid, away from the original place', readback([Rf(1, 'p'), Rf(2, 'b')], hosts))
# a curved face: same radius and direction, axis moved sideways
class CF(object):
    def __init__(self, ax_x): self.Origin = P(ax_x, 0, 0); self.Axis = P(0, 0, 1); self.ax_x = ax_x
    def get_Radius(self, i): return P(1, 0, 0)
    def Project(self, o): return types.SimpleNamespace(Distance=abs(math.hypot(o.X - self.ax_x, o.Y) - 1.0))
def cyl_fits(ax_x):
    w, b = builder({1: Host(1, {})})
    C.CylindricalFace = CF; C.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: [])
    r = {'t': 'face', 'elem_id': 1, 'origin': [1, 0, 0], 'normal': [1, 0, 0], 'cyl': {'axis': [0, 0, 1], 'center': [0, 0, 0], 'radius': 1.0}}
    return C.ref_fits(b, r, 1, CF(ax_x))
check('readback: a curved face on its axis', cyl_fits(0.0) is True)
check('readback: a curved face whose axis moved 10 ft sideways', cyl_fits(10.0) is False)
# a reference plane: the mapped element, and where the original lay
class RPl(object):
    def __init__(self, i, y, n=(0, 1, 0)): self.Id = i; self.Normal = P(*n); self.BubbleEnd = P(0, y, 0)
def rp_fits(y, n=(0, 1, 0)):
    w, b = builder(D={'ref_planes': [{'id': 1, 'normal': [0, 1, 0], 'bubble': [0, 2, 0]}]})
    b.rp_map = {1: RPl(900, y, n)}
    return C.ref_fits(b, {'t': 'rp', 'elem_id': 1}, 900, None)
check('readback: a reference plane where the original lay', rp_fits(2.0) is True)
check('readback: the mapped plane at another offset, or turned', rp_fits(2.5) is False and rp_fits(2.0, (1, 0, 0)) is False)
# a level: the intended one
class Lv(object):
    def __init__(self, i, e): self.Id = i; self.Elevation = e
    def GetPlaneReference(self): return ('level', self.Id)
def level_of(levels, r):
    w, b = builder()
    C.Level = Lv; C.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: levels)
    return C.resolve(b, r), bool(getattr(b, 'unverified', None))
check('level: one level', level_of([Lv(1, 0.0)], {'t': 'level'}) == (('level', 1), False))
check('level: two levels, the one at the exported elevation', level_of([Lv(1, 0.0), Lv(2, 10.0)], {'t': 'level', 'elev': 10.0}) == (('level', 2), False))
check('level: two levels and no elevation in the package: none, reported', level_of([Lv(1, 0.0), Lv(2, 10.0)], {'t': 'level'}) == (None, True))
check('level: none at the exported elevation: none, reported', level_of([Lv(1, 0.0)], {'t': 'level', 'elev': 3.0}) == (None, True))

# ---------- void faces: only the requested group ----------
class VFace(object):
    def __init__(self, name): self.name = name; self.Origin = P(0, 0, 0); self.FaceNormal = P(0, 0, -1)
    def Project(self, o): return types.SimpleNamespace(Distance=0.0)
class VSolid(object):
    def __init__(self, f): self.Faces = [f]
class Void(object):
    IsSolid = False
    def __init__(self, i): self.Id = i; self.face = VFace(i)
    def get_Geometry(self, opt): return [VSolid(self.face)]
v8, v9 = Void(8), Void(9)
VR = {'t': 'face', 'combo': True, 'elem_id': 70, 'origin': [0, 0, 0], 'normal': [0, 0, 1]}
got = []
for order in ((8, 9), (9, 8)):
    fm = {}
    for k in order:
        fm[k] = v8 if k == 8 else v9
    w, b = builder(fm, D={'combinations': [{'id': 70, 'members': [9]}]})
    C.Solid = VSolid; C.PlanarFace = VFace; C.Options = lambda: types.SimpleNamespace()
    got.append(C._void_face(b, VR).name)
check('void face: only the void of the requested group, in either order', got == [9, 9])
got = []
for order in ((8, 9), (9, 8)):
    fm = {}
    for k in order:
        fm[k] = v8 if k == 8 else v9
    w, b = builder(fm, D={'combinations': [{'id': 70, 'members': [8, 9]}]})
    got.append((C._void_face(b, VR), bool(getattr(b, 'unverified', None))))
check('void face: two voids of the group at one place: not bound, reported', got == [(None, True), (None, True)])

# ---------- the final severity, through production rebuild and verdict ----------
def tp(vol=10.0, w=2.0):
    return {'volume': vol, 'solids': 1, 'bbox': [[0, 0, 0], [w, 1, 5]], 'connectors': [], 'nested': [],
            'params': {'Width': w}, 'texts': {}, 'unread_params': [], 'geom_unread': 0}
def fp():
    return {'schema': V.SCHEMA, 'types_total': 2, 'combos': [], 'combo_sets': [], 'types': {'A': tp(), 'B': tp(20.0, 4.0)},
            'param_facts': {'Width': {'instance': False, 'reporting': False, 'formula': None, 'shared': False, 'guid': None, 'builtin': False}}}
def severity(cons):
    r = {'forms_ok': 1, 'forms_total': 1, 'forms_fail': [], 'nested_ok': 0, 'nested_total': 0, 'connectors_ok': 0, 'connectors_total': 0,
         'warnings': [], 'limits': [], 'formulas_fail': [], 'params_fail': [], 'assoc_fail': [], 'nested_fail': [], 'nested_type_subst': [],
         'connectors_fail': [], 'values_fail': [], 'constraints': cons,
         'flex': {'driving_removed': [], 'locks_removed': 0, 'types_refused': [], 'remove_failed': []},
         'driving_params': ['Width'], 'expected': {'types': 2, 'connectors': 0, 'nested': 0}, 'combo_expected': []}
    return V.verdict(r, fp(), fp())['result']
class RP(object):
    Id = 900
    Normal = P(0, 1, 0)
    def GetReference(self): return ('rp', 900)
def run_dim(dim, form_map=None, D=None, free_map=None):
    w, b = builder(form_map or {}, free_map=free_map, D=dict(D or {}, dimensions=[dim]))
    b.rp_map = {1: RP()}
    b.fm = object(); b.param = lambda n: object(); b.template_ids = set(); b.form_data = {}; b.inst_map = {}
    cons = C.rebuild(b)
    return w, severity(cons), cons
PLANE = {'t': 'rp', 'elem_id': 1}
LOCK = {'id': 1, 'class': 'Dimension', 'label': None, 'locked': True, 'equal': 'False', 'view': 'Plan', 'refs': [CREF, PLANE]}
w, sev, cons = run_dim(LOCK, {7: Form(Sketch=[El(half1()), El(half2())])})
check('severity: lock on a circle, both halves rebuilt: 2 locks, PASS', len(w.alive) == 2 and sev == 'PASS')
w, sev, cons = run_dim(LOCK, {7: Form(Sketch=[El(half1()), El(Exception('read failed'))])})
check('severity: lock on a circle, one half unreadable: no lock, not PASS', not w.alive and sev == 'NOT CHECKED')
w, sev, cons = run_dim(LOCK, {7: Form(Sketch=[El(half1()), El(half2())])}) if False else run_dim(LOCK, {7: Form(Sketch=[El(half1())])})
check('severity: lock on a circle, one half only: no lock, reported lost', not w.alive and cons['locks_lost'] == 1 and sev == 'WARNING')
LEN = {'id': 1, 'class': 'LinearDimension', 'label': 'Width', 'locked': False, 'equal': 'False', 'view': 'Plan',
       'curve': {'type': 'Line', 'bound': True, 'p0': [0, 1, 0], 'p1': [7, 1, 0]},
       'refs': [dict(REF, end=0), dict(REF, end=1)]}
pa2, pb2 = El(FLine((0, 0, 0), (7, 0, 0))), El(FLine((0, 0, 0), (7, 0, 0)))
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[pa2])}, D={'forms': [IDSWEEP(1, 50)]})
check('severity: label on a path whose identity is recorded: PASS', len(w.alive) == 1 and sev == 'PASS')
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[pa2]), 2: Form(PathSketch=[pb2])}, D={'forms': [SWEEP(1), SWEEP(2)]})
check('severity: label, two sweeps picked at one place, no identity: not resolved, no dimension, FAIL', not w.alive and sev == 'FAIL')
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[pa2])}, D={'forms': [SWEEP(1)]})
check('severity: label, one sweep picked there, no identity: made, NOT CHECKED, owner recorded',
      len(w.alive) == 1 and sev == 'NOT CHECKED' and cons['inferred'][0]['owner'] == 'sweep 1')
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[pa2]), 2: Form(PathSketch=[pb2])}, D={'forms': [IDSWEEP(1, 50), IDSWEEP(2, 50)]})
check('severity: label, two sweeps sharing the path element: both get it, PASS', len(w.alive) == 2 and sev == 'PASS')
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[pa2]), 2: Form(PathSketch=[])}, D={'forms': [SWEEP(1), SWEEP(2)]})
check('severity: one of two expected paths missing: no dimension at all, FAIL (driver lost)', not w.alive and sev == 'FAIL' and len(cons['driving_lost']) == 1)
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[]), 9: Form(PathSketch=[pb2])}, D={'forms': [SWEEP(1)]})
check('severity: mapped path missing, a stranger at the same place: not used, FAIL', not w.alive and sev == 'FAIL')
w, sev, cons = run_dim(LEN, {1: Form(PathSketch=[pa2, pb2])}, D={'forms': [IDSWEEP(1, 50)]})
check('severity: the line twice inside one path: no dimension, FAIL', not w.alive and sev == 'FAIL')
w, b = builder({1: Form(PathSketch=[pa2]), 2: Form(PathSketch=[pb2])}, D={'forms': [IDSWEEP(1, 50), IDSWEEP(2, 50)], 'dimensions': [LEN]}, fail_at=2)
b.rp_map = {}; b.fm = object(); b.param = lambda n: object(); b.template_ids = set(); b.form_data = {}; b.inst_map = {}
cons = C.rebuild(b)
check('severity: second of two needed dimensions refused: the first is undone, FAIL', not w.alive and not b.created_constraints and severity(cons) == 'FAIL')
check('severity: EQ over part of an array is NOT CHECKED', severity({'array_eq_unsure': 1, 'driving_lost': [], 'locks_lost': 0, 'sketch_skipped': 0, 'failed': []}) == 'NOT CHECKED')
check('array: an EQ over every member is the array spacing', C.spans_array({'array_info': [ARR]}, {'refs': [G(10), G(11), G(12)]})
      and not C.spans_array({'array_info': [ARR]}, {'refs': [G(10), G(11)]}))

# ---------- sixth review: the reviewer's five checks ----------
fm = {1: Form(PathSketch=[pa2, El(Exception("cannot read"))])}
w, sev, cons = run_dim(LEN, fm, D={"forms": [IDSWEEP(1, 50)]})
check("unreadable second candidate prevents PASS", sev in ("NOT CHECKED", "FAIL"))
fm = {1: Form(PathSketch=[pa2]), 2: Form(PathSketch=[pb2])}
w, sev, cons = run_dim(LEN, fm, D={"forms": [IDSWEEP(1, 50), IDSWEEP(2, 60)]})
check("no duplicate driver on an unproven owner", len(w.alive) == 1)
check("... and that the second path was left out is NOT CHECKED, not PASS", sev == 'NOT CHECKED')
fm = {1: Form(PathSketch=[pa2]), 2: Form(PathSketch=[])}
w, sev, cons = run_dim(LEN, fm, D={"forms": [IDSWEEP(1, 50), IDSWEEP(2, 60)]})
check("the proven owner keeps its driver when the other path is empty", len(w.alive) == 1 and not cons['driving_lost'])
w, b = builder(D={"ref_lines": [{"id": 2, "curve": LINE}]})
b.rl_map[2] = El(rev)
got = C.resolve(b, {"t": "refline", "elem_id": 2, "end": 0})
check("reference-line endpoint follows the source point", got == ("end", 1, (0., 0., 0.)))
check("no silent coplanar substitution",
      readback([Rf(1, "x"), Rf(2, "b")], hosts, made=None))
NS = types.SimpleNamespace
def trial(removed, lost, fails=0, refused=0, unv=0):
    return NS(doc=NS(Close=lambda save: None), report={
        "flex": {"locks_removed": removed, "types_refused": ['t'] * refused},
        "constraints": {"driving_lost": lost, "unverified": ['u'] * unv},
        "verify": {"issues": [{'severity': 'FAIL', 'what': 'Type "A": volume changed from 1.0000 to 2.0000 ft3.'}] * fails}})
auto = {"class": "LinearDimension", "locked": False,
        "refs": [{"t": "refline", "end": 0}, {"t": "rp"}]}
def select(first, second):
    saved = PK.build_family
    try:
        PK.build_family = lambda *args, **kw: second
        return PK._stand_in_fallback(None, {"dimensions": [auto]}, None, {}, first)
    finally:
        PK.build_family = saved
first = trial(1, [])
check("preserve driver ahead of lock count", select(first, trial(0, ["Width"])) is first)
first = trial(1, []); second = trial(0, [])
kept = select(first, second)
check('selector: fewer locks removed and nothing else worse: the second build', kept is second and kept.report['build_choice']['kept'] == 'with stand-ins'
      and 'without' in kept.report['build_choice'] and 'with' in kept.report['build_choice'])
first = trial(1, []); second = trial(0, [], unv=1)
check('selector: a relationship not established in the second build: the first is kept', select(first, second) is first
      and first.report['build_choice']['kept'] == 'without stand-ins')
first = trial(0, [], fails=3); second = trial(0, [])
check('selector: a measured difference in shape triggers the retry and the clean build wins', select(first, second) is second)
first = trial(0, [], fails=3); second = trial(0, [], fails=3, refused=1)
check('selector: the retry refuses a type: the first is kept', select(first, second) is first)
first = trial(0, []); first.report['verify']['issues'] = [{'severity': 'FAIL', 'what': 'An array whose number of members follows "N" was rebuilt as fixed copies.'},
                                                          {'severity': 'FAIL', 'what': 'Parameter "P": shared-parameter GUID differs (schedules and tags will not find it).'}]
check('selector: a driven array or a GUID difference does not trigger a retry', not PK.wants_retry(first.report) and select(first, trial(0, [])) is first)
# an unreadable extra curve next to a complete circle
w, sev, cons = run_dim(LOCK, {7: Form(Sketch=[El(half1()), El(half2()), El(Exception('cannot read'))])})
check('severity: complete circle plus an unreadable curve: locks made, NOT CHECKED', len(w.alive) == 2 and sev == 'NOT CHECKED')
w, b, rp_, made = radial([El(half1()), El(half2()), El(Exception('cannot read'))])
check('radius label: complete circle plus an unreadable curve: made, reported as not proven unique', made is True and getattr(b, 'unverified', None))

# ---------- the movement guard sees a circle ----------
class Circle(object):
    IsBound = False
    def __init__(self, cx): self.Center = P(cx, 0, 0); self.Radius = 1.0; self.Normal = P(0, 0, 1)
def pos(cx):
    w, b = builder({7: Form(Sketch=[El(Circle(cx))])})
    C.Arc = Circle
    C.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: [])
    b.doc.GetElement = lambda i: i
    C.eid = lambda i: id(i) if not isinstance(i, int) else i
    return dict((k[-1], v) for k, v in C.positions(b).items())
p0, p1 = pos(0.0), pos(0.05)
check('stand-in guard: an unbound circle is recorded (centre, radius, plane)', len(p0) == 3)
check('stand-in guard: a circle whose centre moved 0.05 ft is seen', C.moved(p0, p1) == 1 and C.moved(p0, pos(0.0)) == 0)

# ---------- D: the stand-in dimension guard ----------
before = {('rl', 1, 0): (0, 0, 0), ('sk', 2, 'Sketch', 9, 1): (1, 1, 0)}
check('stand-in: nothing moved', C.moved(before, dict(before)) == 0)
check('stand-in: a profile point moved', C.moved(before, {('rl', 1, 0): (0, 0, 0), ('sk', 2, 'Sketch', 9, 1): (1, 1.001, 0)}) == 1)
check('stand-in: a point disappeared', C.moved(before, {('rl', 1, 0): (0, 0, 0)}) == 1)

print('\n%d wrong' % bad)
sys.exit(1 if bad else 0)
