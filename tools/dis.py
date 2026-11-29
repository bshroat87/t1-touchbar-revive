#!/usr/bin/env python3
"""Annotated Thumb disassembler for restored_external (armv7k Mach-O).
Resolves movw/movt + add pc string refs, CFStrings and import stubs.
usage: dis.py BINARY find "<string>"      -> code addresses referencing it
       dis.py BINARY func 0xADDR [len]    -> disassemble from addr with annotations
"""
import sys, lief, struct
from capstone import Cs, CS_ARCH_ARM, CS_MODE_THUMB
from capstone.arm import ARM_OP_REG, ARM_OP_IMM

B = lief.parse(sys.argv[1])
raw = open(sys.argv[1], 'rb').read()
segs = [(s.virtual_address, s.offset, s.size, s.name) for s in B.sections]

def sec(name):
    return next(s for s in B.sections if s.name == name)

def rd(addr, n):
    for va, off, sz, _ in segs:
        if va <= addr < va + sz:
            return raw[off + addr - va: off + addr - va + n]
    return None

def cstr(addr):
    b = rd(addr, 300)
    if not b: return None
    e = b.find(b'\0')
    s = b[:e if e >= 0 else 300]
    try:
        t = s.decode()
    except Exception:
        return None
    return t if t and all(32 <= ord(c) < 127 or c in '\n\t' for c in t) else None

cs_lo = sec('__cstring'); cf = sec('__cfstring')
def describe(addr):
    if cf.virtual_address <= addr < cf.virtual_address + cf.size:
        p = struct.unpack('<I', rd(addr + 8, 4))[0]
        return '@"%s"' % cstr(p)
    if cs_lo.virtual_address <= addr < cs_lo.virtual_address + cs_lo.size:
        return '"%s"' % cstr(addr)
    return None

# import stubs: __symbolstub1 entries are 4 bytes each, mapped to lazy symbol pointers in order
stubs = {}
ss = sec('__symbolstub1'); ls = sec('__lazy_symbol')
lazy_names = {}
for b in B.bindings:
    try:
        lazy_names[b.address] = b.symbol.name
    except Exception:
        pass
for i in range(ss.size // 4):
    stubs[ss.virtual_address + i * 4] = lazy_names.get(ls.virtual_address + i * 4, '?')
# data pointers (nl_symbol_ptr / got) for things like ldr from imported globals
datasyms = dict(lazy_names)

text = sec('__text')
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB); md.detail = True

def disasm(start, length):
    code = rd(start, length)
    return list(md.disasm(code, start))

def annotate(insns):
    regs = {}
    out = []
    for i in insns:
        note = ''
        ops = i.operands
        m = i.mnemonic
        if m.startswith('movw') and len(ops) == 2 and ops[1].type == ARM_OP_IMM:
            regs[ops[0].reg] = ops[1].imm & 0xffff
        elif m.startswith('movt') and len(ops) == 2 and ops[0].reg in regs:
            regs[ops[0].reg] = (regs[ops[0].reg] & 0xffff) | ((ops[1].imm & 0xffff) << 16)
        elif m.startswith('add') and len(ops) >= 2 and ops[-1].type == ARM_OP_REG and i.reg_name(ops[-1].reg) == 'pc' and ops[0].reg in regs:
            tgt = (regs.pop(ops[0].reg) + i.address + 4) & 0xffffffff
            d = describe(tgt) or ('%s' % datasyms.get(tgt, hex(tgt)))
            note = d
        elif m in ('bl', 'blx', 'b.w', 'b') and ops and ops[0].type == ARM_OP_IMM:
            t = ops[0].imm
            if t in stubs:
                note = stubs[t]
        out.append((i.address, '%s %s' % (i.mnemonic, i.op_str), note))
    return out

if sys.argv[2] == 'find':
    needle = sys.argv[3]
    fs = sorted(set(f & ~1 for f in B.function_starts.functions)) if B.has_function_starts else []
    fs = [f for f in fs if text.virtual_address <= f < text.virtual_address + text.size] or [text.virtual_address]
    fs.append(text.virtual_address + text.size)
    for a0, a1 in zip(fs, fs[1:]):
        for a, t, n in annotate(disasm(a0, a1 - a0)):
            if n and needle in n:
                print(hex(a), t, '  ; func', hex(a0), n)
elif sys.argv[2] == 'func':
    a = int(sys.argv[3], 16); ln = int(sys.argv[4], 16) if len(sys.argv) > 4 else 0x400
    for ad, t, n in annotate(disasm(a, ln)):
        print('%08x  %-40s %s' % (ad, t, ('; ' + n) if n else ''))
