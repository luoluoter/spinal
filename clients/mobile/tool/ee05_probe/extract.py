"""Extract the linked IROM function from the final image for the independent CPU probe."""
from pathlib import Path
from struct import unpack_from
import sys
from hashlib import sha256

root = Path(sys.argv[1])
image = (root / 'sample.bin').read_bytes()
elf = (root / 'sample.elf').read_bytes()
entry = unpack_from('<I', elf, 24)[0]
size = unpack_from('<I', elf, 68)[0]
assert entry == 84 and 0 < size <= 4096
assert sha256(image[:-32]).digest() == image[-32:]
pos, hits = 24, []
for i in range(image[1]):
    addr, n = unpack_from('<II', image, pos)
    pos += 8
    if 0x42000000 <= addr < 0x44000000:
        start = image.index(elf[entry:entry+size], pos, pos+n)
        assert (start - pos + addr) % 4 == 0 and start + 8192 <= pos+n
        hits.append(image[start:start+8192])
    pos += n
assert len(hits) == 1
(root / 'linked.bin').write_bytes(hits[0])
