"""Per-process energy meter for macOS on Apple Silicon (no admin rights needed).

macOS keeps a hardware-model-based energy counter for every process and exposes
it through proc_pid_rusage(RUSAGE_INFO_V6).  We read it before and after some
work and subtract.  What it covers: CPU-core energy attributed to this process.
What it does NOT cover: display, SSD, most DRAM energy, or the rest of the Mac.
"""
import ctypes, ctypes.util

_lib = ctypes.CDLL(ctypes.util.find_library("System"), use_errno=True)

class RusageV6(ctypes.Structure):
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "user_time", "system_time", "pkg_idle_wkups", "interrupt_wkups", "pageins",
        "wired_size", "resident_size", "phys_footprint", "proc_start_abstime",
        "proc_exit_abstime", "child_user_time", "child_system_time",
        "child_pkg_idle_wkups", "child_interrupt_wkups", "child_pageins",
        "child_elapsed_abstime", "diskio_bytesread", "diskio_byteswritten",
        "cpu_time_qos_default", "cpu_time_qos_maintenance", "cpu_time_qos_background",
        "cpu_time_qos_utility", "cpu_time_qos_legacy", "cpu_time_qos_user_initiated",
        "cpu_time_qos_user_interactive", "billed_system_time", "serviced_system_time",
        "logical_writes", "lifetime_max_phys_footprint", "instructions", "cycles",
        "billed_energy", "serviced_energy", "interval_max_phys_footprint",
        "runnable_time", "flags", "user_ptime", "system_ptime", "pinstructions",
        "pcycles", "energy_nj", "penergy_nj", "secure_time_in_system",
        "secure_ptime_in_system", "neural_footprint", "lifetime_max_neural_footprint",
        "interval_max_neural_footprint")] + [("reserved", ctypes.c_uint64 * 9)]

class Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]
_tb = Timebase(); _lib.mach_timebase_info(ctypes.byref(_tb))
_TICK = _tb.numer / _tb.denom / 1e9

def read(pid):
    r = RusageV6()
    if _lib.proc_pid_rusage(ctypes.c_int(pid), ctypes.c_int(6), ctypes.byref(r)) != 0:
        raise OSError(ctypes.get_errno(), "proc_pid_rusage failed")
    return {"joules": r.energy_nj / 1e9, "p_joules": r.penergy_nj / 1e9,
            "cpu_s": (r.user_time + r.system_time) * _TICK,
            "p_cpu_s": (r.user_ptime + r.system_ptime) * _TICK,
            "instructions": r.instructions, "p_instructions": r.pinstructions,
            "cycles": r.cycles, "rss_mb": r.resident_size / 1e6,
            "peak_mb": r.lifetime_max_phys_footprint / 1e6}

def delta(a, b):
    return {k: (b[k] if k in ("rss_mb", "peak_mb") else b[k] - a[k]) for k in b}
