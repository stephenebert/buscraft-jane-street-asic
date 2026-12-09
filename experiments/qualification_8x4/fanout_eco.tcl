# The first baseline's detailed route attached two antenna diodes to net2765.
# Split four nearby mux loads before final legalization and global routing.
set block [ord::get_db_block]
set driver [$block findITerm fanout2765/X]
if {$driver eq "NULL"} {error "Missing the expected baseline fanout driver"}
set original [$driver getNet]
if {[$original getName] ne "net2765" || [llength [$original getITerms]] != 9} {
    error "Unexpected pre-route connectivity on net2765"
}
set mux_loads {_30846_/A0 _30872_/A0 _30897_/A0 _30948_/A0}
foreach name $mux_loads {
    set pin [$block findITerm $name]
    if {$pin eq "NULL" || [$pin getNet] ne $original} {error "Unexpected sink: $name"}
}
insert_buffer -buffer_cell sg13cmos5l_buf_1 -net net2765 -load_pins $mux_loads \
    -location {617.28 389.34} -buffer_name buscraft_fanout_eco -net_name buscraft_fanout_eco_net
set repaired [[$block findITerm [lindex $mux_loads 0]] getNet]
if {$repaired eq $original || [llength [$repaired getITerms]] != 5 || [llength [$original getITerms]] != 6} {
    error "Wrong connectivity after baseline fanout ECO"
}
puts "Buscraft fanout repair split four mux loads from net2765 before detail routing"
