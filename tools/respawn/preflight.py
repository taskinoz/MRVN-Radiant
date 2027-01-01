#!/usr/bin/env python3
"""Run what CI runs, and what CI does not see, before a commit or push. About a minute.

Copyright (C) 2027 MRVN-Radiant contributors. GPL-2.0-or-later. Standard library only.

  python tools/respawn/preflight.py                     every check
  python tools/respawn/preflight.py --only python docs  some of them
  python tools/respawn/preflight.py --remap install/Release/remap.exe   which compiler to test

Everything runs at once, a few processes at a time, and ends in one list:

* python      every test file (CI: respawn-format-tests, inventory)
* native      the C++ tests (CI: native-reader)
* gcc         GCC's view of the C++ files that changed since origin/main: it rejects code that MSVC
              accepts. Through WSL on Windows
* regression  the compiler fixtures, each game beside the others. Not in CI
* docs        links and anchors in the .md files, and that the scripts AGENTS.md and the tool list name exist
* remap       that the compiler is not older than its sources, so results belong to this code

A check that could not run is listed as SKIPPED with the reason; it has not passed. This does not
build the editor: after a change to CMakeLists.txt, compiler flags, libs/ or radiant/, only CI
shows whether Linux still builds, so look at `gh run list` after the push.
"""
import argparse
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
CHECKS = ('docs', 'remap', 'python', 'native', 'gcc', 'regression')
GAMES = ('titanfallonline', 'titanfall2', 'apexlegends')
SOURCES = {'.cpp', '.c', '.h', '.hpp', '.inl'}
VISUAL_STUDIO_CMAKE = 'Microsoft Visual Studio/2022/*/Common7/IDE/CommonExtensions/Microsoft/CMake/CMake/bin/cmake.exe'


class Skipped(Exception):
    """The check could not run here; the message says why."""


def run(command, **options):
    """(exit code, output) of a command, as text."""
    done = subprocess.run([str(c) for c in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, encoding='utf-8', errors='replace', **options)
    return done.returncode, done.stdout


def git(*arguments):
    code, text = run(['git', *arguments], cwd=REPO)
    if code:
        raise Skipped(f'git {" ".join(arguments)}: {text.strip()}')
    return text.splitlines()


def slug(heading):
    """The anchor GitHub gives a heading."""
    heading = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', heading).replace('`', '').strip().lower()
    return re.sub(r'[^\w\- ]', '', heading).replace(' ', '-')


def anchors(text):
    found, seen = set(), {}
    for heading in re.findall(r'^#+ (.*)$', re.sub(r'```.*?```', '', text, flags=re.S), re.M):
        name = slug(heading)
        count = seen[name] = seen.get(name, -1) + 1
        found.add(f'{name}-{count}' if count else name)
    return found


def broken_links(files):
    """Lines "file -> link: why" for links to files and headings that do not exist."""
    texts = {f.resolve(): f.read_text(encoding='utf-8', errors='replace') for f in files}
    bad = []
    for path, text in texts.items():
        for link in re.findall(r'\]\(([^)\s]+)\)', re.sub(r'```.*?```|`[^`\n]*`', '', text, flags=re.S)):
            if re.match(r'[a-z]+:', link):
                continue
            target, _, anchor = link.partition('#')
            there = (path.parent / target).resolve() if target else path
            if not there.exists():
                bad.append(f'{path.name} -> {link}: no such file')
            elif anchor and there.suffix == '.md':
                other = texts.get(there) or there.read_text(encoding='utf-8', errors='replace')
                if anchor not in anchors(other):
                    bad.append(f'{path.name} -> {link}: no such heading')
    return bad


def unknown_scripts(text, known):
    """Names of Python scripts in backticks that are not among KNOWN."""
    names = {Path(n).name for span in re.findall(r'`([^`\n]+)`', text) for n in re.findall(r'[\w./~*-]+\.py\b', span) if '*' not in n}
    return sorted(names - known)


def check_docs(args):
    files = [REPO / f for f in git('ls-files', '--cached', '--others', '--exclude-standard', '*.md') if not f.startswith('libs/')]
    bad = broken_links([f for f in files if f.is_file()])
    known = {Path(f).name for f in git('ls-files', '--cached', '--others', '--exclude-standard', '*.py')}
    # Scripts the guides name from elsewhere: the ARES checkout, the user's hooks and names to avoid.
    known |= {p.name for p in (REPO.parent / 'ARES/harnesses').rglob('*.py')} | {'check_bash_command.py', 'dis.py'}
    if (REPO.parent / 'ARES/harnesses').is_dir():
        for guide in (REPO / 'AGENTS.md', HERE / 'README.md'):
            bad += [f'{guide.name} names {n}, which is not in the repository' for n in
                    unknown_scripts(guide.read_text(encoding='utf-8'), known)]
    return bad, f'{len(files)} files'


def newest_source(folder):
    return max((p for p in folder.rglob('*') if p.suffix in SOURCES), key=lambda p: p.stat().st_mtime)


def check_remap(args):
    if not args.remap.is_file():
        raise Skipped(f'{args.remap} does not exist; build remap')
    source = newest_source(REPO / 'tools/remap')
    if source.stat().st_mtime > args.remap.stat().st_mtime:
        return [f'{args.remap} is older than {source.relative_to(REPO)}: rebuild before you trust a result'], ''
    return [], 'newer than its sources'


def python_test(path):
    start = time.monotonic()
    code, text = run([sys.executable, '-m', 'unittest', path.stem], cwd=HERE, env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    count = re.search(r'^Ran (\d+) test', text, re.M)
    skipped = re.search(r'skipped=(\d+)', text)
    return path, code, text, int(count[1]) if count else 0, int(skipped[1]) if skipped else 0, time.monotonic() - start


def check_python(args):
    files = sorted(HERE.glob('test_*.py'), key=lambda p: -p.stat().st_size)
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(python_test, files))
    bad = [f'{path.name}:\n{text.strip()[-3000:]}' for path, code, text, _, _, _ in results if code]
    return bad, f'{sum(r[3] for r in results)} tests in {len(files)} files, {sum(r[4] for r in results)} skipped'


def find_cmake():
    found = shutil.which('cmake')
    for root in (os.environ.get('ProgramFiles'), os.environ.get('ProgramW6432')):
        found = found or next(map(str, Path(root).glob(VISUAL_STUDIO_CMAKE)), None) if root else found
    if not found:
        raise Skipped('cmake was not found')
    return found


def check_native(args):
    cmake, build = find_cmake(), args.work / 'native'
    ctest = Path(cmake).with_name('ctest' + Path(cmake).suffix)
    for command in ([cmake, '-S', HERE, '-B', build], [cmake, '--build', build, '--config', 'Release', '--parallel', str(args.jobs)],
                    [ctest, '--test-dir', build, '-C', 'Release', '--output-on-failure', '-j', str(args.jobs)]):
        code, text = run(command)
        if code:
            return [text.strip()[-3000:]], ''
    summary = re.search(r'out of (\d+)', text)
    return [], f'{summary[1]} tests' if summary else ''


def changed_sources(base):
    files = set(git('diff', '--name-only', '--diff-filter=d', base)) | set(git('ls-files', '--others', '--exclude-standard'))
    changed = sorted(f for f in files if f.startswith('tools/remap/') and Path(f).suffix in SOURCES)
    if any(not f.endswith('.cpp') for f in changed):  # a header: every file that may include it
        return sorted(f for f in git('ls-files', 'tools/remap/*.cpp'))
    return changed


GCC = ('files=$(cat); root=$1; jobs=$2; cd "$root" || exit 2; command -v g++ >/dev/null || { echo NO_GCC; exit 3; }; '
       'flags=$(pkg-config --cflags glib-2.0 libxml-2.0 libpng 2>/dev/null) || { echo NO_LIBS; exit 3; }; '
       'echo "$files" | xargs -P "$jobs" -I{} g++ -std=c++20 -fsyntax-only -w $flags -DPOSIX -DXWINDOWS -DNDEBUG '
       '-DRADIANT_EXECUTABLE=\'""\' -DQ3MAP_VERSION=\'"x"\' -DRADIANT_VERSION=\'"x"\' -DRADIANT_MAJOR_VERSION=\'"0"\' '
       '-DRADIANT_MINOR_VERSION=\'"0"\' -Iinclude -Ilibs -Itools/remap -Itools/remap/common -Itools/remap/source '
       '-Ilibs/assimp -Ilibs/assimp/include {}')


def check_gcc(args):
    files = changed_sources(args.base)
    if not files:
        return [], f'no compiler source changed since {args.base}'
    standard = re.search(r'CMAKE_CXX_STANDARD (\d+)', (REPO / 'CMakeLists.txt').read_text(encoding='utf-8'))
    script = GCC.replace('c++20', f'c++{standard[1]}') if standard else GCC.replace('c++20', 'c++17')
    root, shell = str(REPO), ['bash']
    if os.name == 'nt':
        if not shutil.which('wsl'):
            raise Skipped('WSL is not installed')
        drive, rest = os.path.splitdrive(root)
        root, shell = f'/mnt/{drive[0].lower()}' + rest.replace('\\', '/'), ['wsl', 'bash']
    # Through a file: wsl.exe expands $ in its arguments itself.
    with tempfile.NamedTemporaryFile('w', suffix='.sh', dir=args.work, delete=False, newline='\n') as stream:
        stream.write(script + '\n')
    path = stream.name
    if os.name == 'nt':
        drive, rest = os.path.splitdrive(path)
        path = f'/mnt/{drive[0].lower()}' + rest.replace('\\', '/')
    done = subprocess.run([*shell, path, root, str(max(2, args.jobs // 2))], input='\n'.join(files).encode(),
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    os.unlink(stream.name)
    text = done.stdout.decode('utf-8', 'replace')
    if done.returncode == 3:
        raise Skipped('no g++ there' if 'NO_GCC' in text else 'no glib, libxml2 and libpng headers there')
    errors = [line for line in text.splitlines() if 'error' in line]
    if done.returncode and not errors:
        raise Skipped('g++ did not run: ' + text.replace('\0', '').strip()[-300:])
    return errors[:20], f'{len(files)} files'


def check_regression(args):
    if not args.remap.is_file():
        raise Skipped(f'{args.remap} does not exist; build remap')

    def game(name):
        folder = args.work / f'regression-{name}'
        if folder.exists():
            shutil.rmtree(folder)
        return name, *run([sys.executable, HERE / 'compiler_regression.py', '--remap', args.remap, '--work-dir', folder, '--game', name],
                          env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    with concurrent.futures.ThreadPoolExecutor(len(GAMES)) as pool:
        results = list(pool.map(game, GAMES))
    return [f'{name}:\n{text.strip()[-3000:]}' for name, code, text in results if code], ', '.join(GAMES)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--only', nargs='+', choices=CHECKS, default=CHECKS)
    parser.add_argument('--remap', type=Path, default=REPO / 'install/Release/remap.exe' if os.name == 'nt' else REPO / 'install/remap')
    parser.add_argument('--base', default='origin/main', help='what "changed" is measured from')
    parser.add_argument('--jobs', type=int, default=max(2, (os.cpu_count() or 4) // 2), help='processes at once in each check')
    parser.add_argument('--work', type=Path, default=REPO / '.local/respawn/preflight', help='folder for the builds and fixtures, reused')
    args = parser.parse_args(argv)
    args.remap, args.work = args.remap.resolve(), args.work.resolve()
    args.work.mkdir(parents=True, exist_ok=True)
    start, failed, skipped = time.monotonic(), 0, 0

    def timed(name):
        begun = time.monotonic()
        try:
            problems, note = globals()[f'check_{name}'](args)
            state = 'FAILED' if problems else 'passed'
        except Skipped as reason:
            state, problems, note = 'SKIPPED', [], str(reason)
        return name, state, problems, note, time.monotonic() - begun

    with concurrent.futures.ThreadPoolExecutor(len(CHECKS)) as pool:
        for done in concurrent.futures.as_completed([pool.submit(timed, name) for name in args.only]):
            name, state, problems, note, seconds = done.result()
            failed += state == 'FAILED'
            skipped += state == 'SKIPPED'
            print(f'{state:8}{name} ({seconds:.0f} s) {note}', flush=True)
            for text in problems:
                print('    ' + text.replace('\n', '\n    '), flush=True)
    print(f'{"FAILED" if failed else "passed"} in {time.monotonic() - start:.0f} s'
          + (f', {skipped} not run' if skipped else ''))
    return int(bool(failed))


if __name__ == '__main__':
    sys.exit(main())
