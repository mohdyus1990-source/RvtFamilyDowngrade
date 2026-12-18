# RvtFamilyDowngrade - zip / unzip / find export packages.
import os, json, shutil, zipfile


def is_package(folder):
    p = os.path.join(folder, 'manifest.json')
    if not os.path.exists(p):
        return False
    try:
        with open(p, encoding='utf-8') as fh:
            return json.load(fh).get('tool') == 'RvtFamilyDowngrade'
    except Exception:
        return False


def zip_package(pkg_dir):
    """Write <pkg_dir>.zip next to the folder. Returns the zip path."""
    base = pkg_dir.rstrip('\\/')
    if os.path.exists(base + '.zip'):
        os.remove(base + '.zip')
    return shutil.make_archive(base, 'zip', root_dir=os.path.dirname(base), base_dir=os.path.basename(base))


def unzip_package(zip_path):
    """Extract a package zip next to itself and return the package folder."""
    dest = os.path.splitext(zip_path)[0] + '_unzipped'
    root = os.path.realpath(dest)
    with zipfile.ZipFile(zip_path) as z:
        for n in z.namelist():
            target = os.path.realpath(os.path.join(dest, n))
            if not (target == root or target.startswith(root + os.sep)):
                raise Exception('Unsafe path inside zip: %s' % n)
        z.extractall(dest)
    found = find_packages(dest)
    if not found:
        raise Exception('No RvtFamilyDowngrade package inside %s' % zip_path)
    return found[0]


def find_packages(folder, depth=3):
    found = []
    base = folder.rstrip('\\/').count(os.sep)
    for dp, dn, fns in os.walk(folder):
        if dp.count(os.sep) - base >= depth:
            dn[:] = []
        if 'manifest.json' in fns and is_package(dp):
            found.append(dp)
            dn[:] = []
    return sorted(found)
