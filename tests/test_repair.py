"""Offline tests of the type-switch repair (no Revit needed): a labelled or EQ dimension is never removed, a
plain lock is tried first, and a repair that does not free every type is undone.  Run:  python tests/test_repair.py"""
import sys, os, types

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
import builtins
def _unstub(mod):
    """The stub answers every name, so ensure_db_names also replaces Python built-ins: put those back."""
    for n in dir(builtins):
        if n in mod.__dict__ and mod.__dict__[n] is not getattr(builtins, n):
            mod.__dict__[n] = getattr(builtins, n)
_unstub(C)


class World(object):
    """A fake family: `alive` element ids, a rule that says whether the types switch, and what Revit deletes
    together with an element."""
    def __init__(self, created, switches, cascade=None):
        self.created = created
        self.alive = set(c[0] for c in created)
        self.switches = switches            # f(alive) -> True when every type switches
        self.cascade = cascade or {}        # id -> other ids Revit deletes with it
        self.stack = []

class Group(object):
    def __init__(self, doc, name):
        self.w = doc.w
    def Start(self):
        self.w.stack.append(set(self.w.alive))
    def RollBack(self):
        self.w.alive = self.w.stack.pop()
    def Assimilate(self):
        self.w.stack.pop()

class Id(object):
    def __init__(self, v):
        self.Value = v

class Doc(object):
    def __init__(self, w):
        self.w = w
    def GetElement(self, i):
        return object() if i in self.w.alive else None
    def Delete(self, i):
        gone = set([i]) | set(self.w.cascade.get(i, []))
        gone &= self.w.alive
        self.w.alive -= gone
        return [Id(k) for k in gone]

class FM(object):
    CurrentType = None

class B(object):
    pass

def fake_run(doc, name, fn, h=None):
    """Like txn.run: the function runs in a transaction that is rolled back when it raises."""
    keep = set(doc.w.alive)
    try:
        return fn(), None
    except Exception as ex:
        doc.w.alive = keep
        return None, str(ex)

def world(created, switches=lambda alive: True, cascade=None):
    w = World(created, switches, cascade)
    b = B(); b.doc = Doc(w); b.fm = FM(); b.created_constraints = list(created); b.created_src = {}
    b.form_map = {}; b.rp_map = {}; b.rl_map = {}; b.inst_map = {}; b.extra_forms = {}
    failing = set(c[0] for c in created)
    C.DB.TransactionGroup = Group
    C.ElementId = lambda i: i
    C.eid = lambda i: i.Value if hasattr(i, 'Value') else i
    C._switch_all = lambda bb: None if w.switches(w.alive) else ('T', failing, 'refused')
    C._switch_one = lambda bb, t: None if w.switches(w.alive) else 'refused'
    C.txn.run = fake_run
    return w, b

def run(created, switches, cascade=None):
    """The production repair, with the production deletion helper."""
    w, b = world(created, switches, cascade)
    C.flex_repair(b)
    return w, b.flex

bad = 0
def check(name, cond):
    global bad
    bad += not cond
    print('%-4s %s' % ('ok' if cond else 'BAD', name))

# created tuples: (id, label or False, refs, converted)
LAB, PLAIN, EQ = (1, 'Width', set(), True), (2, False, set(), False), (3, 'EQ centring dimension', set(), False)

w, f = run([LAB, PLAIN], lambda alive: 2 not in alive)
check('plain lock removed, converted labelled dimension kept', w.alive == {1} and f['locks_removed'] == 1 and not f['driving_removed'])

w, f = run([LAB, PLAIN], lambda alive: 1 not in alive)
check('only the driver would free the type: nothing removed, type reported', w.alive == {1, 2} and f['locks_removed'] == 0
      and f['types_refused'] and not f['driving_removed'])

w, f = run([EQ, PLAIN], lambda alive: 3 not in alive)
check('only the EQ would free the type: nothing removed', w.alive == {3, 2} and f['types_refused'] and not f.get('eq_removed'))

w, f = run([LAB, PLAIN], lambda alive: 2 not in alive, cascade={2: [1]})
check('plain lock whose deletion takes a driver with it is refused', w.alive == {1, 2} and f['types_refused'])

P4, P5 = (4, False, set(), True), (5, False, set(), False)
w, f = run([LAB, P4, P5], lambda alive: 4 not in alive and 5 not in alive)
check('two plain locks needed: both removed, driver kept', w.alive == {1} and f['locks_removed'] == 2)

w, f = run([LAB, P4, P5], lambda alive: 4 not in alive and 5 not in alive and 1 not in alive)
check('plain locks are not enough: all of them restored', w.alive == {1, 4, 5} and f['locks_removed'] == 0 and f['types_refused'])

w, f = run([LAB, PLAIN], lambda alive: True)
check('nothing refused: nothing touched', w.alive == {1, 2} and f['locks_removed'] == 0 and not f['types_refused'])

# ---- a loss found in the pass before the join must still be in the final report, once
w, b = world([LAB])
b.doc.FamilyCreate = object()
b.D = {"dimensions": [{"id": 9, "label": "Width"}]}
b.created_src = {1: 9}
b.pre_built = {9}
b.pre_rep = {"dims_ok": 1, "labels_ok": 1}; b.pre_raw = {"dims_ok": 1, "labels_ok": 1}
w.alive.remove(1)
C.audit(b, b.pre_rep)
final = C.rebuild(b)
C.audit(b, final)
check('driver lost before the join is in the final report, once, and not counted as rebuilt',
      len(b.pre_rep["driving_lost"]) == 1 and len(final["driving_lost"]) == 1 and final["labels_ok"] == 0)
w, b = world([EQ])
b.doc.FamilyCreate = object(); b.D = {"dimensions": [{"id": 9, "equal": "True"}]}; b.created_src = {3: 9}
b.pre_built = {9}; b.pre_rep = {"dims_ok": 1, "eq_ok": 1}; b.pre_raw = {"dims_ok": 1, "eq_ok": 1}
w.alive.remove(3)
C.audit(b, b.pre_rep); final = C.rebuild(b); C.audit(b, final)
check('EQ lost before the join is in the final report, once', len(final["eq_lost"]) == 1 and final["eq_ok"] == 0)
# two labelled dimensions made before the join, one lost: one is still counted (not zero)
LAB2 = (11, 'Depth', set(), False)
w, b = world([LAB, LAB2])
b.doc.FamilyCreate = object(); b.D = {"dimensions": [{"id": 9, "label": "Width"}, {"id": 10, "label": "Depth"}]}
b.created_src = {1: 9, 11: 10}; b.pre_built = {9, 10}
b.pre_rep = {"dims_ok": 2, "labels_ok": 2}; b.pre_raw = {"dims_ok": 2, "labels_ok": 2}
w.alive.remove(1)
C.audit(b, b.pre_rep); final = C.rebuild(b); C.audit(b, final)
check('two labels before the join, one lost: one loss, one still counted',
      len(final["driving_lost"]) == 1 and final["labels_ok"] == 1 and final["dims_ok"] == 1)
w, b = world([LAB, PLAIN])
b.doc.FamilyCreate = object(); b.D = {"dimensions": []}; b.pre_built = set(); b.pre_rep = {}
w.alive.remove(2)
final = C.rebuild(b); C.audit(b, final)
check('plain lock lost: one loss, no driver loss', final["locks_lost"] == 1 and not final["driving_lost"])

P6, P7 = (6, False, set(), False), (7, False, set(), False)
w, f = run([LAB, P6, P7], lambda alive: 6 not in alive, cascade={6: [7]})
check('a plain lock that takes another plain lock with it: both counted', w.alive == {1} and f['locks_removed'] == 2)

# ---- the retry that removes automatic dimensions must not take anything else with it
w, b = world([LAB, (102, False, set(), False)], cascade={102: [1]})
res, err = C._drop_autos(b, [102])
check('retry: removing an automatic dimension that would take a driver is rolled back', err is not None and w.alive == {1, 102})
w, b = world([LAB, (102, False, set(), False), (104, False, set(), False)], cascade={102: [104]})
res, err = C._drop_autos(b, [102, 104])
check('retry: automatic dimensions that go together are removed', err is None and w.alive == {1})

# ---- audit: a constraint that vanished after it was made is a recorded loss
w, b = world([LAB, PLAIN, EQ])
w.alive -= {1, 3, 2}
rep = {'locks_lost': 0, 'driving_lost': [], 'eq_lost': []}
C.audit(b, rep); C.audit(b, rep)
check('audit: lost driver, EQ and lock each recorded once', len(rep['driving_lost']) == 1 and len(rep['eq_lost']) == 1 and rep['locks_lost'] == 1)
w, b = world([LAB, PLAIN]); w.alive -= {2}; b.removed_by_repair = {2}
rep = {'locks_lost': 0, 'driving_lost': [], 'eq_lost': []}
C.audit(b, rep)
check('audit: a lock removed by the repair is not counted twice', rep['locks_lost'] == 0)

# ---- registration: a driver is protected even when its details cannot be read
class Label(object):
    class Definition(object):
        Name = 'Width'
class BadRefs(object):
    Id = Id(55)
    FamilyLabel = Label()
    @property
    def References(self):
        raise Exception('cannot read')
w, b = world([])
b._cur_dim = 9
C._record(b, BadRefs(), True)
check('register: label kept when its references cannot be read', b.created_constraints == [(55, 'Width', set(), False)]
      and 55 in C._protected_ids(b, b.created_constraints))
class NoId(object):
    @property
    def Id(self):
        raise Exception('gone')
w, b = world([PLAIN], lambda alive: 2 not in alive)
C._record(b, NoId(), True)
C.flex_repair(b)
check('register: when a constraint cannot be registered, no lock is removed', w.alive == {2} and b.flex['types_refused'] and b.flex['locks_removed'] == 0)

A = lambda **k: dict({'class': 'LinearDimension', 'view': None, 'label': None, 'locked': False, 'equal': 'False',
                      'refs': [{'t': 'refline', 'end': 0}, {'t': 'rp'}]}, **k)
check('automatic: line end to plane, read as unlocked', C._is_auto(A()))
check('not automatic: lock state unreadable', not C._is_auto(A(locked=None)))
check('not automatic: the whole reference line, not an end', not C._is_auto(A(refs=[{'t': 'refline', 'end': None}, {'t': 'rp'}]))
      and not C._is_auto(A(refs=[{'t': 'refline'}, {'t': 'rp'}])))
check('not automatic: two planes only', not C._is_auto(A(refs=[{'t': 'rp'}, {'t': 'rp'}])))
check('not automatic: has a view', not C._is_auto(A(view='Front')))
check('not automatic: locked', not C._is_auto(A(locked=True)))
from rfd import builder as _B
_unstub(_B)
Builder = _B.Builder
bb = Builder.__new__(Builder); bb.report = {'param_rename': {'Voltage': 'Voltage (family)'}}
bb.src_param_names = {'Voltage', 'Voltage Drop', 'Width', 'Table'}
F = lambda f: bb._formula_for_here(f)[0]
check('formula: reference rewritten', F('Voltage * 2') == '[Voltage (family)] * 2')
check('formula: longer name left alone', F('Voltage Drop + Voltage') == 'Voltage Drop + [Voltage (family)]')
check('formula: quoted text left alone', F('if(Voltage > 0 V, "Voltage", "Off")') == 'if([Voltage (family)] > 0 V, "Voltage", "Off")')
check('formula: lookup column names left alone', F('size_lookup(Table, "Voltage", 0 V, Width)') == 'size_lookup(Table, "Voltage", 0 V, Width)')
check('formula: already bracketed', F('[Voltage] / 3') == '[Voltage (family)] / 3')
reuse = lambda src, formula, op='* 2': _B.size_formula_matches(src, formula, op == '* 2')
check('connector link: same parameter reused', reuse('Nominal Radius', 'Nominal Radius * 2') and reuse('Nominal Radius', '2*[Nominal Radius]'))
check('connector link: a different parameter is not reused', not reuse('Nominal Radius', 'NominalRadius * 2')
      and not reuse('Nominal Radius', 'nominal radius * 2') and not reuse('Nominal Radius', 'Nominal Radius 2 * 2'))
check('connector link: divide form', reuse('Main Diameter', '[Main Diameter] / 2', '/ 2') and not reuse('Main Diameter', 'Main Diameter * 2', '/ 2'))
# ---- formulas are set after the formulas they read
class FP(object):
    def __init__(self, n):
        self.Id = n
        self.Definition = type('D', (object,), {'Name': n})
bb2 = Builder.__new__(Builder); bb2.report = {}
names = ['Hub Radius', 'Hub Diameter', 'Nominal Diameter', 'Nominal Radius', 'Tick Size', 'Flange Outside Diameter']
bb2.src_param_names = set(names)
fps = dict((n, FP(n)) for n in names)
bb2.param_by_src = fps
bb2.formulas = [(fps['Hub Radius'], 'Hub Diameter / 2'), (fps['Tick Size'], 'Flange Outside Diameter * 0.4'),
                (fps['Hub Diameter'], 'size_lookup(Table, "HDia", 1.08 * Nominal Diameter, Nominal Diameter)'),
                (fps['Flange Outside Diameter'], 'size_lookup(Table, "FOD", 1.24 * Nominal Diameter, Nominal Diameter)'),
                (fps['Nominal Diameter'], 'Nominal Radius * 2')]
order = [fp.Id for fp, f in bb2.formulas_in_order()]
pos = dict((n, i) for i, n in enumerate(order))
check('formulas: a formula is set after the formulas it reads', len(order) == 5 and pos['Nominal Diameter'] < pos['Hub Diameter'] < pos['Hub Radius']
      and pos['Nominal Diameter'] < pos['Flange Outside Diameter'] < pos['Tick Size'])
bb2.formulas = [(fps['Hub Radius'], 'Hub Diameter / 2'), (fps['Hub Diameter'], 'Hub Radius * 2')]
check('formulas: a cycle does not hang, and is reported', len(bb2.formulas_in_order()) == 2 and bb2.report.get('formula_doubts'))
# one reading for dependencies and for renaming
T = Builder.__new__(Builder); T.report = {'param_rename': {'2': '2 (family)', 'Net': 'Net (family)'}}
T.src_param_names = {'2', 'Flow', 'Gross-Net', 'Gross', 'Net', 'V', '2nd Width'}
check('formula: a number is not the parameter named "2"', T.formula_refs('Flow / 2') == {'Flow'} and T._formula_for_here('Flow / 2')[0] == 'Flow / 2')
check('formula: the parameter named "2" in brackets is one', T.formula_refs('Flow / [2]') == {'Flow', '2'} and T._formula_for_here('Flow / [2]')[0] == 'Flow / [2 (family)]')
check('formula: Gross-Net read the same with and without spaces', T.formula_refs('Gross-Net') == {'Gross', 'Net'} == T.formula_refs('Gross - Net'))
check('formula: [Gross-Net] is the one parameter', T.formula_refs('[Gross-Net] * 2') == {'Gross-Net'})
check('formula: the two readings of Gross-Net are flagged', T.formula_doubts('Gross-Net') == ['Gross-Net'] and not T.formula_doubts('[Gross-Net]') and not T.formula_doubts('Gross - Net'))
check('formula: a parameter named "2" raises no doubt about a plain number', T.formula_doubts('Flow / 2') == [] and T.formula_doubts('Flow / 2 + Gross-Net') == ['Gross-Net'])
check('formula: renaming follows the same reading', T._formula_for_here('Gross-Net')[0] == 'Gross-[Net (family)]')
check('formula: a unit after a number is not a parameter', T.formula_refs('if(Flow > 0 V, 1, 2)') == {'Flow'} and T.formula_refs('V * 2') == {'V'})
check('formula: an inch mark does not start quoted text', T.formula_refs('Flow + 6" + Net') == {'Flow', 'Net'})
check('formula: a name that starts with a digit', T.formula_refs('2nd Width / 2') == {'2nd Width'})
check('formulas: a name inside quotes is not a dependency', bb2.formula_refs('if(Tick Size > 1, "Hub Radius", "x")') == set(['Tick Size']))
print('\n%d wrong' % bad)
sys.exit(1 if bad else 0)
