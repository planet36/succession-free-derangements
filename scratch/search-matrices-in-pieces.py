# SPDX-FileCopyrightText: Steven Ward
# SPDX-License-Identifier: MPL-2.0

# pylint: disable=invalid-name,duplicate-code

"""Search for every succession-free derangement matrix of order N on several cores.

The search is split into pieces, and each finished piece is saved to FILE as one line of JSON.
If the search is interrupted, the same command resumes it and repeats only the unfinished
pieces.  Run this with pypy3, which is about 20 times as fast as CPython here.
"""

import argparse
import fcntl
import itertools
import json
import multiprocessing
import os
import pathlib
import signal
import sys
import threading
import time
from collections.abc import Iterator
from typing import Any, BinaryIO

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

# pylint: disable-next=wrong-import-position
from succession_free_derangements import (
    Matrix,
    format_matrix,
    is_succession_free_matrix,
    modular_matrix,
)

# A placement is one value tried in one cell.  These are the exact totals for a full search.
TOTAL_PLACEMENTS = {12: 289_387, 14: 346_786_533, 16: 2_865_179_925_603}
SECONDS_BETWEEN_REPORTS = 30

type Prefix = tuple[int, ...]


# This repeats the module's search in one loop, because calling helper functions made it about
# 2.6 times slower on n = 16 pieces under PyPy.
# pylint: disable-next=too-many-locals,too-many-branches,too-many-statements
def split_search(n: int, prefix: Prefix = (), stop: int | None = None
                 ) -> Iterator[tuple[int, Any]]:
    """Yield ``(placements, item)`` for the part of the search that starts with ``prefix``.

    ``prefix`` holds values for the first cells.  With ``stop``, each item is a longer prefix of
    ``stop`` values.  Otherwise, each item is a matrix.  A last ``(placements, None)`` gives the
    total.  The order is the same as in ``search_matrices``.
    """
    half, last, everything = n // 2, n - 1, (1 << n) - 1
    top = [list(range(n))] + [[k] + [-1] * (n - 2) + [last - k] for k in range(1, half)]
    cells = [(k, i, min(i, last - i)) for k in range(1, half) for i in range(k, n - k)]
    in_row = [(1 << r) | (1 << (last - r)) for r in range(half)]
    beside = [0] * n
    for a, b in itertools.pairwise(range(n)):
        beside[a] |= 1 << b
        beside[b] |= 1 << a

    base = len(prefix)
    end = len(cells) if stop is None else stop
    placements = 0
    # Each prefix cell gets a mask with only its own value, so the loop replays the prefix.
    stack: list[int] = []
    depth = 0  # the index of the cell being filled
    enter = True  # whether to compute the candidates for that cell
    while depth >= 0:
        k, i, r = cells[depth]
        left, up = top[k][i - 1], top[k - 1][i]
        if enter:
            if left == up and i != k:
                untried = 0
            else:
                untried = everything & ~(in_row[k] | in_row[r] | beside[left] | beside[up])
            if depth < base:
                untried &= 1 << prefix[depth]
                assert untried
            stack.append(untried)
        else:
            # The search is coming back to this cell, so erase the value it holds.
            v = top[k][i]
            bit = 1 << v
            in_row[k] ^= bit
            if r != k:
                in_row[r] ^= bit
            beside[v] ^= (1 << left) | (1 << up)
            beside[left] ^= bit
            if up != left:
                beside[up] ^= bit
            untried = stack[-1]
        while True:
            if not untried:
                stack.pop()
                depth -= 1
                enter = False
                break
            lowest = untried & -untried
            untried ^= lowest
            v = lowest.bit_length() - 1
            top[k][i] = top[r][k if i < half else last - k] = v
            if depth >= base:
                placements += 1
            if depth + 1 == end:
                if stop is None:
                    yield placements, ([row[:] for row in top]
                                       + [row[::-1] for row in reversed(top)])
                else:
                    yield placements, tuple(top[a][b] for a, b, _ in cells[:stop])
                continue
            stack[-1] = untried
            in_row[k] ^= lowest
            if r != k:
                in_row[r] ^= lowest
            beside[v] ^= (1 << left) | (1 << up)
            beside[left] ^= lowest
            if up != left:
                beside[up] ^= lowest
            depth += 1
            enter = True
            break
    yield placements, None


def find_prefixes(n: int, depth: int) -> tuple[list[Prefix], int]:
    """Return the prefixes of ``depth`` values in order, and the placements it took."""
    *found, (placements, _) = split_search(n, (), depth)
    return [prefix for _, prefix in found], placements


def encode(m: Matrix) -> str:
    """Return the values of ``m``, row by row, as one hexadecimal digit each."""
    return ''.join(f'{v:x}' for row in m for v in row)


def decode(n: int, digits: str) -> Matrix:
    """Return the matrix that ``encode`` turned into ``digits``."""
    return [[int(c, 16) for c in digits[i:i + n]] for i in range(0, len(digits), n)]


# Workers


def exit_with_parent() -> None:
    """Wait for the parent process to end, and then end this one."""
    parent = multiprocessing.parent_process()
    assert parent is not None
    parent.join()
    os._exit(1)  # pylint: disable=protected-access


def start_worker() -> None:
    """Leave Ctrl-C to the parent, and don't outlive it."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    # If the parent is killed, nothing else stops its workers, and they would keep searching.
    threading.Thread(target=exit_with_parent, daemon=True).start()


def search_piece(task: tuple[int, Prefix]) -> dict[str, Any]:
    """Search one piece and return the record to save for it."""
    n, prefix = task
    placements, matrices = 0, []
    for placements, m in split_search(n, prefix):
        if m is not None:
            matrices.append(encode(m))
    return {'prefix': prefix, 'placements': placements, 'matrices': matrices}


# The parent process


def open_records(path: pathlib.Path, header: dict[str, int]) -> BinaryIO:
    """Open ``path`` for reading and appending, starting it with ``header`` if it is new.

    This drops an incomplete last line, which a crash can leave behind.
    """
    f = path.open('a+b')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f'{path} is in use by another search')
    f.seek(0)
    complete = 0
    for line in f:
        if line.endswith(b'\n'):
            complete += len(line)
    f.seek(0)
    if not complete:
        # A crash can cut the header short, but anything else here is some other file.
        if not encode_record(header).startswith(f.read()):
            sys.exit(f'{path} was not written by this search')
        f.truncate(0)
        append_record(f, header)
        f.seek(0)
    check_header(path, f.readline(), header)
    f.truncate(max(complete, f.tell()))
    return f


def check_header(path: pathlib.Path, line: bytes, header: dict[str, int]) -> None:
    """Exit unless ``line`` holds ``header``."""
    try:
        found = json.loads(line)
    except ValueError:
        found = None
    if found != header:
        sys.exit(f'{path} starts with {line[:80]!r} instead of {json.dumps(header)}')


def encode_record(record: dict[str, Any]) -> bytes:
    """Return the line that holds ``record`` in the file."""
    return json.dumps(record, separators=(',', ':')).encode() + b'\n'


def append_record(f: BinaryIO, record: dict[str, Any]) -> None:
    """Append ``record`` to ``f`` and wait until it is on the disk."""
    f.write(encode_record(record))
    f.flush()
    os.fsync(f.fileno())


# pylint: disable-next=too-many-locals
def search(path: pathlib.Path, n: int, depth: int, workers: int) -> None:
    """Search every piece that ``path`` lacks, and save each one there."""
    prefixes, placements = find_prefixes(n, depth)
    count = 0
    done = set()
    with open_records(path, {'n': n, 'depth': depth}) as f:
        for line in f:
            record = json.loads(line)
            done.add(tuple(record['prefix']))
            placements += record['placements']
            count += len(record['matrices'])
        tasks = [(n, prefix) for prefix in prefixes if prefix not in done]
        finished = len(done)
        print(f'{finished} of {len(prefixes)} pieces are already done', flush=True)

        start = reported = time.monotonic()
        placements_before = placements
        with multiprocessing.Pool(workers, start_worker) as pool:
            started = set(multiprocessing.active_children())
            results = pool.imap_unordered(search_piece, tasks)
            while finished < len(prefixes):
                try:
                    record = results.next(timeout=SECONDS_BETWEEN_REPORTS)
                except multiprocessing.TimeoutError:
                    # The pool replaces a dead worker but never finishes the piece it had.
                    if set(multiprocessing.active_children()) != started:
                        sys.exit('a worker died, and the same command resumes the search')
                    continue
                append_record(f, record)
                finished += 1
                placements += record['placements']
                count += len(record['matrices'])
                now = time.monotonic()
                if now - reported >= SECONDS_BETWEEN_REPORTS or finished == len(prefixes):
                    reported = now
                    rate = (placements - placements_before) / (now - start)
                    left = max(TOTAL_PLACEMENTS[n] - placements, 0)
                    # A piece can be a dead end with no placements, so the rate can be 0.
                    time_left = f', {left / rate / 3600:.2f} h left' if rate else ''
                    print(f'{finished}/{len(prefixes)} pieces, '
                          f'{placements:.4g}/{TOTAL_PLACEMENTS[n]:.4g} placements, '
                          f'{count} matrices, {(now - start) / 3600:.2f} h elapsed{time_left}',
                          flush=True)
    print(f'finished with {count} matrices and {placements} placements')


# pylint: disable-next=too-many-locals
def check(path: pathlib.Path, n: int, depth: int) -> bool:
    """Print the result of each check on a finished search, and return whether all passed."""
    prefixes, placements = find_prefixes(n, depth)
    offsets: dict[Prefix, int] = {}
    lines = 0
    found = set()
    valid = increasing = True
    previous = ''
    with path.open('rb') as f:
        check_header(path, f.readline(), {'n': n, 'depth': depth})
        offset = f.tell()
        for line in f:
            if not line.endswith(b'\n'):
                break  # A crash or a running search can leave the last line incomplete.
            record = json.loads(line)
            offsets[tuple(record['prefix'])] = offset
            placements += record['placements']
            offset += len(line)
            lines += 1
        for prefix in prefixes:
            if prefix not in offsets:
                continue
            f.seek(offsets[prefix])
            for digits in json.loads(f.readline())['matrices']:
                valid = valid and is_succession_free_matrix(decode(n, digits))
                # Every value is one digit, so the strings sort in the same order as the rows.
                increasing = increasing and previous < digits
                previous = digits
                found.add(digits)

    # Replacing each v with n-1-v and reversing every row turns one matrix into another,
    # so a missing partner means that the list is incomplete.
    complement = str.maketrans({f'{v:x}': f'{n - 1 - v:x}' for v in range(n)})
    closed = all(
        ''.join(m[i:i + n][::-1] for i in range(0, n * n, n)).translate(complement) in found
        for m in found)

    results = {
        f'all {len(prefixes)} pieces are present once':
            lines == len(prefixes) and offsets.keys() == set(prefixes),
        f'{placements} placements were made, and {TOTAL_PLACEMENTS[n]} are expected':
            placements == TOTAL_PLACEMENTS[n],
        'every matrix is valid': valid,
        'the matrices are strictly increasing': increasing,
        'the matrices are closed under the symmetry': closed,
    }
    if n != 14:  # 15 is not prime.
        results['the modular matrix is present'] = encode(modular_matrix(n)) in found
    for claim, passed in results.items():
        print('ok    ' if passed else 'FAILED', claim)
    print(f'{len(found)} matrices')
    return all(results.values())


def print_matrices(path: pathlib.Path, n: int, depth: int) -> None:
    """Print the matrices in ``path`` in order, in the format that the module prints."""
    # Let a closed pipe end the program quietly, as it does for most commands.
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    with path.open('rb') as f:
        check_header(path, f.readline(), {'n': n, 'depth': depth})
        # A crash or a running search can leave the last line incomplete.
        pieces = [json.loads(line) for line in f if line.endswith(b'\n')]
    total = len(find_prefixes(n, depth)[0])
    if len(pieces) != total:
        print(f'warning: {path} holds only {len(pieces)} of {total} pieces', file=sys.stderr)
    pieces.sort(key=lambda piece: piece['prefix'])
    separator = ''
    for piece in pieces:
        for digits in piece['matrices']:
            print(separator + format_matrix(decode(n, digits)))
            separator = '\n'


def main() -> int:
    """Run the command-line interface and return the exit status."""
    parser = argparse.ArgumentParser(description=(__doc__ or '').split('\n', 1)[0])
    parser.add_argument('n', type=int, choices=TOTAL_PLACEMENTS, metavar='N',
                        help='12, 14, or 16')
    parser.add_argument('file', type=pathlib.Path, metavar='FILE',
                        help='the file that holds the finished pieces')
    parser.add_argument('-w', '--workers', type=int, default=os.cpu_count(),
                        help='the number of processes (default: %(default)s)')
    parser.add_argument('-d', '--depth', type=int, choices=range(1, 9), default=5, metavar='D',
                        help='how many cells to fix in each piece, from 1 to 8 (default: 5)')
    action = parser.add_mutually_exclusive_group()
    action.add_argument('-c', '--check', action='store_true',
                        help='check a finished search instead of searching')
    action.add_argument('-p', '--print', action='store_true',
                        help='print the matrices that a finished search found, separated by '
                             'blank lines, instead of searching')
    args = parser.parse_args()
    if args.workers < 1:
        parser.error('--workers must be at least 1')
    try:
        if args.check:
            return 0 if check(args.file, args.n, args.depth) else 1
        if args.print:
            print_matrices(args.file, args.n, args.depth)
            return 0
        search(args.file, args.n, args.depth, args.workers)
    except OSError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        if not (args.check or args.print):
            print('stopped, and the same command resumes the search', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    sys.exit(main())
