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
    zs_full_height_pins
}
