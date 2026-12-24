"""Offline tests of the type-switch repair (no Revit needed): a labelled or EQ dimension is never removed, a
plain lock is tried first, and a repair that does not free every type is undone.  Run:  python tests/test_repair.py"""
import sys, os, types

class _Any(types.ModuleType):
    __all__ = []
    def __getattr__(self, n):
        if n.startswith('__'):
            raise AttributeError(n)
        return type(n, (object,), {})
for m in ('Autodesk', 'Autodesk.Revit', 'Autodesk.Revit.DB', 'System', 'System.Collections', 'System.Collections.Generic'):
    sys.modules[m] = _Any(m); sys.modules[m].__path__ = []
sys.modules['Autodesk'].Revit = sys.modules['Autodesk.Revit']
sys.modules['Autodesk.Revit'].DB = sys.modules['Autodesk.Revit.DB']
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'lib'))
from rfd import constraints as C


class World(object):
    """A fake family: `alive` constraint ids, and a rule that says whether the types switch."""
    def __init__(self, created, switches, cascade=None):
        self.created = created
        self.alive = set(c[0] for c in created)
        self.switches = switches            # f(alive) -> True when every type switches
        self.cascade = cascade or {}        # id -> other ids Revit deletes with it
        self.stack = []
        self.rolled_back = 0

class Group(object):
    def __init__(self, doc, name):
        self.w = doc.w
    def Start(self):
        self.w.stack.append(set(self.w.alive))
    def RollBack(self):
        self.w.alive = self.w.stack.pop(); self.w.rolled_back += 1
    def Assimilate(self):
        self.w.stack.pop()

class Doc(object):
    def __init__(self, w):
        self.w = w
    def GetElement(self, i):
        return object() if i in self.w.alive else None

class FM(object):
    CurrentType = None

class B(object):
    pass

def run(created, switches, cascade=None):
    w = World(created, switches, cascade)
    b = B(); b.doc = Doc(w); b.fm = FM(); b.created_constraints = created
    b.form_map = {}; b.rp_map = {}; b.rl_map = {}; b.inst_map = {}; b.extra_forms = {}
    failing = set(c[0] for c in created)
    C.DB.TransactionGroup = Group
    C.ElementId = lambda i: i
    C._switch_all = lambda bb: None if w.switches(w.alive) else ('T', failing, 'refused')
    C._switch_one = lambda bb, t: None if w.switches(w.alive) else 'refused'
    def delete_checked(bb, cid, protected, name):
        gone = set([cid]) | set(w.cascade.get(cid, []))
        if gone & protected:
            return False, 'would also delete protected'
        w.alive -= gone
        return True, None
    C._delete_checked = delete_checked
    C.txn.run = lambda doc, name, fn, h=None: (True, None)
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

A = lambda **k: dict({'class': 'LinearDimension', 'view': None, 'label': None, 'locked': False, 'equal': 'False',
                      'refs': [{'t': 'refline'}, {'t': 'rp'}]}, **k)
check('automatic: line end to plane, read as unlocked', C._is_auto(A()))
check('not automatic: lock state unreadable', not C._is_auto(A(locked=None)))
check('not automatic: two planes only', not C._is_auto(A(refs=[{'t': 'rp'}, {'t': 'rp'}])))
check('not automatic: has a view', not C._is_auto(A(view='Front')))
check('not automatic: locked', not C._is_auto(A(locked=True)))
print('\n%d wrong' % bad)
sys.exit(1 if bad else 0)
