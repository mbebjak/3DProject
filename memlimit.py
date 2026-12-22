"""Hard memory cap for every project process (imported by params.py, so every script gets it).

A runaway OCCT boolean (it has happened: one grew past 60 GB) then
kills only that process instead of filling the machine. Address-space limit (RLIMIT_AS) of
CAD_MEM_GB GB (default 12; 0 = no limit). Children inherit it.
"""
import os
import resource

GB = float(os.environ.get("CAD_MEM_GB", "12"))


def apply():
    if GB <= 0:
        return
    lim = int(GB * 1024 ** 3)
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    if soft == resource.RLIM_INFINITY or soft > lim:
        resource.setrlimit(resource.RLIMIT_AS, (lim, hard))


apply()
