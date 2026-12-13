"""Bounded protobuf wire reader and observed local HSAR packet framing."""
import struct

def varint(data, pos):
    value = 0
    for shift in range(0, 70, 7):
        if pos >= len(data):
            raise ValueError('truncated varint')
        byte = data[pos]; pos += 1
        value |= (byte & 127) << shift
        if byte < 128:
            if value >= 1 << 64:
                raise ValueError('varint overflow')
            return value, pos
    raise ValueError('varint overflow')

def fields(data):
    pos = 0
    result = []
    while pos < len(data):
        key, pos = varint(data, pos)
        field, wire = key >> 3, key & 7
        if not 0 < field < (1 << 29):
            raise ValueError('invalid field number')
        if wire == 0:
            value, pos = varint(data, pos)
        elif wire in (1, 2, 5):
            if wire == 2:
                size, pos = varint(data, pos)
            else:
                size = 8 if wire == 1 else 4
            if pos + size > len(data):
                raise ValueError('truncated field')
            value = data[pos:pos+size]; pos += size
        else:
            raise ValueError('unsupported wire type')
        result.append((field, wire, value))
    return result

def one(data, field, default=None):
    return next((v for f, w, v in fields(data) if f == field), default)

def packets(data):
    pos = 0
    while pos < len(data):
        if pos + 20 > len(data):
            raise ValueError(f'truncated packet header at {pos}')
        timestamp, size, opcode, payload_size = struct.unpack_from('<QIII', data, pos)
        if size != 8 + payload_size or pos + 12 + size > len(data):
            raise ValueError(f'invalid packet size at {pos}')
        yield pos, timestamp, opcode, data[pos+20:pos+20+payload_size]
        pos += 12 + size
