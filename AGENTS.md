# succession-free-derangements

This file provides guidance to coding agents when working with code in this repository.

## What this is

This is a Python module that generates succession-free derangements and matrices built from them.  It was organized out of a disorganized, unfinished collection of scripts, notes, ideas, and output, and what was worth keeping now lives in the module, `results/`, and `scratch/`.

## Prose style

Before writing any prose, including code comments, commit messages, and chat replies, read @COMMENT-STYLE.md and follow its rules.

`README.md` repeats the commands, install paths, search timings, and file layout for human readers, so a change to any of them belongs in both files.

## Commands

All the code is in one module, `succession_free_derangements.py`.  It has no runtime dependencies and needs Python 3.12 or later, which is where the `type` statement was added.  It is meant to be run or imported as a plain file, not installed as a package, so don't add packaging metadata.  The tests need pytest, and `pyproject.toml` holds only its settings.

`make install` copies the module to `$(PREFIX)/lib/python/` and the wrapper to `$(PREFIX)/bin/`, with `PREFIX` defaulting to `~/.local`, and `make uninstall` removes them.  The module is copied alone, so nothing in it may refer to another file in the repo.  `make lint` ignores each linter's exit status, so read its output rather than the exit code.  The `all` target does nothing, and `clean` removes the Python and lint caches.  A parent Makefile that builds many directories runs those two in each one, so keep them.

```sh
pytest                                         # all tests
pytest tests/test_matrices.py -k modular       # a subset
make lint                                      # ruff, mypy, and pylint
make install                                   # copy into ~/.local
python3 succession_free_derangements.py permutations 6
python3 succession_free_derangements.py matrices 8
python3 succession_free_derangements.py matrices 12 --limit 1
python3 succession_free_derangements.py matrices 16 --modular
pypy3 succession_free_derangements.py matrices 12
pypy3 succession_free_derangements.py matrices 14
```

PyPy is optional, and it is worth using only for the full searches for 12 and up.

`python3 -m succession_free_derangements` works the same as running the file, and so does `./succession-free-derangements`, a wrapper that imports the module and calls `main`.  The wrapper sits at the repo root because Python puts a script's own directory first on the import path, so in a checkout, it imports the checkout's module rather than an installed copy.

## Two kinds of output

The module has a section for each kind, followed by the command-line interface.  The first section handles single permutations.  A succession-free derangement of `0..n-1` has no fixed point and no succession, where a succession is a value followed by the value one greater.  Descending steps such as `3 2` are allowed.

The second section handles the matrices.  The module docstring holds the definition.  In short, for even `n`, every row is a permutation of `0..n-1`, row 0 is the identity, row `n-1-k` is row `k` reversed (the mirror rule), the matrix is symmetric, and no ordered pair of adjacent values appears in two rows.

- `search_matrices(n)` backtracks one entry at a time over the top half, row by row.  Symmetry fixes every entry of a row except the middle ones, and it also puts each chosen entry but the first and last in a later row, next to the value above it.  The search checks that pair when it chooses the entry, which is what keeps it fast.  Because each row's reversal is also a row, the search tracks unordered adjacent pairs, and each pair may appear once.  Every matrix for n = 12 takes under a second, and so does the first one for n = 14, but all 336 of them take several minutes under CPython.
- `modular_matrix(n)` builds one matrix directly when `n+1` is prime, with entry `(k, i)` equal to `((k+1)(i+1) mod (n+1)) - 1`.  It is one of the saved n = 10 results.

## Results

`results/succession-free-derangements-{2,4,6,8,10,12,14}.txt` are the known solutions in numpy's integer-array print format, one matrix per block, separated by blank lines.  `format_matrix` and `parse_matrices` write and read that format, and `matrices N` prints it.  The tests check that the search reproduces every file but the one for 14 exactly, so a change to the format or to the search order will show up there.  Searching for 14 is too slow for the tests, so they only check that its file round-trips through those two functions and holds 336 valid matrices.

`results/succession-free-derangements-16.txt.xz` holds the 150,052 matrices for n = 16 in the same format, compressed with `xz` because they take about 120 MB as text.  It was written with the `--print` option of `scratch/search-matrices-in-pieces.py`.  The tests do not read it, because checking it would take much longer than all the other tests together.

## scratch/

`farthest-succession-free-derangements.py` imports the module and prints the succession-free derangements with the largest `circular_distance`.  It checks every one, so n = 12 takes about 2.5 minutes, and each step up in n takes about 10 times as long.

`search-matrices-in-pieces.py` runs the full matrix search for n = 12, 14, or 16 on several cores.  It splits the search by the values of the first few cells, saves each finished piece to a file, and resumes from that file.  `--check` tests a finished file.  `--print` prints the matrices in a file in order, in the same format as `matrices N`.  Run it with `pypy3`.  Every matrix for n = 14 takes about 3 seconds on 8 cores, but n = 16 took about 6 hours on 7 cores, so ask the user before starting that one.  It found 150,052 matrices.

`split_search` in that script repeats the search in `search_matrices` as a single loop, which keeps it fast when it restarts for each piece.  A change to the search in one belongs in the other too.

Neither the module nor the tests refer to `scratch/`.

## Conventions

Source files, the Makefile included, start with SPDX headers (`MPL-2.0`, Steven Ward), after the shebang where there is one.  The module and the wrapper both carry `__author__`, `__license__`, and a date-string `__version__`, declared in that alphabetical order.  Anything that prints them puts `__version__` before `__license__`.
