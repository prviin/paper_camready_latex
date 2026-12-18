# Prepare a camera-ready LaTeX submission

The original camera-ready script comes from the **COIN group at the University of Luxembourg (Uni.lu)**.

Use this folder with a UTF-8 pdfLaTeX paper and optional BibTeX bibliography.
You need Make, /usr/bin/python3 (3.6 or newer), pdflatex and bibtex.
Install pdftotext for an additional check that the extracted PDF text matches.
The older flatex directory is retained for reference and requires no setup.

## Build from your paper directory

Set TOOLS to the absolute path of this folder. Replace main with your root
filename without the .tex extension.

```sh
TOOLS="/path/to/paper_camready_latex"
make -f "$TOOLS/Makefile" PAPER=main taps
```

Alternatively, copy Makefile and texbundler.py together to the paper directory
and run `make PAPER=main taps`. Keep texbundler.py executable.
An older texbundler.sh on your PATH will continue to run the older code.

| Target | Output |
| --- | --- |
| `make PAPER=main` | build/main.pdf |
| `make PAPER=main src` | PDF, bundle-main.tex and source.zip |
| `make PAPER=main taps` | All of the above plus taps.zip containing source/ and pdf/ |

Use `OUTDIR=another-directory` to change the PDF directory. Generated files
with these names are replaced on successful builds. If verification fails,
any previous ZIPs are still from the earlier build. Original inputs stay in place.

For the bundled TeX file alone, run `"$TOOLS/texbundler.sh" main.tex`.
The wrapper uses the adjacent texbundler.py. The optional texstrip.pl wrapper
requires Perl and reads standard input.

## What goes into the ZIP

The tool records local files opened by pdfLaTeX. It expands simple standalone
`\input{...}` lines and embeds the generated BibTeX bibliography. Put
`\bibliographystyle{...}` and `\bibliography{...}` on separate lines.
It removes ordinary comments while retaining percent signs that suppress
line breaks, blank paragraphs and common verbatim environments.

The bundle is compiled again to select the remaining files, including figures,
separate tables, data, local classes and styles. The script preserves paths and
tests the selected files in a clean directory before creating fresh archives.
Unused files and old archive entries are left out. A file opened by TeX can
still be included even if its contents are invisible in the PDF.

Keep dependencies under the paper directory using relative paths. The recipient
needs the same TeX packages and fonts. The workflow does not support Biber,
custom build steps or arbitrary TeX syntax. Review the final PDF and venue
requirements separately. Text comparison ignores whitespace and cannot verify
visual layout or images.

Run `./test.sh` in the tools directory to test packaging with a temporary paper.
The test requires unzip and the example-image.pdf fixture from the mwe package.
