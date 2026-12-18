#!/usr/bin/env bash
set -eu
project=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
mkdir -p figures/plots tables
cp "$(kpsewhich example-image.pdf)" "figures/used figure.pdf"
cp "figures/used figure.pdf" figures/unused.pdf
cp "figures/used figure.pdf" figures/plots/detail.pdf
echo 'private draft' > tables/unused.tex
echo "Old bibliography" > 00_main.bbl
printf '%s\n' '\obsoletecommand' > 00_main.aux
cp 00_main.aux tables/extra.aux
echo '\newcommand{\result}{42}% private style note' > local.sty
cat > 00_main.tex <<'TEX'
\documentclass{article}
\usepackage{graphicx,local,listings,hyperref}
\graphicspath{% private
  {figures/}%
}
\begin{document}
Joined% private note
word. 50\%. \verb|x%y| \verb|\input{tables/unused}|
\url{https://example.org/a%20b} \href{https://example.org/x%20y}{Link}
\lstinline|a%foo|% private
\begin{verbatim}
literal%value
\include{tables/unused}
\end{verbatim}
Before \input {tables/used} after.
L\input{tables/bar} R
Left\input{tables/empty}
right.
\input{tables/ending}
\include{tables/extra}
% \input{tables/unused}
\iffalse
\includegraphics{unused}
\fi
\includegraphics[width=1cm]{used figure}
\includegraphics[width=1cm]{figures/plots/detail.pdf}
\cite{test}
\include{tables/references}
End.\end{document}
private draft
TEX
printf '%s\n' '\bibliographystyle{plain}\bibliography{refs}' > tables/references.tex
printf '%s' '\begin{tabular}{c}\input tables/row \end{tabular}' > tables/used.tex
printf '%s' 'Nested \result% private row note' > tables/row.tex
printf '%s' 'Included section% private section note' > tables/extra.tex
printf '%s' 'bar% private' > tables/bar.tex
printf '%s' '% private' > tables/empty.tex
printf '%s\n' 'Text.\endinput More text.' 'private draft' > tables/ending.tex
echo '@book{test,author={Alex Smith},title={Test},publisher={Press},year={2025}}' > refs.bib
build() {
    make -f "$project/Makefile" PAPER=00_main taps
}
check_files() {
    local archive=$1
    shift
    unzip -Z1 "$archive" | sort > actual
    printf '%s\n' "$@" | sort > expected
    diff -u expected actual
}
check_archive_pdf() (
    local archive=$1 stem=$2
    unzip -q "$archive.zip" -d "$archive"
    cd "$archive"
    for pass in 1 2; do
        pdflatex -halt-on-error -interaction=batchmode "$stem.tex" >/dev/null || {
            cat "$stem.log"
            exit 1
        }
    done
    if command -v pdftotext >/dev/null; then
        pdftotext -layout ../build/00_main.pdf original.txt
        pdftotext -layout "$stem.pdf" extracted.txt
        # Ignore varying indentation and the width of existing word gaps.
        diff -bu original.txt extracted.txt
    fi
)
expect_failure() {
    local reason=$1
    shift
    if "$@" > failure.log 2>&1 || ! grep -Fq "$reason" failure.log; then
        cat failure.log
        exit 1
    fi
}
build
check_files source.zip bundle-00_main.tex 'figures/used figure.pdf' figures/plots/detail.pdf local.sty
check_files taps.zip main.tex 'used figure.pdf' detail.pdf local.sty
check_archive_pdf source bundle-00_main
check_archive_pdf taps main
printf '%s' 'bar% private' | cmp - tables/bar.tex
printf '%s' '% private' | cmp - tables/empty.tex
unzip -p source.zip bundle-00_main.tex > bundled.tex
cmp bundle-00_main.tex bundled.tex
unzip -p taps.zip main.tex > taps.tex
grep -Fq '{figures/plots/detail.pdf}' bundled.tex
grep -Fq '{detail.pdf}' taps.tex
grep -Fq '{used figure.pdf}' taps.tex
if grep -Fq 'figures/' taps.tex; then exit 1; fi
for file in bundled.tex taps.tex; do
    for token in 'literal%value' '50\%' 'Joined%' '\verb|\input{tables/unused}|' \
                 'a%20b' 'x%20y' '\lstinline|a%foo|' 'More text.' \
                 '\include{tables/unused}' '\begin{tabular}' 'Nested \result' \
                 'Included section' '\bibitem{test}'; do
        grep -Fq "$token" "$file"
    done
done
unzip -p source.zip local.sty > bundled.sty
unzip -p taps.zip local.sty > taps.sty
if grep -n private bundled.tex taps.tex bundled.sty taps.sty; then exit 1; fi
grep -q private tables/extra.tex
grep -q private local.sty
printf '%s\n' '\obsoletecommand' | cmp - 00_main.aux
cmp 00_main.aux tables/extra.aux

# Rebuilding without figures must remove stale entries from both archives.
sed '/width=1cm/d' 00_main.tex > updated.tex
mv updated.tex 00_main.tex
build
check_files taps.zip main.tex local.sty
check_files source.zip bundle-00_main.tex local.sty

# Fail explicitly on dynamic dependencies and colliding TAPS basenames.
cp source.zip previous-source.zip
cp taps.zip previous-taps.zip
printf '%s\n' '\documentclass{article}\begin{document}' \
    'Start\include{missing-section}End\end{document}' > missing.tex
expect_failure 'Missing LaTeX source: missing-section.tex' "$project/texbundler.sh" --target src missing.tex
printf '%s\n' '\documentclass{article}\begin{document}' \
    'See \ref{missing}.\end{document}' > unresolved.tex
expect_failure 'Unresolved references' "$project/texbundler.sh" --target src unresolved.tex

cat > dynamic.tex <<'TEX'
\documentclass{article}
\begin{document}
\def\partname{tables/extra}
\input{\partname}
\end{document}
TEX
expect_failure 'Still read by LaTeX: tables/extra.tex' "$project/texbundler.py" --target src dynamic.tex
cp figures/plots/detail.pdf figures/detail.pdf
cat > collision.tex <<'TEX'
\documentclass{article}
\usepackage{graphicx}
\begin{document}
\includegraphics[width=1cm]{figures/detail.pdf}
\includegraphics[width=1cm]{figures/plots/detail.pdf}
\end{document}
TEX
expect_failure 'Filename collision' "$project/texbundler.py" --target taps collision.tex

# An absolute external figure must fail even when available on this machine.
mkdir external
printf '%s\n' '\documentclass{article}\usepackage{graphicx}\begin{document}' \
    "\\includegraphics[width=1cm]{$tmp/figures/detail.pdf}" '\end{document}' > external/paper.tex
expect_failure 'external dependency' "$project/texbundler.py" --target taps external/paper.tex
test ! -e external/taps.zip

# A destination that aliases a source file must never replace it.
ln -s tables/extra.tex bundle-sample.tex
printf '%s\n' '\input{tables/extra}' > sample.tex
expect_failure 'symlink' "$project/texbundler.py" --no-compile sample.tex
printf '%s' 'Included section% private section note' | cmp - tables/extra.tex
printf '%s\n' '\documentclass{article}\usepackage{graphicx}\begin{document}' \
    '\includegraphics[width=1cm]{figures/detail.pdf}\end{document}' > detail.tex
expect_failure 'conflicts with a project input' "$project/texbundler.py" --target paper --outdir figures detail.tex
cmp figures/detail.pdf figures/plots/detail.pdf
cat > dropped.tex <<'TEX'
\documentclass{article}
\usepackage{graphicx}
\begin{document}
Same text.
\edef\currentname{\jobname}
\edef\tapsname{\detokenize{main}}
\ifx\currentname\tapsname\else
\includegraphics[width=1cm]{figures/detail.pdf}
\fi
\end{document}
TEX
expect_failure 'dropped figure files: detail.pdf' "$project/texbundler.py" --target taps dropped.tex
if command -v pdftotext >/dev/null; then
    # Deliberately change the printed text only when renamed to main.tex.
    cat > comparison.tex <<'TEX'
\documentclass{article}
\begin{document}
\edef\currentname{\jobname}
\edef\tapsname{\detokenize{main}}
\ifx\currentname\tapsname Changed\else Original\fi
\end{document}
TEX
    expect_failure 'changed the PDF text for main.pdf' "$project/texbundler.py" --target taps comparison.tex
fi
cmp previous-source.zip source.zip
cmp previous-taps.zip taps.zip

# Reuse a bibliography without a .bib, and allow only named shared inputs.
mkdir paper
cd paper
printf '%s' 'External% private' > ../shared.tex
cat > short.tex <<'TEX'
\documentclass{article}
\begin{document}
\input%
  {../shared}
text \cite{ref}. \bibliographystyle{plain}\bibliography{missing}
\end{document}
private draft
TEX
cat > short.bbl <<'TEX'
\begin{thebibliography}{1}
\bibitem{ref} A reference.% private
\end{thebibliography}
TEX
expect_failure '../shared.tex' "$project/texbundler.py" --reuse-bbl short.tex
make -f "$project/Makefile" PAPER=short BUNDLER_FLAGS='--reuse-bbl --allow-input ../shared.tex' bundle
grep -Fq 'A reference.' bundle-short.tex
grep -Fq 'External' bundle-short.tex
if grep -q private bundle-short.tex; then exit 1; fi
if command -v perl >/dev/null; then
    printf '%s\n' '% draft' 'x% private' '\verb|100%| and \%.' | "$project/texstrip.pl" > stripped
    printf '%s\n' 'x%' '\verb|100%| and \%.' | cmp - stripped
fi

# Fast draft mode works with no TeX installation and preserves Latin-1.
printf 'caf\351%% private' > legacy.tex
printf '%s\n' '\input{legacy}' > draft.tex
PATH=/nonexistent "$project/texbundler.py" --no-compile draft.tex
printf 'caf\351%%\n\\space\n' > expected
cmp expected bundle-draft.tex
printf '%s\n' '\input{draft}' > legacy.tex
expect_failure 'Recursive input' "$project/texbundler.py" --no-compile draft.tex
expect_failure 'only available for the bundle target' "$project/texbundler.py" --target taps --no-compile draft.tex
echo 'Packaging tests passed.'
