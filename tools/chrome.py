"""Start Google Chrome for a page check, and leave none of it behind."""
import asyncio
from contextlib import contextmanager
from functools import lru_cache
import os
from time import monotonic


# One computer runs this many checks at once. A check counts until Windows has removed its Chrome.
_AT_ONCE = 4


def launch(playwright, *, offline=True):
    # Static checks answer every request themselves, so Chrome never needs DNS. Live HTTP/HTTPS checks pass
    # offline=False. In a process of its own its network code can stop just after it starts, and the page then
    # waits until Windows has removed that process.
    args = ["--enable-features=NetworkServiceInProcess2"]
    if offline:
        args.insert(0, "--host-resolver-rules=MAP * ~NOTFOUND")
    return playwright.chromium.launch(channel="chrome", chromium_sandbox=True, timeout=0, args=args)


async def _close(target, timeout, owner):
    if target is None:
        return
    # Playwright cancels a pending protocol reply when the task that sent it is cancelled.
    # wait_for alone can instead time out inside the task that still has to stop the driver.
    try:
        await asyncio.wait_for(asyncio.create_task(target.close()), timeout)
    except asyncio.TimeoutError:
        if owner is None:
            raise  # No enclosing browser or driver to finish the close.


async def _stop(playwright, timeout):
    # Playwright 1.56's pipe reader completes stop() only after draining and reaping the driver.
    # Cancelling stop() cancels the reader's completion future, not the subprocess.
    stopping = asyncio.create_task(playwright.stop())
    try:
        await asyncio.wait((stopping,), timeout=timeout)
    finally:
        if not stopping.done():
            # Only the driver we started, never a borrowed browser or the caller's other children.
            driver = playwright._impl_obj._connection._transport._proc
            if driver.returncode is None:
                driver.kill()
        await asyncio.wait_for(stopping, timeout=5)


async def close_async(browser=None, playwright=None, *, context=None, context_timeout=10, browser_timeout=15, stop_timeout=15):
    """Close only the supplied resources, keeping the loop alive through driver shutdown."""
    try:
        await _close(context, context_timeout, browser or playwright)
    finally:
        try:
            await _close(browser, browser_timeout, playwright)
        finally:
            if playwright is not None:
                await _stop(playwright, stop_timeout)


@lru_cache
def _windows():
    """The few system calls that Python doesn't offer, and the type of their handles."""
    import ctypes
    from ctypes import c_int, c_uint32, c_void_p, c_wchar_p

    kernel = ctypes.WinDLL("kernel32")
    for name, result, *arguments in (
            ("CreateMutexW", c_void_p, c_void_p, c_int, c_wchar_p),
            ("ReleaseMutex", c_int, c_void_p),
            ("WaitForMultipleObjects", c_uint32, c_uint32, c_void_p, c_int, c_uint32),
            ("WaitForSingleObject", c_uint32, c_void_p, c_uint32),
            ("CreateJobObjectW", c_void_p, c_void_p, c_wchar_p),
            ("SetInformationJobObject", c_int, c_void_p, c_int, c_void_p, c_uint32),
            ("QueryInformationJobObject", c_int, c_void_p, c_int, c_void_p, c_uint32, c_void_p),
            ("AssignProcessToJobObject", c_int, c_void_p, c_void_p),
            ("GetCurrentProcess", c_void_p),
            ("OpenProcess", c_void_p, c_uint32, c_int, c_uint32),
            ("TerminateProcess", c_int, c_void_p, c_uint32),
            ("SetProcessInformation", c_int, c_void_p, c_int, c_void_p, c_uint32),
            ("SetPriorityClass", c_int, c_void_p, c_uint32),
            ("CreateToolhelp32Snapshot", c_void_p, c_uint32, c_uint32),
            ("Thread32First", c_int, c_void_p, c_void_p),
            ("Thread32Next", c_int, c_void_p, c_void_p),
            ("OpenThread", c_void_p, c_uint32, c_int, c_uint32),
            ("SetThreadPriority", c_int, c_void_p, c_int),
            ("CloseHandle", c_int, c_void_p)):
        call = getattr(kernel, name)
        call.restype, call.argtypes = result, arguments
    return ctypes, kernel


@contextmanager
def wait_for_turn(seconds=30, name="designverify"):
    """Hold one place until the check has closed its browser, not until the calling thread exits."""
    if os.name != "nt":
        yield
        return
    ctypes, kernel = _windows()
    places = (ctypes.c_void_p * _AT_ONCE)()
    try:
        for n in range(_AT_ONCE):
            places[n] = kernel.CreateMutexW(None, False, f"Local\\{name}-{n}")
            if not places[n]:
                raise ctypes.WinError()
        index = kernel.WaitForMultipleObjects(_AT_ONCE, places, False, int(seconds * 1000))
        if index == 0x102:
            raise ValueError(f"{_AT_ONCE} page checks are already running here, or Windows is still closing their browsers. "
                             "Nothing was measured. Wait a minute, then try again.")
        # WAIT_ABANDONED_0 also grants ownership: the previous worker exited while holding its place.
        if 0x80 <= index < 0x80 + _AT_ONCE:
            index -= 0x80
        if index >= _AT_ONCE:
            raise ctypes.WinError()
        owned, places[index] = places[index], None
    finally:
        for place in places:
            if place:
                kernel.CloseHandle(place)
    try:
        yield
    finally:
        try:
            if not kernel.ReleaseMutex(owned):
                raise ctypes.WinError()
        finally:
            kernel.CloseHandle(owned)


def tie_children():
    """Make every process started from here end with this one, even if it is killed. Return a function that ends them now.

    Only Windows needs this. Elsewhere Playwright's driver ends Chrome when its own input closes."""
    if os.name != "nt":
        return lambda seconds=0: None
    ctypes, kernel = _windows()
    from ctypes import byref, c_size_t, c_uint32, c_uint64, c_void_p, sizeof

    class Limits(ctypes.Structure):
        _fields_ = [("times", c_uint64 * 2), ("flags", c_uint32), ("sizes", c_size_t * 2), ("processes", c_uint32),
                    ("affinity", c_size_t), ("classes", c_uint32 * 2), ("transfers", c_uint64 * 6), ("memory", c_size_t * 4)]

    # Nothing closes this handle but the end of the process: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.
    job, limits = kernel.CreateJobObjectW(None, None), Limits(flags=0x2000)
    if not (kernel.SetInformationJobObject(job, 9, byref(limits), sizeof(limits))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        raise OSError("Windows would not tie Chrome to this process")

    def hurry(ended):
        """Give what is left of these processes normal speed and priority."""
        full_speed = (c_uint32 * 3)(1, 1, 0)
        for process in ended.values():
            kernel.SetProcessInformation(process, 4, full_speed, sizeof(full_speed))
            kernel.SetPriorityClass(process, 0x20)
        # Threads have a priority of their own. In each entry, the third number is a thread and the fourth its process.
        entry, listing = (c_uint32 * 7)(28), kernel.CreateToolhelp32Snapshot(4, 0)
        more = kernel.Thread32First(listing, entry)
        while more:
            if entry[3] in ended:
                thread = kernel.OpenThread(0x20, False, entry[2])
                kernel.SetThreadPriority(thread, 0)
                kernel.CloseHandle(thread)
            more = kernel.Thread32Next(listing, entry)
        kernel.CloseHandle(listing)

    def end(seconds=300):
        """End them, and wait until Windows has removed them or the time is up.

        The last threads of an ended Chrome often have a very low priority. On a busy computer they get no CPU time,
        and Windows then keeps the process and its memory for minutes."""
        held, deadline = {}, monotonic() + seconds
        while monotonic() < deadline:
            listed = (c_size_t * 1025)()
            kernel.QueryInformationJobObject(job, 3, listed, sizeof(listed), None)
            for pid in listed[1:1 + (listed[0] >> 32)]:
                if pid != os.getpid() and pid not in held:
                    held[pid] = kernel.OpenProcess(0x100201, False, pid)
                    kernel.TerminateProcess(held[pid], 1)
            left = {pid: process for pid, process in held.items() if process and kernel.WaitForSingleObject(process, 0)}
            if not left:
                return
            hurry(left)
            some = list(left.values())[:64]
            kernel.WaitForMultipleObjects(len(some), (c_void_p * len(some))(*some), True, 250)

    return end
