# Only for the pinned LibreLane 3.1.0 post-global-route checkpoint.
# The three arguments are absolute paths to the PDK libraries, ODB and SDC.
lassign $argv libs odb sdc
read_liberty $libs/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_fast_1p32V_m40C.lib
read_liberty $libs/sg13cmos5l_sram/lib/RM_IHPSG13_1P_512x16_c2_bm_bist_fast_1p32V_m55C.lib
read_db $odb
read_sdc $sdc
set_wire_rc -layer Metal2
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set block [ord::get_db_block]
global_route -start_incremental

proc isolate {label loads x y} {
    puts "ISOLATE $label $x $y $loads"
    insert_buffer -buffer_cell sg13cmos5l_buf_4 -load_pins $loads \
        -location [list $x $y] -buffer_name Trial_$label -net_name TrialNet_$label
}

# Split only distant sink clusters. Preserve the two nearby hold taps.
isolate owner {_29006_/C _34754_/A1 _34766_/B2} 690 622
isolate select {_29528_/A _20322_/A2 _25995_/A1} 825 678
isolate decode {_32508_/A1 _32530_/A} 755 635
set count 0
foreach inst [$block getInsts] {
    if {[[$inst getMaster] getName] ne "RM_IHPSG13_1P_512x16_c2_bm_bist"} continue
    set name [string map [list "\\" ""] [$inst getName]]
    set pos [lindex [$inst getLocation] 0]
    switch $pos {
        205000  {set input_bits {9}}
        500000  {set input_bits {1 3 5 6 7}}
        1095000 {set input_bits {4 6 8 9}}
        default {continue}
    }
    foreach term [$inst getITerms] {
        set pin [[$term getMTerm] getName]
        if {![regexp {^A_(DIN|DOUT|ADDR)\[([0-9]+)\]$} $pin _ kind bit]} continue
        set loads {}
        set y [expr {$pos == 205000 ? 325 : 386}]
        if {$kind eq "DIN" && $bit in $input_bits} {
            set loads [list "$name/$pin"]
        } elseif {$kind eq "ADDR" && $pos == 1095000 && $bit in {4 5}} {
            set loads [list "$name/$pin"]
            set y [expr {$bit == 4 ? 393 : 385}]
        } elseif {$kind eq "DOUT" && $pos == 500000 && $bit == 14} {
            foreach sink [[$term getNet] getITerms] {
                if {[[$sink getMTerm] getIoType] eq "INPUT"} {
                    lappend loads "[[$sink getInst] getName]/[[$sink getMTerm] getName]"
                }
            }
            if {[llength $loads] != 8} {error "Unexpected instruction fanout"}
            set y 397
        }
        if {![llength $loads]} continue
        lassign [$term getAvgXY] legal dx dy
        if {!$legal} {error "No pin coordinate"}
        isolate ram[incr count] $loads [expr {$dx/1000.0}] $y
    }
}
if {$count != 13} {error "Unexpected SRAM branch count $count"}

# The extracted route in run 51706517852 left two limits unmet. Put the
# four instruction loads behind one buffer near engine 2's DOUT[8] pin.
isolate inst2d8 {fanout2040/A _33572_/A _32027_/A _29817_/B2} 1245.12 396.90
# Split the long run from _20480_/Y to engine 3's address input. Row 82
# matches the inserted cell's power rails. Row 81 is mirrored.
isolate addr3b6 {{engines[3].core.sram_store.imem/A_ADDR[6]}} 1409.28 313.74
# Run 51758361652 reported zero violations, but the unfiltered fast-corner
# report put engine 3's DOUT[0] at 64.223 fF against a 64 fF limit.
isolate inst3d0 {wire2037/A fanout2036/A} 1397.76 306.18

global_connect
detailed_placement -incremental -use_diamond_legalizer
check_placement -verbose
global_route -end_incremental -allow_congestion
write_db trial.odb
write_verilog trial.nl.v
write_verilog -include_pwr_gnd trial.pnl.v
write_def trial.def
