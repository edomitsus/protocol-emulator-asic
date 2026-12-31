# PDN for the SRAM program-memory variant (docs/sram_pmem.md section 4).
# SPDX-License-Identifier: Apache-2.0
#
# Why a custom PDN: on sg13cmos5l a project may route on Metal1..Metal4 only (TopMetal1 belongs
# to the chip grid). The SRAM macro uses Metal4 inside and has its supply pins as Metal4 columns
# (VDD! from its bottom edge, VDDARRAY! from its top edge, VSS! full height).
#
# LibreLane's stock pdn_cfg.tcl always adds a default macro grid that connects
# PDN_VERTICAL_LAYER to PDN_HORIZONTAL_LAYER (Metal4 - TopMetal1). With no TopMetal1 that grid is
# empty, and pdngen stops on an empty grid (PDN-0232 / PDN-0233). So this file defines the whole
# grid itself, with documented pdngen commands only, and deliberately defines NO macro grid: an
# instance that no grid covers is treated by pdngen as an obstruction (its OBS and pins, bloated
# by the layer spacing), so the Metal4 stripes are simply cut just short of the macro.
#
#   1. Standard-cell grid, same as the stock single-layer TT grid (PDN_MULTILAYER = 0): Metal4
#      stripes (pins), Metal1 follow-pin rails, Metal1-Metal4 connects. PDN_VPITCH / PDN_VOFFSET /
#      PDN_VSPACING (config.json) put some VPWR/VGND stripe pairs exactly over pairs of macro
#      supply columns (the macro is placed to match).
#   2. After pdngen: each stripe stub that ends just short of the macro edge over a supply column
#      of its own net gets a Metal4 bridge to that column (same-layer abutment).
#   3. The precheck wants every VPWR/VGND pin shape to reach the top and bottom of the tile, so
#      the pin is rebuilt from the full-height stripes only; the stubs stay as power wires
#      (connected to the standard-cell rails along their length), just not as pins.
# Checked afterwards by OpenROAD check_power_grid (LibreLane runs it right after pdngen) and by
# src/sram/check_macro_power.py on the DEF.

source $::env(SCRIPTS_DIR)/openroad/common/set_global_connections.tcl
set_global_connections

set_voltage_domain -name CORE -power $::env(VDD_NET) -ground $::env(GND_NET)

set zs_pins_arg [list]
if { $::env(PDN_ENABLE_PINS) } {
    set zs_pins_arg [list -pins $::env(PDN_VERTICAL_LAYER)]
}
define_pdn_grid -name stdcell_grid -starts_with POWER -voltage_domain CORE {*}$zs_pins_arg

add_pdn_stripe -grid stdcell_grid -layer $::env(PDN_VERTICAL_LAYER) \
    -width $::env(PDN_VWIDTH) -pitch $::env(PDN_VPITCH) -offset $::env(PDN_VOFFSET) \
    -spacing $::env(PDN_VSPACING) -starts_with POWER -extend_to_core_ring

add_pdn_stripe -grid stdcell_grid -layer $::env(PDN_RAIL_LAYER) \
    -width $::env(PDN_RAIL_WIDTH) -followpins

add_pdn_connect -grid stdcell_grid -layers "$::env(PDN_RAIL_LAYER) $::env(PDN_VERTICAL_LAYER)"

# ---------------------------------------------------------------- post-steps

set ::zs_sram_master "RM_IHPSG13_1P_256x16_c2_bm_bist"
set ::zs_pin_net [dict create "VDD!" VPWR "VDDARRAY!" VPWR "VSS!" VGND]
# how far short of the macro edge a stub may end and still be bridged (µm); pdngen keeps the
# Metal4 min spacing (0.21 µm) from the macro's pins and obstructions
set ::zs_reach_um 3.0

proc zs_bridge_macro_columns {} {
    set block [ord::get_db_block]
    set tech  [[ord::get_db] getTech]
    set m4    [$tech findLayer $::env(PDN_VERTICAL_LAYER)]
    set reach [expr {int($::zs_reach_um * [$block getDbUnitsPerMicron])}]
    set n_bridges 0
    set n_macros 0
    foreach inst [$block getInsts] {
        set master [$inst getMaster]
        if {[$master getName] ne $::zs_sram_master} { continue }
        incr n_macros
        if {[$inst getOrient] ne "R0"} {
            utl::error PDN 9001 "ZS-SRAM: place $::zs_sram_master with orientation N (R0)"
        }
        set ibox [$inst getBBox]
        set iy0 [$ibox yMin]; set iy1 [$ibox yMax]
        lassign [$inst getLocation] ox oy
        foreach mterm [$master getMTerms] {
            set pname [$mterm getName]
            if {![dict exists $::zs_pin_net $pname]} { continue }
            set net [$block findNet [dict get $::zs_pin_net $pname]]
            set swires [$net getSWires]
            if {[llength $swires] == 0} { continue }
            set sw [lindex $swires 0]
            foreach mpin [$mterm getMPins] {
                foreach g [$mpin getGeometry] {
                    if {[$g getTechLayer] ne $m4} { continue }
                    set cx0 [expr {$ox + [$g xMin]}]; set cx1 [expr {$ox + [$g xMax]}]
                    set cy0 [expr {$oy + [$g yMin]}]; set cy1 [expr {$oy + [$g yMax]}]
                    foreach w $swires {
                        foreach s [$w getWires] {
                            if {[$s isVia] || [$s getTechLayer] ne $m4} { continue }
                            set sx0 [$s xMin]; set sx1 [$s xMax]
                            if {$sx0 < $cx0 || $sx1 > $cx1} { continue }
                            if {$cy0 == $iy0 && [$s yMax] <= $iy0 && [$s yMax] >= $iy0 - $reach} {
                                odb::dbSBox_create $sw $m4 $sx0 [$s yMax] $sx1 $iy0 "STRIPE"
                                incr n_bridges
                            } elseif {$cy1 == $iy1 && [$s yMin] >= $iy1 && [$s yMin] <= $iy1 + $reach} {
                                odb::dbSBox_create $sw $m4 $sx0 $iy1 $sx1 [$s yMin] "STRIPE"
                                incr n_bridges
                            }
                        }
                    }
                }
            }
        }
    }
    puts "\[INFO ZS-SRAM\] macros: $n_macros, Metal4 bridges from stripe stubs to supply columns: $n_bridges"
    if {$n_macros > 0 && $n_bridges == 0} {
        utl::error PDN 9002 "ZS-SRAM: no stripe reaches a macro supply column (check PDN_VOFFSET / macro x)"
    }
}

# Top feed for VDDARRAY! when there is no standard-cell row above the macro (docs/platform.md, Results 13 and 14).
# LEF facts: VDDARRAY! has 16 Metal4 columns at y 45.465-118.78 only, i.e. they reach the macro's TOP edge
# and nothing else (Metal3 is fully obstructed over the macro, so no via from below or from the side is
# possible). VDD! (16 short columns from the bottom edge, 4 full height) and VSS! (20 full height) are fed
# from the stubs below, as before. zs_bridge_macro_columns can only feed VDDARRAY! from a stripe stub above
# the macro, and pdngen makes stubs only where rows exist. With the macro flush to the top of the core, or with
# a hard placement blockage above it, there are no stubs, and PSM reports VDDARRAY! unconnected (Result 13).
# Fix: if no VPWR shape touches the top of any VDDARRAY! column, add, all on Metal4:
#   - a stub from the macro top edge up to a jumper, over every VDDARRAY! column that has a bridged VPWR stub
#     below it (same x as the stripe, so the stripe pitch alignment that the bridges need is reused);
#   - a horizontal jumper in the strip between the end of the core stripes and the die edge (no other metal
#     there; the core stripes end at the core boundary, and every VGND stripe end stays at least 0.5 um away);
#   - a link from the nearest full-height VPWR stripe left of the macro up to the jumper.
# When rows exist above the macro (all earlier placements), the normal top bridges exist and this does nothing.
set ::zs_jumper_gap_um 0.5
set ::zs_jumper_w_um 1.6

proc zs_feed_vddarray_from_jumper {} {
    set block [ord::get_db_block]
    set tech  [[ord::get_db] getTech]
    set m4    [$tech findLayer $::env(PDN_VERTICAL_LAYER)]
    set dbu   [$block getDbUnitsPerMicron]
    set die   [$block getDieArea]
    set core  [$block getCoreArea]
    set vpwr  [$block findNet $::env(VDD_NET)]
    set sw    [lindex [$vpwr getSWires] 0]
    foreach inst [$block getInsts] {
        set master [$inst getMaster]
        if {[$master getName] ne $::zs_sram_master} { continue }
        set ibox [$inst getBBox]
        set ix0 [$ibox xMin]; set iy0 [$ibox yMin]; set iy1 [$ibox yMax]
        lassign [$inst getLocation] ox oy
        # VDDARRAY! column x ranges (absolute)
        set cols {}
        foreach mterm [$master getMTerms] {
            if {[$mterm getName] ne "VDDARRAY!"} { continue }
            foreach mpin [$mterm getMPins] {
                foreach g [$mpin getGeometry] {
                    if {[$g getTechLayer] ne $m4} { continue }
                    lappend cols [list [expr {$ox + [$g xMin]}] [expr {$ox + [$g xMax]}]]
                }
            }
        }
        # VPWR Metal4 boxes: is any column already fed at the top? which stubs end at the macro bottom?
        set fed 0; set below {}; set full {}
        set need [expr {[$core dy] - 2 * $dbu}]
        foreach w [$vpwr getSWires] {
            foreach s [$w getWires] {
                if {[$s isVia] || [$s getTechLayer] ne $m4} { continue }
                foreach c $cols {
                    lassign $c cx0 cx1
                    if {[$s xMin] >= $cx0 && [$s xMax] <= $cx1} {
                        if {[$s yMin] <= $iy1 && [$s yMax] >= $iy1} { set fed 1 }
                        if {[$s yMax] == $iy0} { lappend below [list [$s xMin] [$s xMax]] }
                    }
                }
                if {[$s getDY] >= $need && [$s xMax] < $ix0} { lappend full $s }
            }
        }
        if {$fed} {
            puts "\[INFO ZS-SRAM\] VDDARRAY! already fed from a stub above the macro; no jumper needed"
            continue
        }
        if {[llength $below] == 0 || [llength $full] == 0} {
            utl::error PDN 9004 "ZS-SRAM: cannot feed VDDARRAY! (no bridged stub below a VDDARRAY! column, or no full-height VPWR stripe left of the macro)"
        }
        # jumper above the highest stripe end, inside the die
        set top 0
        foreach w [concat [$vpwr getSWires] [[$block findNet $::env(GND_NET)] getSWires]] {
            foreach s [$w getWires] {
                if {![$s isVia] && [$s getTechLayer] eq $m4 && [$s yMax] > $top} { set top [$s yMax] }
            }
        }
        set yj0 [expr {$top + int($::zs_jumper_gap_um * $dbu)}]
        set yj1 [expr {$yj0 + int($::zs_jumper_w_um * $dbu)}]
        if {$yj1 > [$die yMax] - $dbu} {
            utl::error PDN 9005 "ZS-SRAM: no room for the VDDARRAY! jumper between the stripe ends and the die edge"
        }
        # nearest full-height VPWR stripe left of the macro
        set link [lindex [lsort -command {apply {{a b} {expr {[$b xMax] - [$a xMax]}}}} $full] 0]
        set xr 0
        foreach b $below {
            lassign $b sx0 sx1
            odb::dbSBox_create $sw $m4 $sx0 $iy1 $sx1 $yj1 "STRIPE"
            if {$sx1 > $xr} { set xr $sx1 }
        }
        odb::dbSBox_create $sw $m4 [$link xMin] [$link yMax] [$link xMax] $yj1 "STRIPE"
        odb::dbSBox_create $sw $m4 [$link xMin] $yj0 $xr $yj1 "STRIPE"
        puts "\[INFO ZS-SRAM\] VDDARRAY! fed by [llength $below] top stub(s) and a Metal4 jumper at y [expr {$yj0/double($dbu)}]-[expr {$yj1/double($dbu)}] um from the VPWR stripe at x [expr {[$link xMin]/double($dbu)}] um"
    }
}

proc zs_full_height_pins {} {
    set block [ord::get_db_block]
    set core  [$block getCoreArea]
    set need  [expr {[$core dy] - 2 * [$block getDbUnitsPerMicron]}]
    foreach netname [list $::env(VDD_NET) $::env(GND_NET)] {
        set net [$block findNet $netname]
        foreach bterm [$net getBTerms] {
            set keep {}
            set drop 0
            set status "FIRM"
            foreach bpin [$bterm getBPins] {
                foreach b [$bpin getBoxes] {
                    if {[$b getDY] >= $need} {
                        lappend keep [list [$b getTechLayer] [$b xMin] [$b yMin] [$b xMax] [$b yMax]]
                    } else {
                        incr drop
                    }
                }
                set status [$bpin getPlacementStatus]
                odb::dbBPin_destroy $bpin
            }
            if {[llength $keep] == 0} {
                utl::error PDN 9003 "ZS-SRAM: no full-height $netname stripe left for the pin"
            }
            set nb [odb::dbBPin_create $bterm]
            foreach k $keep {
                lassign $k layer x0 y0 x1 y1
                odb::dbBox_create $nb $layer $x0 $y0 $x1 $y1
            }
            $nb setPlacementStatus $status
            puts "\[INFO ZS-SRAM\] $netname pin: kept [llength $keep] full-height stripes, dropped $drop stubs"
        }
    }
}

# LibreLane's pdn.tcl calls `pdngen` right after sourcing this file: run the real generator,
# then the two post-steps above (before LibreLane's check_power_grid and write_views).
rename pdngen zs_stock_pdngen
proc pdngen {args} {
    zs_stock_pdngen {*}$args
    zs_bridge_macro_columns
    zs_feed_vddarray_from_jumper
    zs_full_height_pins
}
