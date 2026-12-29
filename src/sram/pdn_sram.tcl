# PDN for the SRAM program-memory variant (docs/sram_pmem.md section 4).
# SPDX-License-Identifier: Apache-2.0
#
# Why a custom PDN: on sg13cmos5l a project may route on Metal1..Metal4 only (TopMetal1 belongs
# to the chip grid). The SRAM macro uses Metal4 inside and has its supply pins as Metal4 columns
# (VDD! from its bottom edge, VDDARRAY! from its top edge, VSS! full height). The stock TT PDN
# (Metal4 stripes, every stripe a pin) has no layer above Metal4 to reach those columns, so:
#   1. the stock grid is built (LibreLane's own pdn_cfg.tcl, unchanged), with PDN_VPITCH /
#      PDN_VOFFSET / PDN_VSPACING chosen in config.json so that some VPWR/VGND stripe pairs sit
#      exactly over pairs of macro supply columns (macro placed to match);
#   2. after pdngen, each stripe stub that ends just short of the macro edge over a supply column
#      of its own net gets a Metal4 bridge to that column (abutment on the same layer);
#   3. the precheck wants every VPWR/VGND pin to reach the top and bottom of the tile, so the pin
#      shapes are rebuilt from the full-height stripes only; the stubs stay as power wires
#      (connected to the standard-cell rails along their length), just not as pins.
# Power connection is checked afterwards by OpenROAD check_power_grid (run by LibreLane right
# after pdngen) and by scripts in docs/sram_pmem.md (power-connection check on the final ODB).

source $::env(SCRIPTS_DIR)/openroad/common/pdn_cfg.tcl

set ::zs_sram_master "RM_IHPSG13_1P_256x16_c2_bm_bist"
set ::zs_pin_net [dict create "VDD!" VPWR "VDDARRAY!" VPWR "VSS!" VGND]

proc zs_bridge_macro_columns {} {
    set block [ord::get_db_block]
    set tech  [[ord::get_db] getTech]
    set m4    [$tech findLayer Metal4]
    set reach [expr {int(([expr {max($::env(PDN_VERTICAL_HALO), $::env(PDN_HORIZONTAL_HALO))}] + 3.0) * 1000)}]
    set n_bridges 0
    foreach inst [$block getInsts] {
        set master [$inst getMaster]
        if {[$master getName] ne $::zs_sram_master} { continue }
        set ibox [$inst getBBox]
        set iy0 [$ibox yMin]; set iy1 [$ibox yMax]
        if {[$inst getOrient] ne "R0"} {
            puts stderr "\[ERROR ZS-SRAM\] place the SRAM with orientation N (R0)"; exit 1
        }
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
                    # stripe stubs of the same net over this column, ending near the macro edge
                    foreach w [$net getSWires] {
                        foreach s [$w getWires] {
                            if {[$s getTechLayer] ne $m4 || [$s isVia]} { continue }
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
    puts "\[INFO ZS-SRAM\] Metal4 bridges from stripe stubs to macro supply columns: $n_bridges"
    return $n_bridges
}

proc zs_full_height_pins {} {
    set block [ord::get_db_block]
    set core  [$block getCoreArea]
    set need  [expr {[$core dy] - 2000}]
    foreach netname {VPWR VGND} {
        set net [$block findNet $netname]
        foreach bterm [$net getBTerms] {
            set keep {}
            set drop 0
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

# LibreLane's pdn.tcl calls `pdngen` right after sourcing this file: run the stock generator,
# then the two post-steps above.
rename pdngen zs_stock_pdngen
proc pdngen {args} {
    zs_stock_pdngen {*}$args
    zs_bridge_macro_columns
    zs_full_height_pins
}
