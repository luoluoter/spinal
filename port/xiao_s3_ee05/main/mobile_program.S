/* Private input to the phone linker. Never flash this placeholder build. */
.section .text.ee05_mobile,"ax",@progbits
.balign 4
.global ee05_mobile_program
.type ee05_mobile_program,@function
ee05_mobile_program:
    .ascii "BODY-EE05-CODE01"
    .space 8176
.size ee05_mobile_program, .-ee05_mobile_program
