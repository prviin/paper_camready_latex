#!/usr/bin/python3
"""Build a pdfLaTeX paper and package its recorded local inputs."""
import argparse
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile


# Match literal material before commands and escaped characters before percent
# signs. Reuse the same boundaries when rewriting graphics for TAPS.
LITERAL = (
    r'\\begin\s*\{(?P<env>verbatim\*?|Verbatim|lstlisting|minted|filecontents\*?|comment)\}'
    r'[\s\S]*?(?:\\end\s*\{(?P=env)\}[ \t]*\n?|\Z)'
    r'|\\(?:url|nolinkurl|href|path)(?:\[[^\]\n]*\])?[ \t]*\{[^{}\n]*\}'
    r'|\\lstinline(?:\[[^\]\n]*\])?[ \t]*\{[^{}\n]*\}'
    r'|\\(?:verb\*?|lstinline(?:\[[^\]\n]*\])?[ \t]*)'
    r'(?P<delimiter>[^a-zA-Z\s])[^\n]*?(?:(?P=delimiter)|(?=\n|\Z))'
)
COMMENTS = re.compile(LITERAL + r'|\\.|(?P<whole>^[ \t]*%[^\n]*\n?)|(?P<tail>%[^\n]*)', re.M)


def clean(source):
    def strip(match):
        if match['whole'] or match['env'] == 'comment':
            return ''
        if match['tail']:
            return '%'  # TeX still needs to suppress the end-of-line space.
        return match[0]
    return COMMENTS.sub(strip, source)


def read_source(path):
    # Preserve non-UTF-8 bytes in ASCII-compatible sources (e.g. Latin-1).
    return path.read_text(encoding='utf-8', errors='surrogateescape')


def write_source(path, text):
    path.write_bytes(text.encode('utf-8', errors='surrogateescape'))


# Support spaces, line breaks and cleaned percent continuations before a
# filename. A plain TeX unbraced filename terminates at the first space.
SPACE = r'(?:\s|%\n)*'
DIRECTIVES = re.compile(
    LITERAL + r'|\\(?P<cmd>input|include|bibliography|bibliographystyle)(?![a-zA-Z@])'
    + SPACE + r'(?:\{(?P<braced>[^{}\\%\n]+)\}|(?P<plain>"[^"\n]+"|[^\s{}\\%#]+))'
    r'(?P<after>[ \t]*%?\n|[ \t]+)?'
    r'|(?P<dynamic>\\(?:input|include|bibliography|bibliographystyle)(?![a-zA-Z@]))'
    r'|\\.'
)

END_MARKERS = re.compile(
    LITERAL + r'|\\newif\s*\\if[a-zA-Z@]+|\\if[a-zA-Z@]*|\\fi(?![a-zA-Z@])|[{}]'
    r'|(?P<stop>\\end\s*\{document\}|\\endinput(?![a-zA-Z@])[ \t]*)|\\.'
)


def trim_source(source):
    """Drop drafts after a literal terminator outside macro bodies and conditionals."""
    braces = branches = 0
    for token in END_MARKERS.finditer(source):
        if token[0] == '{':
            braces += 1
        elif token[0] == '}':
            braces = max(0, braces - 1)
        elif braces:
            continue
        elif token[0].startswith(r'\if'):
            branches += 1
        elif token[0] == r'\fi':
            branches = max(0, branches - 1)
        elif token['stop']:
            # Commands such as \ifthenelse have no matching \fi.
            if branches and re.search(r'\\fi(?![a-zA-Z@])', source[token.end():]):
                continue
            if token[0].startswith(r'\endinput'):
                # TeX finishes the current line, skipping spaces after \endinput.
                rest = source[token.end():].partition('\n')[0]
                return source[:token.start()] + '%\n' + (rest + '\n' if rest.strip('%') else '')
            return source[:token.end()] + '\n'
    return source


class Consolidator:
    def __init__(self, inputs, bbl, external):
        self.inputs = inputs  # None only for --no-compile
        self.bbl = bbl
        self.external = external
        self.merged = set()

    def resolve_input(self, name):
        path = Path(name.strip().strip('"'))
        if path.is_absolute():
            raise ValueError('Move this input inside the paper directory: ' + name)
        if self.bbl and path == Path(self.bbl.name):
            return self.bbl  # An explicit \input{paper.bbl} with --reuse-bbl.
        for candidate in (path, Path(str(path) + '.tex')):
            if self.inputs is not None and candidate not in self.inputs:
                continue  # Do not expose files in unused branches.
            if candidate.is_file():
                outside = '..' in candidate.parts or Path.cwd() not in candidate.resolve().parents
                if outside and candidate not in self.external:
                    raise ValueError('Input resolves outside the paper directory: ' + name)
                return candidate
        if self.inputs is None:
            raise ValueError('Cannot find input for unverified bundle: ' + name)

    def flatten(self, path, stack=()):
        self.merged.add(path)
        if path in stack:
            raise ValueError('Recursive input: ' + ' -> '.join(map(str, stack + (path,))))
        source = trim_source(clean(read_source(path)))
        # TeX reads a final line even when the file lacks a newline. Without it
        # a trailing control word or % could swallow the parent text.
        if source and not source.endswith('\n'):
            source += '\n'

        def expand(match):
            if match['dynamic'] and self.inputs is None:
                raise ValueError('Expected a literal path after {} in {}'.format(match[0], path))
            command = match['cmd']
            if not command:
                return match[0]
            if command in ('bibliography', 'bibliographystyle'):
                if not self.bbl:
                    if self.inputs is None:
                        raise ValueError('A compiled .bbl is required to embed the bibliography.')
                    return match[0]
                if command == 'bibliographystyle':
                    return ''
                child = self.bbl
            else:
                child = self.resolve_input(match['braced'] or match['plain'])
                if child is None:
                    return match[0]
            content = self.flatten(child, stack + (path,))
            if command == 'include':
                return '\\clearpage\n' + content + '\\clearpage\n'
            # TeX starts each input on a fresh line. Preserve that boundary
            # for indented or empty files and after a parent control word.
            start = source.rfind('\n', 0, match.start()) + 1
            prefix = source[start:match.start()]
            if prefix.strip() and (not content or content[0].isspace()
                                   or re.search(r'\\[a-zA-Z@]+$', prefix)):
                content = '%\n' + content
            # A braced input keeps the parent's following space independently
            # of the child's final newline. A plain filename eats its delimiter.
            after = match['after']
            if command == 'input' and match['braced'] and after and after[0].isspace():
                content += '\\space\n'
            return content

        result = DIRECTIVES.sub(expand, source)
        # A child can end the whole document before the parent's draft notes.
        return result if stack else trim_source(result)


def run(command, cwd, env=None):
    result = subprocess.run(command, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise ValueError(result.stdout.decode(errors='replace')[-2400:])


@lru_cache(maxsize=1)
def tex_trees():
    """Locate installed TeX packages without trusting arbitrary TEXINPUTS."""
    roots = subprocess.check_output([
        'kpsewhich', '-expand-braces=$TEXMFDIST:$TEXMFMAIN:$TEXMFSYSVAR:$TEXMFSYSCONFIG:$TEXMFLOCAL:$TEXMFDEBIAN'
    ])
    paths = (Path(s.lstrip('!')) for s in os.fsdecode(roots).strip().split(os.pathsep))
    return {p.resolve() for p in paths if p.is_absolute() and p.parent != p}


def recorded(root, recorder, external):
    inputs = set()
    for line in sorted(set(recorder.read_text(errors='surrogateescape').splitlines())):
        if not line.startswith('INPUT '):
            continue
        path = Path(line[6:])
        if recorder.parent in path.parents:
            continue  # Generated .aux, .bbl, etc.
        if '..' in path.parts:
            if path in external:
                inputs.add(path)
                continue
            raise ValueError('Move this input inside the paper directory: ' + str(path))
        try:
            local = (root / path).relative_to(root)
        except ValueError:
            if Path.cwd() in path.parents:
                raise ValueError('The bundle still reads an original project file: ' + str(path))
            # TeX also records fonts, engine configuration and system caches.
            # An absolute document dependency, however, must not silently
            # disappear from the archive and still work on the author's machine.
            if (path.suffix.lower() in TEX_SOURCES | GRAPHICS | {'.csv', '.dat', '.txt', '.tsv'}
                    and tex_trees().isdisjoint(path.parents)
                    and tex_trees().isdisjoint(path.resolve().parents)):
                raise ValueError('Unpackaged external dependency: ' + str(path)
                                 + '. Move it under the paper directory and use a relative path.')
            continue
        if (root / local).is_file():
            if root not in (root / local).resolve().parents:
                raise ValueError('Input resolves outside the paper directory: ' + str(local))
            inputs.add(local)
    return inputs


def build(root, main, out, original=False, reuse_bbl=False, external=()):
    out.mkdir()
    prefix = out / main.stem
    bbl = out / (main.stem + '.bbl')
    command = ['pdflatex', '-recorder', '-halt-on-error', '-interaction=nonstopmode',
               '-output-directory=' + str(out), './' + main.name]
    inputs = set()
    # TeX writes a separate auxiliary file beside each nested \include.
    for source in root.rglob('*.tex'):
        if source.parent != root and out not in source.parents:
            (out / source.relative_to(root).parent).mkdir(parents=True, exist_ok=True)
        # A previous in-place build may leave stale or incompatible auxiliary
        # files. TeX searches the output directory first, then the project.
        if original and source.with_suffix('.aux').is_file():
            (out / source.relative_to(root).with_suffix('.aux')).touch()
    if original:
        for suffix in ('.toc', '.out', '.lof', '.lot'):
            if (root / main.with_suffix(suffix)).is_file():
                (out / main.with_suffix(suffix)).touch()

    def compile_tex():
        run(command, root)
        inputs.update(recorded(root, Path(str(prefix) + '.fls'), external))

    if reuse_bbl:
        shutil.copyfile(str(root / bbl.name), str(bbl))
        if not bbl.stat().st_size:
            raise ValueError('Cannot reuse an empty bibliography: ' + bbl.name)
    elif original and (root / bbl.name).exists():
        # A stale .bbl in the project must not supply citations on pass one.
        bbl.touch()
    compile_tex()
    # \bibliography in an included chapter writes to that chapter's .aux.
    if not reuse_bbl and any(r'\bibdata{' in aux.read_text(errors='replace')
                             for aux in out.rglob('*.aux')):
        if not original:
            raise ValueError('Bibliography was not embedded. Use a literal \\bibliography{...}.')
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
    # Unlike \input, a missing \include can produce a successful PDF.
    missing = re.findall(r'^No file (.+\.tex)\.$', log, re.M)
    if missing:
        raise ValueError('Missing LaTeX source: ' + ', '.join(missing))
    if re.search(r'There were undefined (references|citations)|Citation .* undefined|Reference .* undefined', log):
        raise ValueError('Unresolved references or citations in ' + main.name)
    pdf = Path(str(prefix) + '.pdf')
    if not pdf.is_file() or not pdf.stat().st_size:
        raise ValueError('No PDF was generated for ' + str(main))
    return inputs, bbl if bbl.exists() and bbl.stat().st_size else None, pdf


TEX_SOURCES = {'.tex', '.sty', '.cls', '.clo', '.def', '.cfg', '.ltx', '.bbl', '.tikz'}
GRAPHICS = {'.pdf', '.png', '.jpg', '.jpeg', '.eps', '.mps', '.jbig2', '.jb2'}
GRAPHIC_COMMANDS = re.compile(
    LITERAL + r'|(?P<paths>\\graphicspath' + SPACE + r'\{(?:\s|%\n|\{[^{}]*\})*\})'
    r'|(?P<prefix>\\includegraphics\*?' + SPACE + r'(?:\[[^\]]*\]' + SPACE + r')*)'
    r'\{(?P<figure>[^{}\\\n]+)\}|\\.'
)


def rewrite_graphics(source, figures):
    def rewrite(match):
        if match['paths']:
            return r'\graphicspath{{./}}'
        if not match['figure']:
            return match[0]
        name = Path(match['figure'].strip().strip('"'))
        # Match the recorder's full name, a graphicspath-relative suffix,
        # or either form with the extension omitted.
        matches = [p for p in figures if any(
            candidate.parts[-len(name.parts):] == name.parts
            for candidate in (p, p.with_suffix('')))]
        if not matches:
            return match[0]  # For example, an inactive conditional.
        if len(matches) > 1:
            raise ValueError('Ambiguous TAPS figure path: ' + str(name))
        return match['prefix'] + '{' + matches[0].name + '}'

    return GRAPHIC_COMMANDS.sub(rewrite, source)


def copy_inputs(files, source, dest, transform=None, rename=None):
    dest.mkdir()
    rename = rename or {}
    targets = {}
    for path in sorted(files):
        if path.is_absolute() or '..' in path.parts:
            raise ValueError('External file was not consolidated: ' + str(path))
        relative = rename.get(path, path)
        key = str(relative).casefold()
        if key in targets:
            raise ValueError('Filename collision in {}: {} and {}'.format(dest.name, targets[key], path))
        targets[key] = path
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if transform and path.suffix.lower() in TEX_SOURCES:
            write_source(target, transform(read_source(source / path)))
        else:
            shutil.copyfile(str(source / path), str(target))
    return {rename.get(p, p) for p in files}


def prepare_taps(files, bundle, source, dest):
    figures = {p for p in files if p.suffix.lower() in GRAPHICS}
    for path in figures:
        if path.name.casefold() == 'main.pdf':
            raise ValueError('Filename collision: rename ' + str(path)
                             + ' to avoid overwriting it when compiling main.tex.')
    names = {path: Path(path.name) for path in figures}
    names[bundle] = Path('main.tex')
    return copy_inputs(files, source, dest, lambda s: rewrite_graphics(s, figures), names)


def archive(name, files, stage):
    with zipfile.ZipFile(str(name), 'w', zipfile.ZIP_DEFLATED) as z:
        for path in sorted(files):
            z.write(str(stage / path), str(path))


def check_single_source(files, main):
    if main not in files or main.suffix.lower() != '.tex':
        raise ValueError('Expected a recorded .tex entry point: ' + str(main))
    extra = sorted(str(p) for p in files if p != main and p.suffix.lower() == '.tex')
    if extra:
        raise ValueError('Cannot consolidate into one .tex file. Still read by LaTeX: '
                         + ', '.join(extra) + '. Use literal \\input or \\include paths.')


def check_figures(expected, recorded_files):
    # Text comparison alone cannot see a figure omitted after a job name change.
    missing = sorted(str(p) for p in expected - recorded_files if p.suffix.lower() in GRAPHICS)
    if missing:
        raise ValueError('Bundling dropped figure files: ' + ', '.join(missing))


def compare_pdf(original_pdf, check):
    if shutil.which('pdftotext'):
        def text(path):
            return subprocess.check_output(['pdftotext', '-layout', str(path), '-']).split()
        if text(original_pdf) != text(check):
            raise ValueError('Bundling changed the PDF text for {}. No new archive was published.'.format(check.name))
    else:
        print('Warning: pdftotext unavailable. Skipped PDF text comparison.', file=sys.stderr)


def publish(outputs, inputs):
    """Check all destinations before replacing any existing output."""
    for dest in outputs:
        if dest.is_symlink() or (dest.exists() and not dest.is_file()):
            raise ValueError('Refusing to replace a symlink or non-file: ' + str(dest))
        if dest.exists() and any(dest.samefile(path) for path in inputs):
            raise ValueError('Output name conflicts with a project input: ' + str(dest))
        dest.parent.mkdir(parents=True, exist_ok=True)
    for dest, source in outputs.items():
        # A sibling temporary file keeps replacement atomic across filesystems.
        with tempfile.TemporaryDirectory(dir=str(dest.parent)) as tmp:
            staged = Path(tmp) / dest.name
            shutil.copyfile(str(source), str(staged))
            os.replace(str(staged), str(dest))


def package(args, work):
    main = Path(args.main).absolute()
    os.chdir(str(main.parent))
    root = Path.cwd()
    main = Path(main.name)
    if main.suffix.lower() != '.tex':
        raise ValueError('Expected a .tex entry point: ' + str(main))
    bundle = Path('bundle-' + main.name)
    external = set(args.allow_input)
    for path in external:
        if path.is_absolute() or '..' not in path.parts or path.suffix.lower() != '.tex' or not path.is_file():
            raise ValueError('--allow-input expects a relative path such as ../shared/section.tex: ' + str(path))
    if args.no_compile:
        bbl = main.with_suffix('.bbl')
        sources = Consolidator(None, bbl if bbl.is_file() else None, external)
        content = sources.flatten(main)
        write_source(work / bundle, content)
        publish({bundle: work / bundle}, sources.merged)
        print('Unverified bundle (compilation skipped): ' + str(bundle))
        return

    inputs, bbl, pdf = build(root, main, work / 'original', original=True,
                             reuse_bbl=args.reuse_bbl, external=external)
    outputs = {} if args.target == 'bundle' else {Path(args.outdir) / pdf.name: pdf}
    if args.target == 'paper':
        publish(outputs, inputs)
        return
    if bundle in inputs:
        raise ValueError('Output name conflicts with a project input: ' + str(bundle))
    sources = Consolidator(inputs, bbl, external)
    content = sources.flatten(main)
    remaining = inputs - sources.merged
    for path in remaining:
        if str(path).casefold() == str(bundle.with_suffix('.pdf')).casefold():
            raise ValueError('Filename collision with the bundled PDF: ' + str(path))
    staged = remaining | {bundle}
    check_single_source(staged, bundle)
    stage = work / 'stage'
    copy_inputs(remaining, root, stage, clean)
    write_source(stage / bundle, content)
    used, _, check = build(stage, bundle, work / 'test')
    check_single_source(used, bundle)
    check_figures(staged, used)
    # The stage is already an isolated verification build when every
    # staged dependency was used. Otherwise retest the reduced file set.
    selected = stage
    if used != staged:
        selected = work / 'clean'
        copy_inputs(used, stage, selected)
        verified, _, check = build(selected, bundle, work / 'verify')
        check_single_source(verified, bundle)
        check_figures(used, verified)
    compare_pdf(pdf, check)
    if args.target == 'taps':
        taps = work / 'taps'
        taps_files = prepare_taps(used, bundle, selected, taps)
        verified, _, check = build(taps, Path('main.tex'), work / 'verify-taps')
        check_single_source(verified, Path('main.tex'))
        check_figures(taps_files, verified)
        compare_pdf(pdf, check)

    outputs[bundle] = selected / bundle
    if args.target in ('src', 'taps'):
        archive(work / 'source.zip', used, selected)
        outputs[Path('source.zip')] = work / 'source.zip'
        if args.target == 'taps':
            archive(work / 'taps.zip', taps_files, taps)
            outputs[Path('taps.zip')] = work / 'taps.zip'
    publish(outputs, inputs)
    print('Verified source files:')
    for path in sorted(used):
        print('  ' + str(path))
    if args.target == 'taps':
        print('Verified taps.zip contents:')
        for path in sorted(taps_files):
            print('  ' + str(path))


if __name__ == '__main__':
    if sys.argv[1:] == ['--strip']:
        sys.stdout.write(clean(sys.stdin.read()))
        sys.exit()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main')
    parser.add_argument('--outdir', default='build')
    parser.add_argument('--target', choices=['bundle', 'paper', 'src', 'taps'], default='bundle')
    parser.add_argument('--no-compile', action='store_true',
                        help='write only an unverified bundle using literal inputs and any existing .bbl')
    parser.add_argument('--reuse-bbl', action='store_true',
                        help='use the existing .bbl instead of running BibTeX')
    parser.add_argument('--allow-input', type=Path, action='append', default=[], metavar='FILE',
                        help='allow one external .tex input, relative to the main file (repeatable)')
    args = parser.parse_args()
    if args.no_compile and args.target != 'bundle':
        parser.error('--no-compile is only available for the bundle target')
    try:
        with tempfile.TemporaryDirectory() as tmp:
            package(args, Path(tmp).resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
