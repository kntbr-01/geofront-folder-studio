"""Identidad persistente de objetos Linux; nunca emplea st_dev como clave de disco.

Los identificadores de montaje/dispositivo siguen siendo controles transitorios.
Si el kernel no aporta evidencia suficiente, no se autoriza ninguna escritura.
"""
import ctypes
import fcntl
import os
import struct
import re

from . import backend as b

# ABI Linux UAPI (linux/btrfs.h y linux/stat.h), no comandos externos.
FS_INFO = 0x8400941f
INO_LOOKUP = 0xd0009412
AT_EMPTY_PATH = 0x1000
STATX_BTIME = 0x800

def filesystem(fd):
    mid = b._mount_id(fd)
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            a, sep, z = line.partition(" - ")
            if sep and a.split()[0] == str(mid):
                return z.split()[0]
    raise b.GFSError("Montaje no verificable.")

def btrfs_volume(fd):
    info = bytearray(1024)
    fcntl.ioctl(fd, FS_INFO, info, True)
    fsid = bytes(info[16:32]).hex()
    # INO_LOOKUP con treeid=0, objectid=256: consulta del subvolumen
    # del descriptor, accesible al usuario sin CAP_SYS_ADMIN.
    lookup = bytearray(4096)
    struct.pack_into("=QQ", lookup, 0, 0, 256)
    fcntl.ioctl(fd, INO_LOOKUP, lookup, True)
    tree = struct.unpack_from("=Q", lookup)[0]
    if not int(fsid, 16) or not tree:
        raise b.GFSError("UUID o subvolumen Btrfs no verificable.")
    return fsid, tree

def birth(fd):
    func = getattr(ctypes.CDLL(None, use_errno=True), "statx", None)
    if func is None:
        return None
    buf = ctypes.create_string_buffer(256)
    if func(fd, os.fsencode(""), AT_EMPTY_PATH, STATX_BTIME, ctypes.byref(buf)) != 0:
        return None
    if not struct.unpack_from("=I", buf)[0] & STATX_BTIME:
        return None
    sec, ns = struct.unpack_from("=qI", buf, 80)
    return [sec, ns] if 0 <= ns < 10**9 and (sec or ns) else None

def handle(fd):
    fn = getattr(ctypes.CDLL(None, use_errno=True), "name_to_handle_at", None)
    if fn is None:
        return None
    # struct file_handle: unsigned int bytes, int type, unsigned char data[]
    buf = ctypes.create_string_buffer(136)
    struct.pack_into("=I", buf, 0, 128)
    mount = ctypes.c_int()
    if fn(fd, b"", ctypes.byref(buf), ctypes.byref(mount), AT_EMPTY_PATH) != 0:
        # AT_EMPTY_PATH requiere capacidad en algunos kernels; procfs
        # apunta al descriptor ya abierto, no a una ruta elegida por el usuario.
        struct.pack_into("=I", buf, 0, 128)
        if fn(-100, os.fsencode(f"/proc/self/fd/{fd}"), ctypes.byref(buf), ctypes.byref(mount), 0x400) != 0:
            return None
    size, typ = struct.unpack_from("=Ii", buf)
    if not 0 < size <= 128:
        return None
    return [typ, bytes(buf[8:8+size]).hex()]

def stable(fd):
    try:
        st = os.fstat(fd)
        fs = filesystem(fd)
        subvol = None
        if fs == "btrfs":
            fsid, subvol = btrfs_volume(fd)
        elif fs == "tmpfs":
            # Laboratorio efímero: nunca reaprovechar tras arrancar.
            with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
                fsid = f.read().strip() + ":" + str(st.st_dev)
        elif fs in {"ext2", "ext3", "ext4", "xfs", "f2fs"}:
            fsid = format(os.fstatvfs(fd).f_fsid, "x")
            if fsid == "0":
                raise b.GFSError("ID persistente del sistema de archivos no disponible.")
        else:
            raise b.GFSError(f"Identidad persistente no verificada para {fs}.")
        generation = handle(fd)
        created = birth(fd)
        if generation is None and created is None:
            raise b.GFSError("El kernel no aporta generación ni fecha de creación; no escribir.")
        result = {"v": 1, "fs": fs, "fsid": fsid, "subvol": subvol,
                  "ino": st.st_ino, "birth": created, "handle": generation}
        if not valid(result) or b._identity(st) != b._identity(os.fstat(fd)):
            raise b.Conflict("Identidad del descriptor no verificable.")
        return result
    except (OSError, ValueError, AttributeError) as exc:
        raise b.GFSError("No se pudo verificar la identidad persistente; no escribir.") from exc

def valid(val):
    if not isinstance(val, dict) or set(val) != {"v","fs","fsid","subvol","ino","birth","handle"}:
        return False
    if val["v"] != 1 or not isinstance(val["fsid"], str) or not val["fsid"] or type(val["ino"]) is not int or val["ino"] <= 0:
        return False
    if val["fs"] == "btrfs":
        if not re.fullmatch(r"[0-9a-f]{32}", val["fsid"]) or type(val["subvol"]) is not int or val["subvol"] <= 0:
            return False
    elif val["fs"] not in {"tmpfs","ext2","ext3","ext4","xfs","f2fs"} or val["subvol"] is not None:
        return False
    t, h = val["birth"], val["handle"]
    return (t is not None or h is not None) and (
        t is None or isinstance(t,list) and len(t)==2 and all(type(n) is int for n in t) and 0<=t[1]<10**9
    ) and (h is None or isinstance(h,list) and len(h)==2 and type(h[0]) is int and isinstance(h[1],str) and
           bool(re.fullmatch(r"(?:[a-f0-9]{2}){1,128}",h[1])))
