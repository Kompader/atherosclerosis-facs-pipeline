"""Minimal FCS metadata reader and float-list-mode fixture writer.

The real-data path reads TEXT metadata only; FlowJo performs compensation,
transforms and gating. This writer is solely for synthetic fixtures.
"""
from pathlib import Path
import hashlib
import struct


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()


def read_text(path):
    """Read primary FCS 3.0/3.1 TEXT, including doubled-delimiter escapes."""
    path = Path(path)
    with path.open("rb") as handle:
        header = handle.read(58)
        if len(header) != 58 or header[:6] not in (b"FCS3.0", b"FCS3.1"):
            raise ValueError(f"{path.name}: expected FCS 3.0/3.1")
        start, end = int(header[10:18]), int(header[18:26])
        if start < 58 or end < start or end >= path.stat().st_size or end-start > 20_000_000:
            raise ValueError(f"{path.name}: invalid TEXT offsets")
        handle.seek(start)
        raw = handle.read(end-start+1)
    delim = raw[:1]
    if not delim or raw[-1:] != delim:
        raise ValueError(f"{path.name}: malformed TEXT segment")
    tokens, value, i = [], bytearray(), 1
    while i < len(raw):
        if raw[i:i+1] == delim:
            if i+1 < len(raw) and raw[i+1:i+2] == delim:
                value.extend(delim); i += 2; continue
            tokens.append(bytes(value).decode("utf-8", errors="replace")); value.clear()
        else:
            value.append(raw[i])
        i += 1
    if value or len(tokens)%2:
        raise ValueError(f"{path.name}: malformed keyword/value pairs")
    pairs = list(zip(tokens[::2],tokens[1::2]))
    metadata = {k.upper():v for k,v in pairs}
    if len(metadata)!=len(pairs):
        raise ValueError(f"{path.name}: duplicate FCS keywords")
    if int(metadata["$TOT"]) < 0 or int(metadata["$PAR"]) <= 0:
        raise ValueError(f"{path.name}: invalid event/parameter count")
    if metadata.get("$MODE") != "L" or metadata.get("$NEXTDATA","0") != "0":
        raise ValueError(f"{path.name}: expected one list-mode dataset")
    return metadata


def write_fixture(path, channels, events):
    """Write an uncompressed FCS 3.1 float32 single dataset."""
    path = Path(path)
    buf = bytearray()
    for event in events:
        buf.extend(struct.pack("<"+"f"*len(channels), *event))
    kw = {"$BEGINANALYSIS":"0","$ENDANALYSIS":"0","$BEGINSTEXT":"0","$ENDSTEXT":"0",
          "$BEGINDATA":"00000000","$ENDDATA":"00000000","$BYTEORD":"1,2,3,4",
          "$DATATYPE":"F","$MODE":"L","$NEXTDATA":"0","$PAR":str(len(channels)),
          "$TOT":str(len(events)),"$FIL":path.name,"$CYT":"Synthetic fixture (not instrument data)"}
    for i, channel in enumerate(channels,1):
        kw.update({f"$P{i}N":channel,f"$P{i}S":channel,f"$P{i}B":"32",f"$P{i}E":"0,0",f"$P{i}R":"262144"})
    def encode():
        return ("|"+"|".join(v.replace("|","||") for pair in kw.items() for v in pair)+"|").encode("ascii")
    text = encode()
    begin = 58+len(text)
    end = begin+len(buf)-1
    kw["$BEGINDATA"],kw["$ENDDATA"]=f"{begin:08d}",f"{end:08d}"
    text=encode()
    assert begin == 58+len(text)
    header=b"FCS3.1    "+b"".join(f"{v:8d}".encode("ascii") for v in (58,begin-1,begin,end,0,0))
    assert len(header)==58
    path.write_bytes(header+text+buf)
