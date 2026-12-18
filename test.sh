#!/usr/bin/env bash
set -eu
project=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
mkdir figures tables
cp "$(kpsewhich example-image.pdf)" "figures/used figure.pdf"
cp "figures/used figure.pdf" figures/unused.pdf
echo 'private draft' > tables/unused.tex
echo "Old bibliography" > main.bbl
echo '\newcommand{\result}{42}' > local.sty
cat > main.tex <<'TEX'
\documentclass{article}
\usepackage{graphicx,local}
\graphicspath{{figures/}}
\begin{document}
Joined% private note
word. 50\%. \verb|x%y|
\begin{verbatim}
literal%value
\end{verbatim}
\input{tables/used}
\include{tables/extra}
% \input{tables/unused}
\iffalse
\includegraphics{unused}
\fi
\includegraphics[width=1cm]{used figure}
\cite{test}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
TEX
echo '\begin{tabular}{c}\result\end{tabular}' > tables/used.tex
echo "Separate table" > tables/extra.tex
echo '@book{test,author={Alex Smith},title={Test},publisher={Press},year={2025}}' > refs.bib
build() {
    make -f "$project/Makefile" PAPER=main taps
}
build
test "$(unzip -Z1 source.zip)" = "$(printf '%s\n' bundle-main.tex 'figures/used figure.pdf' local.sty tables/extra.tex)"
grep -Fq 'literal%value' bundle-main.tex
grep -Fq 'Joined%' bundle-main.tex
grep -Fq '\begin{tabular}' bundle-main.tex
grep -Fq '\bibitem{test}' bundle-main.tex
if grep -q 'private note' bundle-main.tex; then exit 1; fi
sed '/width=1cm/d' main.tex > updated.tex
mv updated.tex main.tex
build
test "$(unzip -Z1 taps.zip)" = "$(printf '%s\n' source/bundle-main.tex source/local.sty source/tables/extra.tex pdf/main.pdf)"
test "$(unzip -Z1 source.zip)" = "$(printf '%s\n' bundle-main.tex local.sty tables/extra.tex)"
echo 'Packaging tests passed.'
