#!/usr/bin/env python3
"""Disassemble an x86-64 EFI PE with rip-relative string annotations.
usage: dis64.py FILE            -> full .text listing
"""
import sys, lief
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
from capstone.x86 import X86_OP_MEM, X86_REG_RIP

pe = lief.parse(sys.argv[1])
base = pe.optional_header.imagebase
img = {}
for s in pe.sections:
    img[s.virtual_address] = bytes(s.content)

def read(rva, n):
    for va, data in img.items():
        if va <= rva < va + len(data):
            return data[rva - va: rva - va + n]
    return b''

def sdesc(rva):
    b = read(rva, 160)
    if not b:
        return None
    # utf-16
    if len(b) > 4 and b[1] == 0 and 32 <= b[0] < 127:
        out = ''
        for i in range(0, len(b) - 1, 2):
            c = b[i] | (b[i + 1] << 8)
            if c == 0: break
            if c > 126 or c < 32: return None
            out += chr(c)
        return 'L"%s"' % out if len(out) >= 3 else None
    e = b.find(b'\0')
    s = b[:e] if e >= 0 else b
    if len(s) >= 3 and all(32 <= c < 127 for c in s):
        return '"%s"' % s.decode()
    return None

text = next(s for s in pe.sections if s.name.startswith('.text'))
md = Cs(CS_ARCH_X86, CS_MODE_64); md.detail = True
for i in md.disasm(bytes(text.content), text.virtual_address):
    note = ''
    for op in i.operands:
        if op.type == X86_OP_MEM and op.mem.base == X86_REG_RIP:
            tgt = i.address + i.size + op.mem.disp
            d = sdesc(tgt)
            note = d if d else 'rva %#x' % tgt
            if not d:
                raw = read(tgt, 16)
                note += ' [' + raw.hex() + ']'
    if i.mnemonic in ('mov', 'cmp') and i.operands and i.operands[-1].type == 2:
        v = i.operands[-1].imm
        if 0x20202020 <= v <= 0x7a7a7a7a:
            try:
                tag = v.to_bytes(4, 'little').decode()
                if tag.isprintable(): note += " '%s'/'%s'" % (tag, tag[::-1])
            except Exception:
                pass
    print('%06x  %-50s %s' % (i.address, (i.mnemonic + ' ' + i.op_str)[:50], ('; ' + note) if note else ''))
