# Paper draft (IEEE conference format)

`main.tex` uses the official `IEEEtran` class (conference mode); references are in `references.bib`
(entries marked "TODO verify" still need checking). Red `[TODO: …]` markers show open points.

Build:

```sh
latexmk -pdf main.tex
```

On Debian/Ubuntu: `apt-get install texlive-latex-recommended texlive-fonts-recommended texlive-publishers texlive-latex-extra latexmk`.

`main.pdf` is the last compiled draft.
