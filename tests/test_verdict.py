"""Offline tests of the verdict logic (no Revit needed): each deliberately introduced defect must get the
right severity, and nothing untested may come out as PASS.  Run:  python tests/test_verdict.py
These do NOT prove the measurements themselves - those need Revit (see TEST_REPORT.md)."""
import sys, os, types, copy

class _Any(types.ModuleType):
    __all__ = []
    def __getattr__(self, n):
        if n.startswith('__'):
            raise AttributeError(n)
        return type(n, (object,), {})
_mods = {}
for m in ('Autodesk', 'Autodesk.Revit', 'Autodesk.Revit.DB'):
    _mods[m] = sys.modules[m] = _Any(m)
    _mods[m].__path__ = []
_mods['Autodesk'].Revit = _mods['Autodesk.Revit']
_mods['Autodesk.Revit'].DB = _mods['Autodesk.Revit.DB']
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'lib'))
from rfd import verify

def conn(o=(1, 0, 0)):
    return {'domain': 'DomainPiping', 'radius': 0.25, 'origin': list(o), 'normal': [1, 0, 0], 'shape': 'Round',
            'system': 'Global', 'flow': 0}
def tp(vol=10.0, w=2.0):
    return {'volume': vol, 'solids': 1, 'bbox': [[0, 0, 0], [w, 1, 5]], 'connectors': [conn()],
            'nested': [{'family': 'Flange', 'type': 'Std', 'mirrored': False, 'origin': [1, 0, 0], 'bx': [1, 0, 0], 'bz': [0, 0, 1]}],
            'params': {'Width': w, 'Weight': 12.0}, 'texts': {'Model': 'A1'}, 'unread_params': [], 'geom_unread': 0}
def fp():
    return {'schema': 3, 'types_total': 2, 'combos': [2], 'combo_sets': [[1, 2]], 'types': {'A': tp(), 'B': tp(20.0, 4.0)},
            'param_facts': {'Model': {'instance': False, 'reporting': False, 'formula': None, 'shared': False, 'guid': None, 'builtin': False},
                            'Width': {'instance': False, 'reporting': False, 'formula': None, 'shared': False, 'guid': None, 'builtin': False},
                            'Weight': {'instance': False, 'reporting': False, 'formula': 'Width * 6', 'shared': True, 'guid': 'g-1', 'builtin': False}}}
def report(**kw):
    r = {'forms_ok': 3, 'forms_total': 3, 'forms_fail': [], 'nested_ok': 1, 'nested_total': 1, 'connectors_ok': 1,
         'connectors_total': 1, 'warnings': [], 'limits': [], 'formulas_fail': [], 'params_fail': [], 'assoc_fail': [],
         'nested_fail': [], 'nested_type_subst': [], 'connectors_fail': [], 'values_fail': [],
         'constraints': {'driving_lost': [], 'locks_lost': 0, 'sketch_skipped': 0, 'failed': []},
         'flex': {'driving_removed': [], 'locks_removed': 0, 'types_refused': [], 'remove_failed': []},
         'driving_params': ['Width'], 'expected': {'types': 2, 'connectors': 1, 'nested': 1},
         'combo_expected': [{'ids': [1, 2], 'base': 2, 'src': [1, 2]}]}
    for k, v in kw.items():
        if k in ('constraints', 'flex') and v is not None:
            r[k].update(v)
        else:
            r[k] = v
    return r

CASES = []
def case(name, want, ref=None, new=None, **rep):
    CASES.append((name, want, fp() if ref is None else ref, fp() if new is None else new, report(**rep)))
def mod(fn):
    f = fp(); fn(f); return f

case('identical', 'PASS')
# ---- never a false PASS
case('legacy package, no measurements', 'NOT CHECKED', ref=False)
case('no types measured', 'NOT CHECKED', ref={'schema': 2, 'types': {}, 'types_total': 0})
case('rebuilt family not measured', 'NOT CHECKED', new={'types': {}})
case('v0.2.1 package (old schema)', 'NOT CHECKED', ref=mod(lambda f: f.update(schema=1)))
case('source type unmeasured', 'NOT CHECKED', ref=mod(lambda f: f['types'].update(B={'error': 'x'})))
case('more types than tested', 'NOT CHECKED', ref=mod(lambda f: f.update(types_total=40)), new=mod(lambda f: f.update(types_total=40)))
case('constraints never ran', 'NOT CHECKED', constraints=None)
# ---- geometry
case('type missing', 'FAIL', new=mod(lambda f: f['types'].pop('B')))
case('type refused by Revit', 'FAIL', new=mod(lambda f: f['types'].update(B={'error': 'Constraints', 'refused': True})))
case('volume differs', 'FAIL', new=mod(lambda f: f['types']['B'].update(volume=18.0)))
case('does not flex (B same size as A)', 'FAIL', new=mod(lambda f: f['types'].update(B=tp())))
case('geometry shifted', 'FAIL', new=mod(lambda f: f['types']['A'].update(bbox=[[0.5, 0, 0], [2.5, 1, 5]])))
case('form not rebuilt', 'FAIL', forms_fail=['Extrusion 1: x'])
case('element deleted by Revit', 'FAIL', deleted_on_commit=["Can't make Extrusion [5]"])
# ---- connectors
case('connector missing', 'FAIL', new=mod(lambda f: f['types']['A'].update(connectors=[])))
case('connector radius', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].update(radius=0.5)))
case('connector moved', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].update(origin=[1.2, 0, 0])))
case('connector flipped', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].update(normal=[-1, 0, 0])))
case('connector system', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].update(system='SupplyHydronic')))
case('connector flow', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].update(flow=1)))
case('connector shape', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].update(shape='Rectangular')))
case('connector not created', 'FAIL', connectors_fail=['connector at [1,0,0]: x'], connectors_ok=0)
# ---- parameters
case('parameter missing', 'FAIL', new=mod(lambda f: f['param_facts'].pop('Weight')))
case('parameter not created', 'FAIL', params_fail=['Weight: x'])
case('shared GUID differs', 'FAIL', new=mod(lambda f: f['param_facts']['Weight'].update(guid='g-2')))
case('formula lost', 'FAIL', new=mod(lambda f: f['param_facts']['Weight'].update(formula=None)))
case('formula failed to set', 'FAIL', formulas_fail=['Weight = Width * 6 (x)'])
case('instance/type flipped', 'FAIL', new=mod(lambda f: f['param_facts']['Width'].update(instance=True)))
case('reporting flipped', 'FAIL', new=mod(lambda f: f['param_facts']['Width'].update(reporting=True)))
case('driving value differs', 'FAIL', new=mod(lambda f: f['types']['A']['params'].update(Width=2.5)))
case('association lost', 'FAIL', assoc_fail=['Radius -> Nominal Radius: cannot be associated'])
case('non-driving value differs', 'WARNING', new=mod(lambda f: f['types']['A']['params'].update(Weight=13.0)))
case('text value differs', 'WARNING', new=mod(lambda f: f['types']['A']['texts'].update(Model='B2')))
case('formula text differs', 'WARNING', new=mod(lambda f: f['param_facts']['Weight'].update(formula='Width * 6.0')))
# ---- constraints
case('driving dimension lost', 'FAIL', constraints={'driving_lost': ['Width (reference not found)']})
case('driving dimension removed by flex repair', 'FAIL', flex={'driving_removed': ['Width (blocked type B)']})
case('lock lost', 'WARNING', constraints={'locks_lost': 2})
case('lock removed by flex repair', 'WARNING', flex={'locks_removed': 1})
case('sketch dims skipped', 'WARNING', constraints={'sketch_skipped': 12})
# ---- nested
case('nested type substituted (builder)', 'FAIL', nested_type_subst=['Flange: type "Std" not found, "Other" used'])
case('nested type differs (measured)', 'FAIL', new=mod(lambda f: f['types']['A']['nested'][0].update(type='Other')))
case('nested family replaced', 'FAIL', new=mod(lambda f: f['types']['A']['nested'][0].update(family='Elbow')))
case('nested moved', 'FAIL', new=mod(lambda f: f['types']['A']['nested'][0].update(origin=[1, 0.3, 0])))
case('nested mirrored', 'FAIL', new=mod(lambda f: f['types']['A']['nested'][0].update(mirrored=True)))
case('nested missing', 'FAIL', new=mod(lambda f: f['types']['A'].update(nested=[])))
case('nested not placed', 'FAIL', nested_fail=['Flange: x'], nested_ok=0)
# ---- other
case('rebuilt a different way', 'WARNING', limits=['1 array(s) rebuilt as fixed geometry'])
case('builder warning', 'WARNING', warnings=['units: x'])
case('fail beats not-checked', 'FAIL', ref=mod(lambda f: f.update(schema=1)), forms_fail=['x'])

# ---- Codex review, 22 Dec: four gaps
def elec(f):
    for t in f['types'].values():
        t['connectors'][0].update(domain='DomainElectrical'); t['connectors'][0].pop('flow')
case('connector flow unreadable in original', 'NOT CHECKED', ref=mod(lambda f: f['types']['A']['connectors'][0].pop('flow')))
case('connector position unreadable in original', 'NOT CHECKED', ref=mod(lambda f: f['types']['A']['connectors'][0].pop('origin')))
case('connector position unreadable after rebuild', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].pop('origin')))
case('connector flow unreadable after rebuild', 'FAIL', new=mod(lambda f: f['types']['A']['connectors'][0].pop('flow')))
case('electrical connector has no flow: fine', 'PASS', ref=mod(elec), new=mod(elec))
case('driving value missing, parameter exists', 'FAIL', new=mod(lambda f: f['types']['A']['params'].pop('Width')))
case('non-driving value missing', 'WARNING', new=mod(lambda f: f['types']['A']['params'].pop('Weight')))
case('text value missing', 'WARNING', new=mod(lambda f: f['types']['A']['texts'].pop('Model')))
case('value missing, facts unreadable', 'NOT CHECKED', new=mod(lambda f: (f['types']['A']['params'].pop('Width'), f.update(param_facts=None))))
one = lambda nm: {'schema': 3, 'types_total': 1, 'combos': [2], 'combo_sets': [[1, 2]], 'types': {nm: tp()}, 'param_facts': fp()['param_facts']}
case('single type, wrong name', 'FAIL', ref=one('A'), new=one('Zzz'), expected={'types': 1, 'connectors': 1, 'nested': 1})
case('source without named type', 'PASS', ref=one('(default)'), new=one('Tank'), expected={'types': 1, 'connectors': 1, 'nested': 1})
# ---- live findings, 23 Dec
case('void not cutting (join/cut group missing)', 'FAIL', new=mod(lambda f: f.update(combos=[], combo_sets=[])))
case('join/cut not recorded in package', 'NOT CHECKED', ref=mod(lambda f: f.pop('combos')))
case('join/cut failed while rebuilding', 'FAIL', combos_fail=['join/cut of forms [1, 2]: x'])
case('loop split inside its own group', 'WARNING', new=mod(lambda f: f.update(combos=[3], combo_sets=[[1, 2, 9]])),
     combo_expected=[{'ids': [1, 2, 9], 'base': 2, 'src': [1, 2]}])
case('group larger than recorded', 'FAIL', new=mod(lambda f: f.update(combos=[3], combo_sets=[[1, 2, 9]])))
case('membership unknown, sizes equal', 'NOT CHECKED', combo_expected=None)
case('centring (EQ) constraint lost', 'FAIL', constraints={'eq_lost': ['equal (EQ) dimension: reference not found']})
# ---- Codex review, 24 Dec: a broken family must never be presented as verified
def rect(f):
    for t in f['types'].values():
        t['connectors'][0].update(shape='Rectangular', width=1.0, height=0.5, xdir=[0, 1, 0]); t['connectors'][0].pop('radius')
def two_groups(f):
    f.update(combos=[5, 11], combo_sets=[[1, 2, 3, 4, 5], list(range(10, 21))])
AT12 = [{'ids': [1, 2, 3, 4, 5], 'base': 5, 'src': [1, 2, 3, 4, 5]}, {'ids': list(range(10, 21)) + [30, 31], 'base': 11, 'src': list(range(10, 21))}]
case('1 round size unreadable in original, rebuilt doubled', 'NOT CHECKED', ref=mod(lambda f: f['types']['A']['connectors'][0].pop('radius')),
     new=mod(lambda f: f['types']['A']['connectors'][0].update(radius=0.5)))
case('1 round size unreadable after rebuild', 'NOT CHECKED', new=mod(lambda f: f['types']['A']['connectors'][0].pop('radius')))
case('1 rectangular: clean', 'PASS', ref=mod(rect), new=mod(rect))
case('1 rectangular width unreadable in original, rebuilt wrong', 'NOT CHECKED', ref=mod(lambda f: (rect(f), f['types']['A']['connectors'][0].pop('width'))),
     new=mod(lambda f: (rect(f), f['types']['A']['connectors'][0].update(width=3.0))))
case('1 rectangular rolled 90 degrees', 'FAIL', ref=mod(rect), new=mod(lambda f: (rect(f), f['types']['A']['connectors'][0].update(xdir=[0, 0, 1]))))
case('1 rectangular roll not recorded', 'NOT CHECKED', ref=mod(lambda f: (rect(f), f['types']['A']['connectors'][0].pop('xdir'))), new=mod(rect))
case('1 both overall sizes missing, volume present', 'NOT CHECKED', ref=mod(lambda f: f['types']['A'].update(bbox=[None, None])),
     new=mod(lambda f: f['types']['A'].update(bbox=[None, None])))
case('1 geometry of an element unreadable', 'NOT CHECKED', new=mod(lambda f: f['types']['A'].update(geom_unread=1)))
case('1 parameter value unreadable in original', 'NOT CHECKED', ref=mod(lambda f: f['types']['A'].update(unread_params=['Weight'])))
case('1 parameter value unreadable after rebuild', 'NOT CHECKED', new=mod(lambda f: (f['types']['A']['params'].pop('Weight'), f['types']['A'].update(unread_params=['Weight']))))
case('1 three types expected, two verified', 'NOT CHECKED', expected={'types': 3, 'connectors': 1, 'nested': 1})
case('1 two connectors expected per type, one verified', 'NOT CHECKED', expected={'types': 2, 'connectors': 2, 'nested': 1}, connectors_ok=2, connectors_total=2)
case('2 driving or EQ dimension to the template host unconfirmed', 'NOT CHECKED', constraints={'host_unverified': ['Width: face of the template host not found']})
def renw(f, a, b):
    for t, v in (('A', a), ('B', b)):
        f['types'][t]['params']['Width (family)'] = v; f['types'][t]['params'].pop('Width')
    f['param_facts']['Width (family)'] = f['param_facts'].pop('Width')
case('3 renamed driving parameter, same values', 'WARNING', new=mod(lambda f: renw(f, 2.0, 4.0)), param_rename={'Width': 'Width (family)'},
     limits=['parameter "Width" is named "Width (family)"'])
case('3 renamed driving parameter, wrong values', 'FAIL', new=mod(lambda f: renw(f, 4.0, 6.0)), param_rename={'Width': 'Width (family)'},
     limits=['parameter "Width" is named "Width (family)"'])
case('4 split landed in its own group', 'WARNING', ref=mod(two_groups),
     new=mod(lambda f: f.update(combos=[5, 13], combo_sets=[[1, 2, 3, 4, 5], sorted(list(range(10, 21)) + [30, 31])])), combo_expected=AT12)
case('4 split landed in the wrong group', 'FAIL', ref=mod(two_groups),
     new=mod(lambda f: f.update(combos=[7, 11], combo_sets=[[1, 2, 3, 4, 5, 30, 31], list(range(10, 21))])), combo_expected=AT12)
case('4 same sizes, different members', 'FAIL', new=mod(lambda f: f.update(combo_sets=[[1, 3]])))
small = lambda v: mod(lambda f: (f['types']['A'].update(volume=v), f['types']['B'].update(volume=v)))
case('4 small family, 4 % volume missing', 'FAIL', ref=small(0.024990), new=small(0.025980))
case('4 small family, repeat-measurement noise', 'PASS', ref=small(0.024990), new=small(0.024991))
case('constraints: reference plane not rebuilt', 'FAIL', constraints={'planes_failed': ['late reference planes: x']})
case('constraints: automatic dimensions not restored', 'NOT CHECKED', constraints={'auto_failed': ['3 of 27']})
# ---- Codex re-review, 24 Dec (second): incomplete measurements must never be certified
def unread_text(f, name):
    f['types']['A']['texts'].pop(name, None); f['types']['A'].setdefault('unread_params', []).append(name)
def empty_text(f):
    for t in f['types'].values():
        t['texts']['Manufacturer'] = ''
    f['param_facts']['Manufacturer'] = dict(f['param_facts']['Model'])
case('5 empty text in original, unreadable after rebuild', 'NOT CHECKED', ref=mod(empty_text), new=mod(lambda f: (empty_text(f), unread_text(f, 'Manufacturer'))))
case('5 unidentified read error after rebuild', 'NOT CHECKED', new=mod(lambda f: f['types']['A'].update(unread_params=['?'])))
case('5 numeric unset in original, unreadable after rebuild', 'NOT CHECKED', ref=mod(lambda f: f['types']['A']['params'].pop('Weight')),
     new=mod(lambda f: (f['types']['A']['params'].pop('Weight'), f['types']['A'].update(unread_params=['Weight']))))
case('5 an edge of the geometry unreadable in original', 'NOT CHECKED', ref=mod(lambda f: f['types']['A'].update(geom_unread=1)))
case('5 package measured without read-error records (schema 2)', 'NOT CHECKED', ref=mod(lambda f: f.update(schema=2)))
case('5 schema 2 with a real defect is still FAIL', 'FAIL', ref=mod(lambda f: f.update(schema=2)), new=mod(lambda f: f['types']['B'].update(volume=18.0)))
case('6 package groups disagree with the measured original', 'FAIL', ref=mod(lambda f: f.update(combo_sets=[[1, 3]])))
case('6 original group members not recorded', 'NOT CHECKED', ref=mod(lambda f: f.pop('combo_sets')))
case('7 driver deleted after it was made', 'FAIL', constraints={'driving_lost': ['Width (made, then deleted by Revit during a later step)']})
case('7 constraint could not be registered', 'NOT CHECKED', constraints={'unregistered': 1})
# ---- Codex review, 24 Dec (third)
def form(f, txt):
    f['param_facts']['Weight']['formula'] = txt
case('8 formula: changed quoted text', 'WARNING', ref=mod(lambda f: form(f, 'if(Width > 9000 mm, "Fire Alarm", "A1")')),
     new=mod(lambda f: form(f, 'if(Width > 9000 mm, "FireAlarm", "A1")')))
case('8 formula: only spacing around operators differs', 'PASS', ref=mod(lambda f: form(f, 'Width*6')), new=mod(lambda f: form(f, 'Width * 6')))
case('8 formula: space inside a name differs', 'WARNING', ref=mod(lambda f: form(f, 'Nominal Radius * 2')), new=mod(lambda f: form(f, 'NominalRadius * 2')))
case('9 schema 3 type without read-error fields', 'NOT CHECKED', ref=mod(lambda f: f['types']['A'].pop('unread_params')))
case('9 rebuilt type without read-error fields', 'NOT CHECKED', new=mod(lambda f: f['types']['B'].pop('geom_unread')))
case('9 package from a newer version', 'NOT CHECKED', ref=mod(lambda f: f.update(schema=9)))
case('9 driver unset in original, has a value after rebuild', 'FAIL', ref=mod(lambda f: f['types']['A']['params'].pop('Width')),
     new=mod(lambda f: f['types']['A']['params'].update(Width=99.0)))
case('9 other value unset in original, has a value after rebuild', 'WARNING', ref=mod(lambda f: f['types']['A']['params'].pop('Weight')))
# ---- arrays
case('array driven by a parameter, rebuilt as fixed copies', 'FAIL', arrays_driven=['Array'], limits=['1 array(s) rebuilt as fixed geometry'])
case('array whose state could not be read', 'NOT CHECKED', arrays_unknown=1, limits=['1 array(s) rebuilt as fixed geometry'])
case('a constraint reference that could not be confirmed', 'NOT CHECKED', constraints={'unverified': ['Radius: 1 curve(s) of the profile could not be read']})
case('lost driver and an unconfirmed reference: FAIL wins', 'FAIL', constraints={'unverified': ['x'], 'driving_lost': ['Radius (dimension inside a sketch)']})
case('lost driver stays FAIL when an array is counted elsewhere', 'FAIL', constraints={'driving_lost': ['Width (reference kind not supported)'], 'array_dims_skipped': 1})
case('stand-in dimension left out because it moved geometry', 'WARNING', constraints={'auto_moved': 1})
case('formula that could be read two ways', 'WARNING', formula_doubts=['formula of "A" contains the text "Gross-Net"'])
case('array, driver not recorded in the package', 'NOT CHECKED', arrays_unknown=1, limits=['1 array(s) rebuilt as fixed geometry'])
case('array with a fixed count', 'WARNING', limits=['1 array(s) rebuilt as fixed geometry'], constraints={'array_dims_skipped': 3})
def ren(f):
    f['param_facts']['Weight (family)'] = f['param_facts'].pop('Weight')
    for t in f['types'].values():
        t['params']['Weight (family)'] = t['params'].pop('Weight')
case('parameter renamed for a built-in clash', 'WARNING', new=mod(ren), param_rename={'Weight': 'Weight (family)'},
     limits=['parameter "Weight" is named "Weight (family)"'])
def bi(f, inst):
    f['param_facts']['Default Elevation'] = {'instance': inst, 'reporting': False, 'formula': None, 'shared': False, 'guid': None, 'builtin': True}
case('built-in instance/type set by template', 'WARNING', ref=mod(lambda f: bi(f, True)), new=mod(lambda f: bi(f, False)))

bad = 0
r = report(forms_fail=['Extrusion 1: x'])
got = verify.not_checked(r, 'The check itself stopped with an error: boom')['result']
bad += got != 'FAIL'
print('%-4s %-44s want FAIL        got %s' % ('ok' if got == 'FAIL' else 'BAD', 'check crashed after a recorded failure', got))
r = report()
got = verify.not_checked(r, 'boom')['result']
bad += got != 'NOT CHECKED'
print('%-4s %-44s want NOT CHECKED got %s' % ('ok' if got == 'NOT CHECKED' else 'BAD', 'check crashed, nothing recorded', got))
for name, want, ref, new, rep in CASES:
    if rep.get('constraints') is None:
        rep.pop('constraints')
    got = verify.verdict(rep, ref or None, new)['result']
    ok = got == want
    bad += not ok
    print('%-4s %-44s want %-11s got %s' % ('ok' if ok else 'BAD', name, want, got))
O = verify.overall
tests = [(O([]), 'NOT CHECKED'), (O(['PASS', 'PASS']), 'PASS'), (O(['PASS', 'WARNING']), 'WARNING'), (O(['WARN']), 'WARNING'),
         (O(['WARNING', 'NOT CHECKED']), 'NOT CHECKED'), (O(['NOT CHECKED', 'FAIL']), 'FAIL'), (O(['PASS', 'bogus']), 'NOT CHECKED')]
for got, want in tests:
    bad += got != want
print('overall() %s' % ('ok' if all(g == w for g, w in tests) else 'BAD'))
rep = report(limits=['x']); verify.verdict(rep, fp(), fp())
s = {'root': 'Tank', 'source_revit': '2026', 'target_revit': '2024', 'result': 'WARNING', 'families': {'Tank': rep}}
print('\n'.join(verify.summary_lines(s)))
print('\n%d cases, %d wrong' % (len(CASES) + len(tests) + 2, bad))
sys.exit(1 if bad else 0)
