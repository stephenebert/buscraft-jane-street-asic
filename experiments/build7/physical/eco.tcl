read_liberty /libs/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_fast_1p32V_m40C.lib
read_liberty /libs/sg13cmos5l_sram/lib/RM_IHPSG13_1P_512x16_c2_bm_bist_fast_1p32V_m55C.lib
set core tt_um_stephen_ebert_flex6
set base /input/45-openroad-resizertimingpostgrt/$core
read_db $base.odb
read_sdc /work/stock.sdc
set_wire_rc -layer Metal2
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
global_route -start_incremental
# Isolate long connections at the instruction SRAM data pins.
set block [ord::get_db_block]
set count 0
# Tap the equivalent status signal before the non-inverting delay tree.
set src [[[$block findInst hold9045] findITerm A] getNet]
set pin [[$block findInst _22328_] findITerm A]
if {[[$pin getNet] getName] ne "net9044"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22328_/A] -location [list 406.08 514.08] -buffer_name Status_22328_A -net_name StatusNet_22328_A
set src [[[$block findInst hold9546] findITerm A] getNet]
set pin [[$block findInst _22328_] findITerm B]
if {[[$pin getNet] getName] ne "net2634"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22328_/B] -location [list 374.4 404.46] -buffer_name Status_22328_B -net_name StatusNet_22328_B
set src [[[$block findInst hold9067] findITerm A] getNet]
set pin [[$block findInst _22329_] findITerm A]
if {[[$pin getNet] getName] ne "net9066"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22329_/A] -location [list 408.48 502.74] -buffer_name Status_22329_A -net_name StatusNet_22329_A
set src [[[$block findInst hold11373] findITerm A] getNet]
set pin [[$block findInst _22329_] findITerm B]
if {[[$pin getNet] getName] ne "net2624"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22329_/B] -location [list 387.36 404.46] -buffer_name Status_22329_B -net_name StatusNet_22329_B
set src [[[$block findInst hold9176] findITerm A] getNet]
set pin [[$block findInst _22330_] findITerm A]
if {[[$pin getNet] getName] ne "net9175"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22330_/A] -location [list 404.16 521.64] -buffer_name Status_22330_A -net_name StatusNet_22330_A
set src [[[$block findInst hold9592] findITerm A] getNet]
set pin [[$block findInst _22330_] findITerm B]
if {[[$pin getNet] getName] ne "net10902"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22330_/B] -location [list 417.12 408.24] -buffer_name Status_22330_B -net_name StatusNet_22330_B
set src [[[$block findInst hold9026] findITerm A] getNet]
set pin [[$block findInst _22331_] findITerm A]
if {[[$pin getNet] getName] ne "net9025"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22331_/A] -location [list 423.84 521.64] -buffer_name Status_22331_A -net_name StatusNet_22331_A
set src [[[$block findInst hold9576] findITerm A] getNet]
set pin [[$block findInst _22331_] findITerm B]
if {[[$pin getNet] getName] ne "net9575"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22331_/B] -location [list 402.72 404.46] -buffer_name Status_22331_B -net_name StatusNet_22331_B
set src [[[$block findInst hold8952] findITerm A] getNet]
set pin [[$block findInst _22386_] findITerm A]
if {[[$pin getNet] getName] ne "net8951"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22386_/A] -location [list 1011.36 548.1] -buffer_name Status_22386_A -net_name StatusNet_22386_A
set src [[[$block findInst hold11357] findITerm A] getNet]
set pin [[$block findInst _22386_] findITerm B]
if {[[$pin getNet] getName] ne "net2414"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22386_/B] -location [list 1057.92 623.7] -buffer_name Status_22386_B -net_name StatusNet_22386_B
set src [[[$block findInst hold9003] findITerm A] getNet]
set pin [[$block findInst _22389_] findITerm A]
if {[[$pin getNet] getName] ne "net9002"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22389_/A] -location [list 1014.72 540.54] -buffer_name Status_22389_A -net_name StatusNet_22389_A
set src [[[$block findInst fanout2413] findITerm A] getNet]
set pin [[$block findInst _22389_] findITerm B]
if {[[$pin getNet] getName] ne "net2409"} {error "wrong compare signal"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22389_/B] -location [list 1071.84 608.58] -buffer_name Status_22389_B -net_name StatusNet_22389_B
set cell [$block findInst _22332_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor4_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22333_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nand2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22339_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22496_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22497_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor4_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22498_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22390_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor4_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22391_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nand2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22396_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22594_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22595_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
set cell [$block findInst _22546_]
set stronger [[ord::get_db] findMaster sg13cmos5l_nor2_2]
if {![$cell swapMaster $stronger]} {error "drive change failed"}
foreach inst [$block getInsts] {
    if {[[$inst getMaster] getName] ne "RM_IHPSG13_1P_512x16_c2_bm_bist"} continue
    set name [$inst getName]
    if {![string match *imem $name]} continue
    set pos [lindex [$inst getLocation] 0]
    foreach t [$inst getITerms] {
        set pin [[$t getMTerm] getName]
        lassign [$t getAvgXY] legal dx dy
        if {$pos < 400000 || $pos > 1300000} {set y 325} else {set y 378}
        set loads {}
        if {[string match A_DIN* $pin]} {
            set loads [list "$name/$pin"]
        } elseif {[string match A_DOUT* $pin] && $pos>400000 && $pos<800000} {
            foreach sink [[$t getNet] getITerms] {
                if {[[$sink getMTerm] getIoType] eq "INPUT"} {
                    lappend loads "[[$sink getInst] getName]/[[$sink getMTerm] getName]"
                }
            }
        }
        if {![llength $loads]} continue
        incr count
        puts "ISOLATE $dx $dy $y $name/$pin $loads"
        insert_buffer -buffer_cell sg13cmos5l_buf_4 -load_pins $loads -location [list [expr {$dx/1000.0}] $y] -buffer_name DataIso_$count -net_name DataIsoNet_$count
    }
}
if {$count != 80} {error "Unexpected pin count $count"}
set src [[[$block findInst _36871_] findITerm Q] getNet]
set pin [[$block findInst _19979_] findITerm A]
if {[[$pin getNet] getName] ne "net2518"} {error "wrong data tap"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _19979_/A] -location [list 446 525] -buffer_name Direct_0 -net_name DirectNet_0
set src [[[$block findInst _36897_] findITerm Q] getNet]
set pin [[$block findInst _22416_] findITerm B]
if {[[$pin getNet] getName] ne "net2515"} {error "wrong data tap"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list _22416_/B] -location [list 755 378] -buffer_name Direct_1 -net_name DirectNet_1
set src [[[$block findInst _36214_] findITerm Q] getNet]
set pin [[$block findInst wire10945] findITerm A]
if {[[$pin getNet] getName] ne "net2614"} {error "wrong data tap"}
$pin disconnect
$pin connect $src
insert_buffer -buffer_cell sg13cmos5l_buf_2 -load_pins [list wire10945/A] -location [list 473 420] -buffer_name Direct_2 -net_name DirectNet_2
global_connect
detailed_placement
global_route -end_incremental -allow_congestion
estimate_parasitics -global_routing
global_route -start_incremental
repair_timing -hold -hold_margin 0.125 -max_buffer_percent 8 -verbose
global_connect
detailed_placement
check_placement -verbose
global_route -end_incremental -allow_congestion
estimate_parasitics -global_routing
report_checks -path_delay max -format summary -digits 6
report_checks -path_delay min -format summary -group_path_count 10 -digits 6
report_check_types -max_slew -max_capacitance -max_fanout -violators
write_db /work/improved.odb
write_verilog /work/improved.v
write_def /work/improved.def
