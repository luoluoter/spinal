// Windowed ABI for TIME_STOP_ABI (TST2). a4 retains the IO table across callx8.
// Assemble with xtensa-esp32s3-elf-as --no-transform. Rectangles replace tile.
.text
.global panel
panel:
 entry a1, 32
 l32i.n a4, a3, 0
 bnei a2, 3, paint
 movi a5, 0x54
 slli a5, a5, 8
 addi a5, a5, 0x53
 slli a5, a5, 8
 addi a5, a5, 0x54
 slli a5, a5, 8
 addi a5, a5, 0x32
 s32i.n a5, a4, 0
 movi.n a2, 0
 retw.n
paint:
 l32i.n a5, a4, 4
tile:
 l32i.n a10, a4, 0
 movi a11, 10
 movi a12, 20
 movi a13, 320
 movi a14, 172
 movi a15, 255
 slli a15, a15, 8
 movi a6, 255
 or a15, a15, a6
 callx8 a5
finish:
 l32i.n a10, a4, 0
 l32i.n a5, a4, 12
 callx8 a5
 movi.n a2, 0
 retw.n
