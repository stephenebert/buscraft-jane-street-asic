ENTRY(Reset_Handler)

MEMORY
{
    FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 64K
    RAM (rwx)  : ORIGIN = 0x20000000, LENGTH = 20K
}

_stack_top = ORIGIN(RAM) + LENGTH(RAM);
SECTIONS
{
    .isr_vector : { KEEP(*(.isr_vector)) } > FLASH
    .text : { *(.text*) *(.rodata*) . = ALIGN(4); } > FLASH
    .ARM.extab : { *(.ARM.extab*) } > FLASH
    .ARM.exidx : { *(.ARM.exidx*) } > FLASH
    .witness (NOLOAD) :
    {
        _witness_start = .;
        KEEP(*(.witness))
        . = ALIGN(4);
        _witness_end = .;
    } > RAM
    .data :
    {
        _data_start = .;
        *(.data*)
        . = ALIGN(4);
        _data_end = .;
    } > RAM AT > FLASH
    _data_load = LOADADDR(.data);
    .bss (NOLOAD) :
    {
        _bss_start = .;
        *(.bss*) *(COMMON)
        . = ALIGN(4);
        _bss_end = .;
    } > RAM
    /DISCARD/ : { *(.comment) *(.note*) }
    ASSERT(ADDR(.isr_vector) == 0x08000000, "wrong vector location")
    ASSERT(demo_witness == 0x20000000, "wrong witness location")
    ASSERT(SIZEOF(.witness) == 24, "wrong witness size")
    ASSERT(_bss_end <= _stack_top - 2048, "less than 2 KiB stack space")
}
