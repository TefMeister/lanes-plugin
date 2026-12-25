#!/usr/bin/env python3
"""programs.py - which programs run on this PC, and is a game of ours one of them? (0.141.2, F-619; a LIBRARY)

Why: before a switch-off, a self-update or a window closing itself, Lanes asked "does a game run?", and on a PC without
psutil, or with the collector off, the answer was "no" without anybody having looked. Here "could not look" is an answer
of its own, and looking works without psutil too.

    programs.running()   [(process id, full path or name)], or None when this PC cannot be looked at
    programs.games()     (names of our games running now, True), or ([...], False) when that could not be told
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
QUERY_LIMITED = 0x1000              # Windows' number for "only its name and path, please"
UNKNOWN = "could not see whether a game is running"


def _windows():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    room = 4096
    while True:
        ids, got = (wintypes.DWORD * room)(), wintypes.DWORD()
        if not psapi.EnumProcesses(ctypes.byref(ids), ctypes.sizeof(ids), ctypes.byref(got)):
            return None
        n = got.value // ctypes.sizeof(wintypes.DWORD)
        if n < room:
            break
        room *= 2
    out = []
    for pid in ids[:n]:
        h = k.OpenProcess(QUERY_LIMITED, False, pid)
        if not h:
            continue                         # Windows' own: never a game
        name, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        if k.QueryFullProcessImageNameW(h, 0, name, ctypes.byref(size)):
            out.append((pid, name.value))
        k.CloseHandle(h)
    return out


def running():
    try:
        if os.name == "nt":
            return _windows() or None
        out = []
        for pid in os.listdir("/proc"):
            if pid.isdigit():
                try:
                    out.append((int(pid), os.readlink("/proc/%s/exe" % pid)))
                except OSError:
                    continue
        return out or None
    except (OSError, AttributeError):
        return None


def games():
    """by the collector's open cards and by the folders of the games this PC has, so it does not matter whether the
    collector is on"""
    now = running()
    if now is None:
        return [], False
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), "begone"))
        import collector
        out, by_pid = [], dict(now)
        for _folder, r in collector.pending():
            path = by_pid.get(int(r.get("pid") or 0), "")
            if not r.get("end") and path and os.path.basename(path).lower() == str(r.get("exe", "")).lower():
                out.append(r.get("title") or r.get("game") or r.get("exe"))
        folders, skip = collector.games(), collector.skip_list()
        for pid, path in now:
            name = os.path.basename(path).lower()
            if pid == os.getpid() or name in collector.NOT_GAMES or name in skip:
                continue
            for project, g in folders.items():
                if collector.under(path, g["where"]) and (g.get("alias_of") or project).lower() not in skip:
                    out.append(g.get("title") or project)
                    break
        return list(dict.fromkeys(out)), True
    except Exception:  # noqa: BLE001 - whatever is missing or broken: then nobody has looked
        return [], False
