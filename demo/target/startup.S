.syntax unified
.cpu cortex-m3
.thumb

.section .isr_vector,"a",%progbits
.global vectors
vectors:
    .word _stack_top
    .word Reset_Handler
    .word Default_Handler /* NMI */
    .word Default_Handler /* HardFault */
    .word Default_Handler /* MemManage */
    .word Default_Handler /* BusFault */
    .word Default_Handler /* UsageFault */
    .word 0, 0, 0, 0
    .word Default_Handler /* SVCall */
    .word Default_Handler /* DebugMonitor */
    .word 0
    .word Default_Handler /* PendSV */
    .word Default_Handler /* SysTick */
    .rept 43
    .word Default_Handler
    .endr

.section .text.Reset_Handler,"ax",%progbits
.global Reset_Handler
.type Reset_Handler,%function
.thumb_func
Reset_Handler:
    cpsid i
    ldr r0, =_data_load
    ldr r1, =_data_start
    ldr r2, =_data_end
1:  cmp r1, r2
    bhs 2f
    ldr r3, [r0], #4
    str r3, [r1], #4
    b 1b
2:  movs r3, #0
    ldr r1, =_bss_start
    ldr r2, =_bss_end
3:  cmp r1, r2
    bhs 4f
    str r3, [r1], #4
    b 3b
4:  ldr r1, =_witness_start
    ldr r2, =_witness_end
5:  cmp r1, r2
    bhs 6f
    str r3, [r1], #4
    b 5b
6:  ldr r0, =0xe000ed08
    ldr r1, =vectors
    str r1, [r0]
    dsb
    isb
    bl main
    b Default_Handler
.size Reset_Handler, .-Reset_Handler

.section .text.Default_Handler,"ax",%progbits
.global Default_Handler
.type Default_Handler,%function
.thumb_func
Default_Handler:
    b Default_Handler
.size Default_Handler, .-Default_Handler
