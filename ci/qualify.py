"""Manual candidate job. Never upload the workspace or retain credentials."""
import base64
import csv
from hashlib import sha256
import json
import os
import platform
import urllib.request
from pathlib import Path
import stat
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import unicodedata
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = json.loads((ROOT/'ci/archives.json').read_bytes())
WINDOWS = os.name == 'nt'
PLATFORM = 'win' if WINDOWS else 'linux'
ABI = f'cp3{sys.version_info.minor}'
NAME = 'qiujing_geo_eval-0.1.0'
PIN = 'c86d046eefbc47b71c9a1121550d5129d87c1b7b41d1c2e2094a5b9c98e17123'


def command(*args, cwd=ROOT, expected=0):
    result = subprocess.run(args, cwd=cwd)
    if result.returncode != expected:
        raise SystemExit(f'{args[0]} returned {result.returncode}, expected {expected}')


def check(names, category):
    keys = set()
    for name in names:
        key = unicodedata.normalize('NFKC', name).casefold()
        assert key not in keys and ':' not in key and '\\' not in key
        assert all(part and not part.startswith('.') for part in key.split('/'))
        keys.add(key)
    assert sorted(names) == FILES[category]


def inspect(wheel):
    with zipfile.ZipFile(wheel) as z:
        check(z.namelist(), 'wheel')
        assert z.testzip() is None
        for item in z.infolist():
            assert stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG)
        data = {name: z.read(name) for name in z.namelist()}
    prefix = NAME + '.dist-info/'
    record = prefix + 'RECORD'
    rows = list(csv.reader(data[record].decode().splitlines()))
    assert sorted(n for n, _, _ in rows) == sorted(data)
    for name, digest, size in rows:
        if name == record:
            assert not size and not digest
            continue
        raw = data[name]
        assert len(raw) == int(size)
        assert digest == 'sha256=' + base64.urlsafe_b64encode(sha256(raw).digest()).decode().rstrip('=')
        if name.startswith('geo_eval/'):
            assert raw == (ROOT/'src'/name).read_bytes()
        if '/licenses/' in name:
            assert raw == (ROOT/Path(name).name).read_bytes()
    assert b'geo-eval=geo_eval.cli:main' in data[prefix+'entry_points.txt'].replace(b' ', b'')
    assert sha256(data['geo_eval/contract/geo-eval-contract.schema.json']).hexdigest() == PIN
    return data


def match_artifacts(store):
    lines = (ROOT/'ci/SHA256.txt').read_text('ascii').splitlines()
    expected = dict(line.split('  ')[::-1] for line in lines)
    wheel = NAME+'-py3-none-any.whl'
    assert len(lines) == len(expected) == 2 and set(expected) == {wheel, NAME+'.tar.gz'}
    for name, pin in expected.items():
        actual = sha256((store/name).read_bytes()).hexdigest()
        print(name, 'expected', pin, 'actual', actual, flush=True)
        if actual != pin:
            raise ValueError('Artifact differs from the reviewed candidate')
    lock = (ROOT/'locks/release.lock').read_text('ascii').strip()
    assert lock == 'qiujing-geo-eval==0.1.0 --hash=sha256:'+expected[wheel]


def bootstrap(store):
    filename = 'pip-26.3-py3-none-any.whl'
    url = ('https://files.pythonhosted.org/packages/07/25/'
           'ee8c38ae72d66b844ce8eb9711ba905dba21ca1a8a0c960057c41cd23337/' + filename)
    path = store/filename
    pin = 'f3b60b20ffaadd4415ed7957212a38ac63fa4c5fa375bd0f4a797777940fad13'
    assert (ROOT/'locks/pip.lock').read_text('ascii').strip() == 'pip==26.3 --hash=sha256:'+pin
    if not path.exists():
        with urllib.request.urlopen(url, timeout=60) as response:
            assert response.url == url and response.status == 200
            data = response.read(1950952)
        assert len(data) == 1950951 and sha256(data).hexdigest() == pin
        with path.open('xb') as stream:
            stream.write(data)
    assert sha256(path.read_bytes()).hexdigest() == pin
    return path


def prepare(tmp, reviewed_store=None):
    if not sys.flags.isolated or sys.flags.optimize:
        raise RuntimeError('Use an isolated interpreter with assertions enabled')
    assert tmp.is_absolute() and not tmp.is_relative_to(ROOT)
    assert sys.implementation.name == 'cpython' and sys.version_info[:3] == (3, 14, 11)
    assert (platform.system(), platform.machine().lower()) in {('Windows', 'amd64'), ('Linux', 'x86_64')}
    assert not sysconfig.get_config_var('Py_GIL_DISABLED')
    print(platform.platform(), sys.executable, sys.version, flush=True)
    os.environ.pop('PYTHONPATH', None)
    os.environ.pop('PYTHONHOME', None)
    check(FILES['build'], 'build')
    tree = tmp/'tree'
    for name in FILES['build']:
        p = ROOT/name
        assert p.is_file() and p.stat().st_nlink == 1
        for part in (p, *p.parents):
            assert not part.is_symlink() and not part.is_junction()
            assert not getattr(part.lstat(), 'st_file_attributes', 0) & 1024
        (tree/name).parent.mkdir(parents=True, exist_ok=True)
        (tree/name).write_bytes(p.read_bytes())
    paths = []
    for role in ('builder', 'source', 'runtime'):
        env = tmp/role
        command(sys.executable, '-IB', '-m', 'venv', '--without-pip', env)
        paths.append(env/('Scripts/python.exe' if WINDOWS else 'bin/python'))
    builder, source, python = paths
    store = tmp/'wheels'
    store.mkdir()
    locks = ROOT/'locks'
    runlock = locks/f'{PLATFORM}-{ABI}.lock'
    if reviewed_store is not None:
        for p in reviewed_store.glob('*.whl'):
            (store/p.name).write_bytes(p.read_bytes())
        assert (store/'pip-26.3-py3-none-any.whl').is_file()
    pipfile = bootstrap(store)

    def pip_command(exe, *args):
        cmd = "import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('pip',run_name='__main__')"
        command(exe, '-IB', '-c', cmd, pipfile, '--isolated', '--disable-pip-version-check', '--no-cache-dir', *args, cwd=tmp)

    flags = ['install', '--no-index', '--require-hashes', '--only-binary=:all:', '--find-links', store]
    if reviewed_store is None:
        pip_command(builder, 'download', '--only-binary=:all:',
                    '--require-hashes', '--dest', store, '-r', locks/'build.lock', '-r', runlock)
    pip_command(builder, *flags, '-r', locks/'build.lock')
    os.environ['SOURCE_DATE_EPOCH'] = '1797465600'
    command(builder, '-IB', '-c', "import flit_core.buildapi as b; b.build_sdist('../wheels'); b.build_wheel('../wheels')", cwd=tree)
    archive = store/(NAME+'.tar.gz')
    wheel = store/(NAME+'-py3-none-any.whl')
    match_artifacts(store)
    direct = inspect(wheel)
    other = tmp/'other'
    with tarfile.open(archive) as tar:
        check(tar.getnames(), 'sdist')
        for member in tar:
            assert member.isfile()
            name = member.name.split('/', 1)[1]
            data = tar.extractfile(member).read()
            assert data == (direct[NAME+'.dist-info/METADATA'] if name == 'PKG-INFO' else (tree/name).read_bytes())
            (other/name).parent.mkdir(parents=True, exist_ok=True)
            (other/name).write_bytes(data)
    command(builder, '-IB', '-c', "import flit_core.buildapi as b; b.build_wheel('..')", cwd=other)
    assert direct == inspect(tmp/wheel.name)
    if wheel.read_bytes() != (tmp/wheel.name).read_bytes():
        raise ValueError('Rebuilt wheel differs')
    pip_command(source, *flags, '-r', runlock)
    pip_command(source, 'check')
    pip_command(python, *flags, '-r', runlock, '-r', locks/'release.lock')
    pip_command(python, 'check')
    cli = python.parent/('geo-eval.exe' if WINDOWS else 'geo-eval')
    command(cli, '--help', cwd=tmp)
    version = subprocess.check_output([cli, '--version'], cwd=tmp)
    assert version.strip() == b'geo-eval 0.1.0'
    print('CLI version', version.strip(), flush=True)
    command(python, '-IB', '-c', 'from geo_eval.contract import schema; schema._load()', cwd=tmp)
    workspace = tmp/'04-M2-Test-Workspace'
    if WINDOWS:
        workspace.mkdir(mode=0o700, exist_ok=True)
    else:
        result = subprocess.run([cli, '--workspace', tmp, '--json', 'validate', '--bundle', 'missing'],
                                cwd=tmp, capture_output=True)
        print('Linux storage', result.returncode, result.stdout)
        assert result.returncode == 4 and json.loads(result.stdout)['diagnostics'][0]['code'] == 'unsafe_path'
    return source, python, workspace


def main(tmp):
    source, python, workspace = prepare(tmp)
    failures = []
    for mode, exe in [('source', source), ('installed', python)]:
        print('::group::'+mode, flush=True)
        rc = subprocess.call([exe, '-IB', '-X', 'utf8', '-u', ROOT/'ci/regression.py', mode, '--workspace', workspace], cwd=tmp)
        print('::endgroup::', flush=True)
        if rc:
            failures.append(mode)
    if WINDOWS:
        command(python, '-IB', '-X', 'utf8', ROOT/'ci/bulk_links.py', workspace, cwd=tmp)
    if failures:
        raise SystemExit('Failed regression: '+str(failures))


if __name__ == '__main__':
    parent = os.environ['QUALIFICATION_PARENT'] if WINDOWS else None
    with tempfile.TemporaryDirectory(dir=parent) as name:
        main(Path(name))
