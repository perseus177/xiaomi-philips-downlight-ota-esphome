ENTRY(copier_main)
MEMORY
{
  iram (rx) : org = 0x40100000, len = 0x8000
  dram (rw) : org = 0x3ffe8000, len = 0x8000
}
SECTIONS
{
  .text : { *(.literal .text .literal.* .text.*) } > iram
  .data : { *(.rodata .rodata.* .data .data.*) . = ALIGN(4); } > dram
  .bss (NOLOAD) : { . = ALIGN(16); *(.bss .bss.* COMMON) } > dram
  /DISCARD/ : { *(.comment) *(.xtensa.info) *(.xt.*) }
}
