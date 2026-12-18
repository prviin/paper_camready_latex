#!/usr/bin/python3
"""Build a pdfLaTeX paper and package its recorded local inputs."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


def lines(source):
    """Yield cleaned lines and flag literal text that must never be expanded."""
    end = None
    token = re.compile(r'\\begin\{(verbatim\*?|Verbatim|lstlisting|minted|comment|filecontents\*?)\}|\\verb\*?([^a-zA-Z\s])|\\.|%')
    for line in source.splitlines(True):
        if end:
            yield line, True
            if end in line:
                end = None
            continue
        pos = 0
        while True:
            match = token.search(line, pos)
            if not match:
                break
            pos = match.end()
            if match[1]:
                end = r'\end{' + match[1] + '}'
                if end in line[pos:]:
                    end = None
                break
            if match[2]:
                stop = line.find(match[2], pos)
                if stop == -1:
                    break
                pos = stop + 1
            elif match[0] == '%':
                # A bare percent still suppresses TeX's end-of-line space.
                line = line[:pos] + '\n' if line[:pos-1].strip() else ''
                break
        if line:
            yield line, False


def flatten(path, inputs, bbl, stack=()):
    if path in stack:
        raise ValueError('Recursive input: ' + str(path))
    for line, literal in lines(path.read_text(encoding='utf-8')):
        # Only inline standalone commands seen in the original build.
        match = re.fullmatch(r'\s*\\(input|bibliography|bibliographystyle)\s*\{([^{}\\]+)\}\s*%?\s*', line)
        if literal or not match:
            yield line
            continue
        command, name = match.groups()
        if command == 'input' and not line.rstrip().endswith('%'):
            child = Path(name)
            if child not in inputs:
                child = Path(name + '.tex')
            if child in inputs and child.suffix == '.tex' and child.read_bytes().endswith(b'\n'):
                yield from flatten(child, inputs, bbl, stack + (path,))
                continue
        elif command != 'input' and bbl:
            if command == 'bibliography':
                yield from lines_text(bbl)
            continue
        yield line


def lines_text(path):
    for line, _ in lines(path.read_text(encoding='utf-8')):
        yield line


def run(command, cwd, env=None):
    result = subprocess.run(command, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise ValueError(result.stdout.decode(errors='replace')[-2400:])


def recorded(root, recorder):
    inputs = set()
    for line in recorder.read_text(errors='surrogateescape').splitlines():
        if not line.startswith('INPUT '):
            continue
        path = Path(line[6:])
        if not path.is_absolute() and '..' in path.parts:
            raise ValueError('Move this input inside the paper directory: ' + str(path))
        try:
            local = (root / path).relative_to(root)
        except ValueError:
            if path.is_absolute() and Path.cwd() in path.parents:
                raise ValueError('The bundle still reads an original project file: ' + str(path))
            continue  # TeX distribution files
        if (root / local).is_file():
            inputs.add(local)
    return inputs


def build(root, main, out, original=False):
    out.mkdir()
    prefix = out / main.stem
    aux = out / (main.stem + '.aux')
    bbl = out / (main.stem + '.bbl')
    command = ['pdflatex', '-recorder', '-halt-on-error', '-interaction=nonstopmode',
               '-output-directory=' + str(out), './' + main.name]
    inputs = set()
    # TeX writes a separate auxiliary file beside each nested \include.
    for source in root.rglob('*.tex'):
        if source.parent != root and out not in source.parents:
            (out / source.relative_to(root).parent).mkdir(parents=True, exist_ok=True)

    def compile_tex():
        run(command, root)
        inputs.update(recorded(root, Path(str(prefix) + '.fls')))

    if original and (root / bbl.name).exists():
        # A stale .bbl in the project must not supply citations on pass one.
        bbl.touch()
    compile_tex()
    if r'\bibdata{' in aux.read_text(errors='replace'):
        if not original:
            raise ValueError('Bibliography was not embedded. Put \\bibliography{...} on its own line.')
        env = os.environ.copy()
        for key in ('BIBINPUTS', 'BSTINPUTS'):
            env[key] = str(root) + os.pathsep + env.get(key, '')
        run(['bibtex', main.stem], out, env)
        compile_tex()
    compile_tex()
    log = Path(str(prefix) + '.log').read_text(errors='replace')
    if 'Rerun to get' in log or 'Please rerun' in log:
        compile_tex()
        log = Path(str(prefix) + '.log').read_text(errors='replace')
    if re.search(r'There were undefined (references|citations)|Citation .* undefined|Reference .* undefined', log):
        raise ValueError('Unresolved references or citations in ' + main.name)
    return inputs, bbl if bbl.exists() and bbl.stat().st_size else None, Path(str(prefix) + '.pdf')


def copy_inputs(files, source, dest):
    dest.mkdir()
    for path in files:
        (dest / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(source / path), str(dest / path))


def archive(name, files, stage, pdf=None):
    with tempfile.NamedTemporaryFile(dir='.') as tmp:
        with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
            for path in sorted(files):
                z.write(str(stage / path), ('source/' if pdf else '') + str(path))
            if pdf:
                z.write(str(pdf), 'pdf/' + pdf.name)
        tmp.flush()
        shutil.copyfile(tmp.name, name)


def package(args, work):
    main = Path(args.main).absolute()
    os.chdir(str(main.parent))
    root = Path.cwd()
    main = Path(main.name)
    bundle = Path('bundle-' + main.name)
    inputs, bbl, pdf = build(root, main, work / 'original', True)
    if args.target != 'bundle':
        dest = Path(args.outdir)
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(pdf), str(dest / pdf.name))
    if args.target == 'paper':
        return
    stage = work / 'stage'
    copy_inputs(inputs - {main}, root, stage)
    content = ''.join(flatten(main, inputs, bbl))
    (stage / bundle).write_text(content, encoding='utf-8')
    used, _, _ = build(stage, bundle, work / 'test')
    clean = work / 'clean'
    copy_inputs(used, stage, clean)
    _, _, check = build(clean, bundle, work / 'verify')
    if shutil.which('pdftotext'):
        def text(path):
            return subprocess.check_output(['pdftotext', '-layout', str(path), '-']).split()
        if text(pdf) != text(check):
            raise ValueError('Bundling changed the PDF text. No new archive was published.')
    shutil.copyfile(str(clean / bundle), str(bundle))
    if args.target in ('src', 'taps'):
        archive('source.zip', used, clean)
        if args.target == 'taps':
            archive('taps.zip', used, clean, pdf)
    print('Verified source files:')
    for path in sorted(used):
        print('  ' + str(path))


if __name__ == '__main__':
    if sys.argv[1:] == ['--strip']:
        for cleaned, _ in lines(sys.stdin.read()):
            sys.stdout.write(cleaned)
        sys.exit()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main')
    parser.add_argument('--outdir', default='build')
    parser.add_argument('--target', choices=['bundle', 'paper', 'src', 'taps'], default='bundle')
    try:
        with tempfile.TemporaryDirectory() as tmp:
            package(parser.parse_args(), Path(tmp).resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
