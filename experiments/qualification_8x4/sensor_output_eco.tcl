# The default sensor data output shares a hold-protected fanout tree with
# internal loads. Tap its launching Q for just the P1 output mux input.
# Keep the hold cell and buffer feeding the seven other loads.
set block [ord::get_db_block]
proc buscraft_pin {block name cell} {
    set pin [$block findITerm $name]
    if {$pin eq "NULL" || [[[$pin getInst] getMaster] getName] ne "sg13cmos5l_$cell"} {
        error "Unexpected ID4 cell at $name"
    }
    return $pin
}
set launch [buscraft_pin $block _38045_/Q dfrbpq_1]
set delay_in [buscraft_pin $block hold13011/A dlygate4sd3_1]
set delay_out [buscraft_pin $block hold13011/X dlygate4sd3_1]
set branch_in [buscraft_pin $block fanout3218/A buf_1]
set branch_out [buscraft_pin $block fanout3218/X buf_1]
set output_mux [buscraft_pin $block _19801_/B1 a22oi_1]
set original [$branch_out getNet]
set direct [$launch getNet]
if {[$delay_in getNet] ne $direct || [$delay_out getNet] ne [$branch_in getNet] ||
    [$output_mux getNet] ne $original || [$original getName] ne "net3218" ||
    [llength [$direct getITerms]] != 4 || [llength [$original getITerms]] != 9} {
    error "Unexpected ID4 sensor output branch"
}

# Strengthen the final NOR, whose only signal sink is the pad-facing buffer.
set output_gate [buscraft_pin $block _19807_/Y nor2_1]
set buffer_in [buscraft_pin $block wire13379/A buf_2]
set buffer_out [buscraft_pin $block wire13379/X buf_2]
if {[$output_gate getNet] ne [$buffer_in getNet] ||
    [llength [[$output_gate getNet] getITerms]] != 2 ||
    [[$buffer_out getNet] getName] ne {uio_out[1]}} {
    error "Unexpected ID4 output driver chain"
}

disconnect_pin [get_nets -of_objects [get_pins fanout3218/X]] [get_pins _19801_/B1]
connect_pin [get_nets -of_objects [get_pins _38045_/Q]] [get_pins _19801_/B1]
replace_cell _19807_ sg13cmos5l_nor2_2
if {[$output_mux getNet] ne $direct || [llength [$direct getITerms]] != 5 ||
    [llength [$original getITerms]] != 8 || [$delay_in getNet] ne $direct ||
    [$branch_out getNet] ne $original} {
    error "Incorrect ID4 sensor output reconnection"
}
buscraft_pin $block _19807_/Y nor2_2
puts {Buscraft ID4 sensor ECO: _38045_/Q drives _19801_/B1 directly; seven sibling loads remain on fanout3218; _19807_ drives P1 using nor2_2}
