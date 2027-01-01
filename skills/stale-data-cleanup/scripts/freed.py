"""How much disk space deleting folders really gives back on APFS, where copies share blocks and `du` counts every copy in full.
usage: freed.py folder ...          each folder by itself, largest first, for example .workspaces/*
       freed.py --together a b c    the same, and what deleting all of them at once frees
Reads only. Blocks shared by copies that were edited afterwards are left out, so the joint figure is a lower bound. A Time Machine snapshot can hold the space after a deletion: `df` is the last word."""
import ctypes, os, struct, sys
from collections import defaultdict

LIBC = ctypes.CDLL(None, use_errno=True)
# forkattr of getattrlist(2): PRIVATESIZE 0x8 (off_t), CLONEID 0x100 (u64), CLONE_REFCNT 0x1000 (u32), returned in this order.
REQUEST = struct.pack("HHIIIII", 5, 0, 0, 0, 0, 0, 0x8 | 0x100 | 0x1000)
OPTIONS = 0x20 | 0x1  # FSOPT_ATTR_CMN_EXTENDED | FSOPT_NOFOLLOW


def attributes(path):
    """(bytes only this file holds, id shared by its full copies, number of those copies)"""
    buffer = ctypes.create_string_buffer(64)
    if LIBC.getattrlist(os.fsencode(path), REQUEST, buffer, ctypes.c_size_t(64), ctypes.c_ulong(OPTIONS)):
        raise OSError(ctypes.get_errno(), path)
    return struct.unpack_from("=qQI", buffer.raw, 4)


def files(root):
    """inode -> [size on disk, private bytes, clone id, copies, links seen here, links in all]"""
    found, errors = {}, 0
    def failed(_):
        nonlocal errors
        errors += 1
    for folder, _, names in os.walk(root, onerror=failed):
        for name in names:
            path = os.path.join(folder, name)
            try:
                st = os.lstat(path)
                if (st.st_dev, st.st_ino) in found:
                    found[st.st_dev, st.st_ino][4] += 1
                else:
                    found[st.st_dev, st.st_ino] = [st.st_blocks * 512, *attributes(path), 1, st.st_nlink]
            except OSError:
                errors += 1
    return found, errors


def freed(found):
    """Private blocks of files whose every link is in the set, plus shared blocks whose every full copy is in it."""
    total, copies = 0, defaultdict(list)
    for size, private, clone, count, seen, links in found.values():
        if seen < links:
            continue
        total += private
        if count > 1 and private < size:
            copies[clone, count].append(size - private)
    return total + sum(max(shared) for (_, count), shared in copies.items() if len(shared) >= count)


def main(arguments):
    together = "--together" in arguments
    roots = [os.path.abspath(a) for a in arguments if a != "--together"]
    roots = [r for r in roots if not os.path.islink(r)]
    if not roots or sys.platform != "darwin":
        sys.exit(__doc__)
    rows, union = [], {}
    for root in roots:
        if not os.path.isdir(root):
            sys.exit(f"not a folder: {root}")
        found, errors = files(root)
        rows.append((freed(found), sum(f[0] for f in found.values()), errors, root))
        if together:
            for key, value in found.items():
                if key in union:
                    union[key][4] += value[4]
                else:
                    union[key] = list(value)
    print("   frees      du  folder")
    for free, listed, errors, root in sorted(rows, reverse=True):
        print(f"{free / 1e9:6.2f}  {listed / 1e9:6.2f}  {root}" + (f"  ({errors} files not read: a lower bound)" if errors else ""))
    if together:
        print(f"{freed(union) / 1e9:6.2f} GB at least, all of them at once")


if __name__ == "__main__":
    main(sys.argv[1:])
