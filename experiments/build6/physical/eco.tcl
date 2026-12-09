read_liberty /libs/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_slow_1p08V_125C.lib
read_liberty /libs/sg13cmos5l_sram/lib/RM_IHPSG13_1P_512x16_c2_bm_bist_slow_1p08V_125C.lib
set core tt_um_stephen_ebert_flex6
set base /input/45-openroad-resizertimingpostgrt/$core
read_db $base.odb
read_sdc /work/stock.sdc
set_wire_rc -layer Metal2
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set block [ord::get_db_block]
set count 0
global_route -start_incremental
proc addbuff {pin x y strength} {
    global count
    incr count
    insert_buffer -buffer_cell sg13cmos5l_buf_$strength -load_pins [list $pin] -location [list $x $y] -buffer_name ECO_buffer_$count -net_name ECO_net_$count
}
set rams {}
foreach inst [$block getInsts] {
    if {[[$inst getMaster] getName] eq "RM_IHPSG13_1P_512x16_c2_bm_bist"} {lappend rams $inst}
}
foreach inst $rams {
    set name [$inst getName]
    foreach t [$inst getITerms] {
        set pin [[$t getMTerm] getName]
        if {[string match A_ADDR* $pin]} {
            set driver [[$t getNet] getFirstOutput]
            set typ [[[ $driver getInst] getMaster] getName]
            if {$typ ne "sg13cmos5l_o21ai_1"} continue
            lassign [$driver getAvgXY] legal dx dy
            lassign [$t getAvgXY] legal tx ty
            if {abs($dx-$tx)+abs($dy-$ty)<55000} continue
            set x [expr {($dx*0.88+$tx*0.12)/1000.0}]
            set y [expr {($dy*0.88+$ty*0.12)/1000.0}]
            puts "BUFFER $name/$pin $x $y"
            addbuff "$name/$pin" $x $y 4
        }
        if {$name eq "shared_memory.dmem" && $pin eq "A_DOUT\[6\]"} {
            lassign [$t getAvgXY] legal dx dy
            set pins {}
            foreach s [[$t getNet] getITerms] {
                if {[[$s getMTerm] getIoType] eq "INPUT"} {
                    lappend pins "[[$s getInst] getName]/[[$s getMTerm] getName]"
                }
            }
            puts "DMEM $pins"
            insert_buffer -buffer_cell sg13cmos5l_buf_4 -load_pins $pins -location [list [expr {$dx/1000.0}] 312] -buffer_name ECO_dmem -net_name ECO_dmem_n
        }
    }
}
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins {_24429_/A _24419_/A _24208_/A _24207_/A} -location {732 338} -buffer_name ECO_fanout -net_name ECO_fanout_n
# Reuse a nearer branch of the same buffered combinational enable.
set pin [[$block findInst _22432_] findITerm A]
if {[[$pin getNet] getName] ne "net1535"} {error "unexpected status enable"}
$pin disconnect
$pin connect [$block findNet net1518]
addbuff _22432_/A 738 633 4
global_connect
detailed_placement
check_placement -verbose
global_route -end_incremental -allow_congestion
estimate_parasitics -global_routing
report_checks -path_delay max -format summary -digits 6
report_checks -path_delay min -format summary -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators
write_db /work/improved.odb
write_verilog /work/improved.v
write_def /work/improved.def
