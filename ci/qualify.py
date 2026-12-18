"""Manual candidate job. Never upload the workspace or retain credentials."""
import base64
import csv
from hashlib import sha256
import json
import os
import platform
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


def check_runtime(version, gil_disabled):
    if not sys.flags.isolated or sys.flags.optimize:
        raise RuntimeError('Use an isolated interpreter with assertions enabled')
    if sys.implementation.name != 'cpython' or version != (3, 14, 11) or gil_disabled:
        raise RuntimeError('Expected CPython 3.14.11 standard GIL')
    assert sys.maxsize == 2**63 - 1
    assert (platform.system(), platform.machine().lower()) in {('Windows', 'amd64'), ('Linux', 'x86_64')}


def wheelhouse(source, store):
    """Copy only the seven approved platform wheels into a new private directory."""
    pins = json.loads((ROOT/'ci/bootstrap.json').read_bytes())
    wanted = {name: pin for name, pin in pins.items()
              if name.endswith('.whl') and pin['target'] in ('all', PLATFORM)}
    assert len(wanted) == 7 and source.is_absolute()
    assert source.resolve() == source and not source.is_relative_to(ROOT)
    assert {p.name for p in source.iterdir()} == set(wanted)
    store.mkdir()
    for name, pin in wanted.items():
        p = source/name
        info = p.lstat()
        assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1
        assert not getattr(info, 'st_file_attributes', 0) & 1024
        assert info.st_size == pin['size']
        data = p.read_bytes()
        if sha256(data).hexdigest() != pin['sha256']:
            raise ValueError('Unapproved wheel: '+name)
        with (store/name).open('xb') as f:
            f.write(data)
        with zipfile.ZipFile(store/name) as z:
            seen = set()
            for entry in z.infolist():
                key = unicodedata.normalize('NFKC', entry.filename).casefold()
                assert key not in seen and ':' not in key and '\\' not in key
                assert all(x not in ('', '.', '..') for x in key.rstrip('/').split('/'))
                seen.add(key)
                kind = stat.S_IFMT(entry.external_attr >> 16)
                assert kind in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)
            assert z.testzip() is None
    pip = store/'pip-26.3-py3-none-any.whl'
    assert (ROOT/'locks/pip.lock').read_text().strip() == (
        'pip==26.3 --hash=sha256:'+sha256(pip.read_bytes()).hexdigest())
    return pip


def offline_pip(exe, pipfile, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('PYTHON', 'PIP_'))}
    env['PIP_CONFIG_FILE'] = os.devnull
    cmd = "import sys,runpy; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module('pip',run_name='__main__')"
    flags = ['--isolated', '--disable-pip-version-check', '--no-cache-dir', '--no-input']
    if args == ('check',):
        flags.append('check')
    else:
        flags.extend(['install', '--no-index', '--require-hashes', '--only-binary=:all:',
                      '--find-links', pipfile.parent])
        for lock in args:
            flags.extend(['-r', ROOT/'locks'/lock])
    subprocess.run([exe, '-IB', '-c', cmd, pipfile, *flags],
                   env=env, cwd=pipfile.parent.parent, check=True)


def prepare(tmp, reviewed_store):
    check_runtime(sys.version_info[:3], sysconfig.get_config_var('Py_GIL_DISABLED'))
    assert tmp.is_absolute() and not tmp.is_relative_to(ROOT)
    store = tmp/'wheels'
    pipfile = wheelhouse(reviewed_store, store)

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
    runlock = f'{PLATFORM}-{ABI}.lock'
    offline_pip(builder, pipfile, 'build.lock')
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
    offline_pip(source, pipfile, runlock)
    offline_pip(source, pipfile, 'check')
    offline_pip(python, pipfile, runlock, 'release.lock')
    offline_pip(python, pipfile, 'check')
    cli = python.parent/('geo-eval.exe' if WINDOWS else 'geo-eval')
    command(cli, '--help', cwd=tmp)
    version = subprocess.check_output([cli, '--version'], cwd=tmp)
    assert version.strip() == b'geo-eval 0.1.0'
    print('CLI version', version.strip(), flush=True)
    command(python, '-IB', '-c', 'from geo_eval.contract import schema; schema._load()', cwd=tmp)
    workspace = tmp/'04-M2-Test-Workspace'
    if not WINDOWS:
        result = subprocess.run([cli, '--workspace', tmp, '--json', 'validate', '--bundle', 'missing'],
                                cwd=tmp, capture_output=True)
        print('Linux storage', result.returncode, result.stdout)
        assert result.returncode == 4 and json.loads(result.stdout)['diagnostics'][0]['code'] == 'unsafe_path'
    return source, python, workspace


def token_state(handle):
    """Snapshot a Windows x64 primary token. Never compare native pointer values."""
    import ctypes as c
    from ctypes import wintypes as w

    adv = c.WinDLL('advapi32', use_last_error=True)
    if c.sizeof(c.c_void_p) != 8:
        raise RuntimeError('Expected x64')

    def info(kind):
        size = w.DWORD()
        if kind == 20:  # TOKEN_ELEVATION requires exactly one DWORD.
            size.value = c.sizeof(w.DWORD)
        elif (adv.GetTokenInformation(handle, kind, None, 0, c.byref(size))
                or c.get_last_error() != 122 or not size.value):
            raise c.WinError(c.get_last_error())
        buf = c.create_string_buffer(size.value)
        if not adv.GetTokenInformation(handle, kind, buf, len(buf), c.byref(size)):
            raise c.WinError(c.get_last_error())
        return buf

    def sid(buf, offset=0):
        ptr = c.c_void_p.from_buffer(buf, offset)
        if not ptr or not adv.IsValidSid(ptr):
            raise RuntimeError('Invalid token SID')
        return c.string_at(ptr, adv.GetLengthSid(ptr))

    def sid_attributes(buf, offset=0):
        return sid(buf, offset), w.DWORD.from_buffer(buf, offset+8).value

    stats = info(10)  # TOKEN_STATISTICS: two LUIDs, expiration, TokenType
    if w.DWORD.from_buffer(stats, 24).value != 1:
        raise RuntimeError('Primary token required')
    groups = info(2)
    # TOKEN_GROUPS aligns the first SID_AND_ATTRIBUTES on an 8-byte boundary.
    members = tuple(sid_attributes(groups, 8+16*i)
                    for i in range(w.DWORD.from_buffer(groups).value))
    dacl = info(6)
    ptr = c.c_void_p.from_buffer(dacl).value
    acl = None if not ptr else c.string_at(ptr, w.WORD.from_address(ptr+2).value)
    user = sid(info(1))
    elevation = info(20)
    fixed = (user, members, info(3).raw, sid(info(5)), acl, sid_attributes(info(25)),
             info(12).raw, elevation.raw, stats.raw[8:16])
    return dict(token_id=stats.raw[:8].hex(), modified=stats.raw[48:56].hex(),
                fixed=sha256(repr(fixed).encode('ascii')).hexdigest(),
                user=user.hex(), owner=sid(info(4)).hex(), elevated=w.DWORD.from_buffer(elevation).value)


def independent(parent, child):
    # Primary tokens are exclusive to a process (MS-ERREF STATUS_TOKEN_ALREADY_IN_USE).
    if parent['token_id'] == child['token_id'] or parent['fixed'] != child['fixed']:
        raise RuntimeError('Shared token or different security context')


def parent_state(pid):
    """Read the live launcher, using only limited process query and TOKEN_QUERY."""
    import ctypes as c
    from ctypes import wintypes as w

    if pid != os.getppid() or pid == os.getpid():
        raise RuntimeError('Unexpected worker parent')
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = w.HANDLE
    process = w.HANDLE(kernel.OpenProcess(0x1000, False, pid))
    if not process:
        raise c.WinError(c.get_last_error())
    token = w.HANDLE()
    try:
        if not c.WinDLL('advapi32', use_last_error=True).OpenProcessToken(process, 8, c.byref(token)):
            raise c.WinError(c.get_last_error())
        return token_state(token)
    finally:
        if token:
            kernel.CloseHandle(token)
        kernel.CloseHandle(process)


def needs_owner_change(default_is_user, owner_sid, elevated):
    if default_is_user:
        return False
    # Only the Run2 BUILTIN Administrators SID (S-1-5-32-544) is in scope.
    if owner_sid != '01020000000000052000000020020000' or elevated != 1:
        raise RuntimeError('Unexpected default owner or elevation')
    return True


def worker_owner(parent_pid, parent_id):
    """Only the fresh qualification worker may change its own primary token."""
    import ctypes as c
    from ctypes import wintypes as w

    parent = parent_state(parent_pid)
    if parent['token_id'] != parent_id:
        raise RuntimeError('Unexpected parent token')
    current = c.c_void_p(-4)  # GetCurrentProcessToken, query only
    before = token_state(current)
    independent(parent, before)
    if needs_owner_change(before['owner'] == before['user'], before['owner'], before['elevated']):
        hosted = dict(GITHUB_ACTIONS='true', RUNNER_ENVIRONMENT='github-hosted',
                      RUNNER_OS='Windows', RUNNER_ARCH='X64', GITHUB_EVENT_NAME='workflow_dispatch',
                      GITHUB_REPOSITORY_ID='1501512271', GITHUB_REF='refs/heads/main')
        if (any(os.environ.get(k) != v for k, v in hosted.items())
                or Path.cwd().parent != Path(os.environ['QUALIFICATION_PARENT'])
                or ROOT != Path(os.environ['GITHUB_WORKSPACE'])
                or sys.prefix != sys.base_prefix
                or [Path(s) for s in sys.argv[4:]] != [
                    Path.cwd()/role/'Scripts/python.exe' for role in ('source', 'runtime')]
                or __name__ != '__main__' or sys.argv[1] != '--ntfs-worker'):
            raise RuntimeError('Unexpected default owner or unapproved environment')
        adv = c.WinDLL('advapi32', use_last_error=True)
        handle = w.HANDLE()
        # TOKEN_QUERY | TOKEN_ADJUST_DEFAULT only. No duplication or privilege changes.
        if not adv.OpenProcessToken(c.c_void_p(-1), 0x0088, c.byref(handle)):
            raise c.WinError(c.get_last_error())
        try:
            if token_state(handle) != before:
                raise RuntimeError('Worker token changed')
            user = c.create_string_buffer(bytes.fromhex(before['user']))
            owner = c.cast(user, c.c_void_p)  # TOKEN_OWNER consists of one PSID
            if not adv.SetTokenInformation(handle, 4, c.byref(owner), c.sizeof(owner)):
                raise c.WinError(c.get_last_error())
        finally:
            c.WinDLL('kernel32').CloseHandle(handle)
    after = token_state(current)
    if parent_state(parent_pid) != parent:
        raise RuntimeError('Launcher token changed before workspace creation')
    expected = dict(before, owner=before['user'])
    if before['owner'] != before['user']:
        expected['modified'] = after['modified']
    if after != expected:
        raise RuntimeError('Owner or token invariants failed')
    print('NTFS worker', parent['token_id'], before['token_id'],
          'owner changed', before['owner'] != after['owner'], 'invariants verified', flush=True)
    os.environ['GEO_CI_CONTEXT'] = after['fixed']
    os.environ['GEO_CI_PARENT_TOKEN_ID'] = after['token_id']


def launch_worker(tmp, source, python):
    import ctypes as c
    token = c.c_void_p(-4)
    before = token_state(token)
    try:
        subprocess.run([sys._base_executable, '-IB', '-X', 'utf8', '-u', Path(__file__).resolve(),
                        '--ntfs-worker', str(os.getpid()), before['token_id'], source, python],
                       cwd=tmp, check=True)
    finally:
        if token_state(token) != before:
            raise RuntimeError('Qualification parent token changed')
        print('Qualification parent token unchanged', before['token_id'], flush=True)


def windows_probe(role, root):
    '''Inspect this process and fresh NTFS objects without changing security.'''
    import ctypes as c
    from ctypes import wintypes as w
    import re
    import secrets

    adv = c.WinDLL('advapi32', use_last_error=True)
    free = c.WinDLL('kernel32').LocalFree
    free.argtypes, free.restype = [c.c_void_p], c.c_void_p

    def require(ok):
        if not ok:
            raise c.WinError(c.get_last_error())

    def sid(pointer):
        if not pointer:
            return None
        text = w.LPWSTR()
        require(adv.ConvertSidToStringSidW(c.c_void_p(pointer), c.byref(text)))
        try:
            return text.value
        finally:
            free(text)

    def token(kind):
        # GetCurrentProcessToken pseudo-handle, query only. SID points into buf.
        buf = c.create_string_buffer(c.sizeof(w.DWORD) if kind == 20 else 512)
        require(adv.GetTokenInformation(c.c_void_p(-4), kind, buf, len(buf), c.byref(w.DWORD())))
        if kind == 20:  # TokenElevation
            return w.DWORD.from_buffer(buf).value
        return sid(c.c_void_p.from_buffer(buf).value)

    user, default = token(1), token(4)
    require(user and default)

    def label(value):
        if value in (None, 'S-1-5-32-544', 'S-1-5-18'):
            return {None: None, 'S-1-5-32-544': 'BA', 'S-1-5-18': 'SY'}[value]
        return 'sid-' + sha256(value.encode('ascii')).hexdigest()[:16]

    print(json.dumps(dict(role=role, TokenUser=label(user), TokenOwner=label(default),
                          TokenElevation=token(20), default_is_user=default == user)), flush=True)

    def describe(name, path):
        owner, acl, sd = c.c_void_p(), c.c_void_p(), c.c_void_p()
        status = adv.GetNamedSecurityInfoW(str(path), 1, 5, c.byref(owner), None,
                                           c.byref(acl), None, c.byref(sd))
        if status:
            raise c.WinError(status)
        text = w.LPWSTR()
        try:
            actual = sid(owner.value)
            rules = None
            if acl:
                require(adv.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                    sd, 1, 4, c.byref(text), None))
                rules = re.sub(r'S-1-(?:\d+-)+\d+', lambda m: label(m[0]), text.value)
            print(json.dumps(dict(role=role, object=name, owner=label(actual),
                                  owner_is_user=actual == user, owner_is_default=actual == default,
                                  dacl=rules)), flush=True)
        finally:
            if text:
                free(text)
            free(sd)

        if actual != user or not acl:
            raise RuntimeError('Unexpected test object owner or missing DACL')

    describe('root', root)
    if role != 'creator':
        verify_descendant(role)
    if role == 'creator':
        return

    from geo_eval.storage import Workspace, windows
    # Keep the sample outside a possibly rejected root, in the same fresh CI temp.
    parent = root.parent.parent if role == 'bulk' else root.parent
    if parent != Path.cwd() or parent.is_relative_to(ROOT):
        raise RuntimeError('Expected the isolated qualification directory')
    sample = parent / ('case-' + secrets.token_hex(10))
    sample.mkdir(mode=0o700)
    child = sample / 'inbox'
    child.mkdir()
    file = child / 'probe'
    file.touch(exist_ok=False)
    for name, path in [('case-0700', sample), ('inherited-dir', child), ('file', file)]:
        describe(name, path)
    # Diagnostic metadata never grants access. Exercise unmodified product checks.
    Workspace(root)
    Workspace(sample)
    with windows.opened(child, directory=True), windows.opened(file):
        print(role, 'NTFS workspace probe passed', flush=True)

    if role in ('source', 'installed'):
        from test_entry import CLI
        from test_fixture import compact, fixture
        ws = Workspace(sample)
        spec = compact(fixture())
        ws.write('inbox/spec', spec)
        if ws.read('inbox/spec').data != spec:
            raise RuntimeError('Workspace readback mismatch')
        # Use the regression CLI entry point. The child observes its own token.
        code = ("import runpy; runpy.run_path(" + repr(str(Path(__file__).resolve())) +
                ")['verify_descendant']('cli'); " + CLI)
        result = subprocess.run([sys.executable, '-IB', '-X', 'utf8', '-c', code,
                                 '--workspace', sample, '--json', 'plan', '--spec', 'inbox/spec',
                                 '--out', 'snapshot'], stdout=subprocess.PIPE, check=True)
        if (json.loads(result.stdout)['exit_code'] != 0
                or ws.read('snapshot/plan.json').data != spec
                or ws.read('snapshot/plan-sha256.txt').data != (sha256(spec).hexdigest()+'\n').encode()):
            raise RuntimeError('CLI readback mismatch')
        for path in (sample/'snapshot', sample/'snapshot/plan.json', sample/'snapshot/plan-sha256.txt'):
            describe('cli-'+path.name, path)
        print(role, 'CLI workspace readback passed', flush=True)


def verify_descendant(role):
    import ctypes as c
    state = token_state(c.c_void_p(-4))
    independent(dict(token_id=os.environ['GEO_CI_PARENT_TOKEN_ID'],
                     fixed=os.environ['GEO_CI_CONTEXT']), state)
    if state['user'] != state['owner']:
        raise RuntimeError('Unexpected test process default owner')
    os.environ['GEO_CI_PARENT_TOKEN_ID'] = state['token_id']
    print(role, 'TokenId', state['token_id'], 'owner verified', file=sys.stderr, flush=True)


def main(tmp):
    source, python, workspace = prepare(tmp, Path(os.environ['QUALIFICATION_WHEELS']))
    if WINDOWS:
        launch_worker(tmp, source, python)
    else:
        run_tests(tmp, source, python, workspace)


def run_tests(tmp, source, python, workspace):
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
    if WINDOWS and sys.argv[1:2] == ['--ntfs-worker']:
        check_runtime(sys.version_info[:3], sysconfig.get_config_var('Py_GIL_DISABLED'))
        tmp = Path.cwd()
        if tmp.is_relative_to(ROOT) or len(sys.argv) != 6:
            raise RuntimeError('Expected isolated test worker')
        worker_owner(int(sys.argv[2]), sys.argv[3])
        workspace = tmp/'04-M2-Test-Workspace'
        workspace.mkdir(mode=0o700)
        windows_probe('creator', workspace)
        run_tests(tmp, Path(sys.argv[4]), Path(sys.argv[5]), workspace)
    else:
        parent = os.environ['QUALIFICATION_PARENT'] if WINDOWS else None
        with tempfile.TemporaryDirectory(dir=parent) as name:
            main(Path(name))
