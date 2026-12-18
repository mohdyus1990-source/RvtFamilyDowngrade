# RvtFamilyDowngrade - pick the family template in the TARGET Revit that matches the exported family.
import os

HOST_SUFFIX = {1: ' wall based', 2: ' floor based', 3: ' ceiling based', 4: ' roof based', 5: ' face based'}


def _roots(app):
    roots = []
    for r in [r'C:\ProgramData\Autodesk\RVT %s\Family Templates' % app.VersionNumber, app.FamilyTemplatePath]:
        if r and os.path.isdir(r) and r not in roots:
            roots.append(r)
    return roots


def is_imperial(unit_id):
    u = (unit_id or '').lower()
    return ('inch' in u) or ('feet' in u) or ('foot' in u)


def pick(app, data):
    """Returns (template_path, generic_fallback_used)."""
    imperial = is_imperial(data.get('length_unit'))
    sub = 'English-Imperial' if imperial else 'English'
    prefix = '' if imperial else 'Metric '
    host = HOST_SUFFIX.get(data.get('hosting') or 0, '')
    cat = data.get('category') or 'Generic Model'
    cands = [(prefix + cat + host, False), (prefix + cat, False),
             (prefix + 'Generic Model' + host, True), (prefix + 'Generic Model', True)]
    roots = _roots(app)
    for nm, generic in cands:
        for r in roots:
            p = os.path.join(r, sub, nm + '.rft')
            if os.path.exists(p):
                return p, generic
    for nm, generic in cands:
        for r in roots:
            for dp, dn, fns in os.walk(r):
                for fn in fns:
                    if fn.lower() == (nm + '.rft').lower():
                        return os.path.join(dp, fn), generic
    raise Exception('No family template found for "%s" under %s' % (cat, roots))
