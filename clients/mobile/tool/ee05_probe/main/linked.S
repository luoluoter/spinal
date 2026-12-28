.section .text.ink_probe,"ax",@progbits
.balign 4
.global linked
.type linked,@function
linked:
.incbin "linked.bin"
.size linked, .-linked
