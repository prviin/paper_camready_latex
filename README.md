# Camera-ready LaTeX bundler

Package a pdfLaTeX paper as **one `.tex` file** with its figures and supporting
files. The bundler merges sections, removes ordinary TeX comments and embeds
the BibTeX bibliography.

## Quick start

You need Make, Python 3.6+ at `/usr/bin/python3` and a TeX installation with
pdfLaTeX and `kpsewhich`. Install BibTeX to generate bibliographies and
Poppler for PDF text comparison.

Run the following command from your paper directory. Set `TOOLS` to the absolute
path of this repository and `PAPER` to your main filename without `.tex`.

```sh
TOOLS="/path/to/paper_camready_latex"
make -f "$TOOLS/Makefile" PAPER=00_main taps
```

If `Makefile` and the executable `texbundler.py` are already in your paper
directory, run `make PAPER=00_main taps`.

> **Note:** The bundler automatically recompiles the consolidated source and
> compares PDF text when `pdftotext` is available. Review the final archive
> and PDF before submission.

## Submission archives

The `taps` target creates both archives. Choose the layout your venue requires.

| Archive | Main document | Figure location |
| --- | --- | --- |
| `taps.zip` | `main.tex` | At the ZIP root, e.g. `results.pdf` |
| `source.zip` | `bundle-00_main.tex` | Original path, e.g. `figures/results.pdf` |

The compiled manuscript stays in `build/00_main.pdf`. If verification fails,
previous ZIPs remain in place.

## Build targets

Replace `taps` in the quick-start command with the target you need.

| Target | Output for `00_main.tex` |
| --- | --- |
| `paper` | `build/00_main.pdf` |
| `bundle` | `bundle-00_main.tex` |
| `src` | PDF, bundled source and `source.zip` |
| `taps` | All `src` outputs plus `taps.zip` |

Run `"$TOOLS/texbundler.sh" --help` for additional options.
