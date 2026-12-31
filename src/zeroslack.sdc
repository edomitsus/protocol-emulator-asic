# ZeroSlack I/O project SDC (decision D-HOLD, docs/platform.md "Result 7 addendum" and "Project SDC").
#
# Derived from LibreLane 3.1.0 scripts/base.sdc (the FALLBACK_SDC used by the Tiny Tapeout
# ttihp27a flow), Copyright Efabless Corporation and LibreLane contributors, Apache-2.0
# (https://www.apache.org/licenses/LICENSE-2.0). Credited in docs/provenance.md.
#
# This file matches base.sdc except for ONE change: base.sdc line 72 applies
# CLOCK_UNCERTAINTY_CONSTRAINT (0.25 ns, set by the IHP PDK in
# libs.tech/librelane/sg13cmos5l_stdcell/config.tcl:60) to setup AND hold. Here setup keeps
# that value and hold uses 0.10 ns. Reason (plain words): after CTS the clock is propagated,
# so the real clock skew between launch and capture flops is computed from the built clock
# tree, the 5 % early/late derate is applied, and CRPR removes only the shared part. A hold
# check compares the same clock edge at both flops, so cycle-to-cycle jitter (the main reason
# for setup uncertainty) does not apply. 0.10 ns stays as a guard for model/extraction error.
# The IO constraints, clock definition, derate, transition, loads and driving cells are
# unchanged from base.sdc.
#
# Used for PnR and signoff (PNR_SDC_FILE, SIGNOFF_SDC_FILE in src/config.json).

set zs_hold_uncertainty 0.10

# --- base.sdc lines 1-70, unchanged except that comment lines 23-26 and 56 are dropped ---
set clock_name __VIRTUAL_CLK__
set port_args ""
if { [info exists ::env(CLOCK_PORT)] && $::env(CLOCK_PORT) ne "" } {
    set port_count [llength $::env(CLOCK_PORT)]

    if { $port_count == "0" } {
        puts "\[WARNING] No CLOCK_PORT found. A dummy clock will be used."
    } elseif { $port_count != "1" } {
        puts "\[WARNING] Multi-clock files are not currently supported by the base SDC file. Only the first clock will be constrained."
    }

    if { $port_count > "0" } {
        set ::clock_name [lindex $::env(CLOCK_PORT) 0]
    }

    set port_args [get_ports $clock_name]
    puts "\[INFO] Using clock $clock_name"

    set clk_input [get_port $clock_name]
    set clk_indx [lsearch [all_inputs] $clk_input]
    set all_inputs_wo_clk [lreplace [all_inputs] $clk_indx $clk_indx ""]

    set all_inputs_wo_clk_rst $all_inputs_wo_clk

    if { ![info exists ::env(SYNTH_CLK_DRIVING_CELL)] } {
        set ::env(SYNTH_CLK_DRIVING_CELL) $::env(SYNTH_DRIVING_CELL)
    }

    set_driving_cell \
      -lib_cell [lindex [split $::env(SYNTH_CLK_DRIVING_CELL) "/"] 0] \
      -pin [lindex [split $::env(SYNTH_CLK_DRIVING_CELL) "/"] 1] \
      $clk_input
} else {
    set all_inputs_wo_clk [all_inputs]
    set all_inputs_wo_clk_rst $all_inputs_wo_clk
}
create_clock {*}$port_args -name $clock_name -period $::env(CLOCK_PERIOD)

set input_delay_value [expr $::env(CLOCK_PERIOD) * $::env(IO_DELAY_CONSTRAINT) / 100]
set output_delay_value [expr $::env(CLOCK_PERIOD) * $::env(IO_DELAY_CONSTRAINT) / 100]
puts "\[INFO] Setting output delay to: $output_delay_value"
puts "\[INFO] Setting input delay to: $input_delay_value"

set_max_fanout $::env(MAX_FANOUT_CONSTRAINT) [current_design]
if { [info exists ::env(MAX_TRANSITION_CONSTRAINT)] } {
    set_max_transition $::env(MAX_TRANSITION_CONSTRAINT) [current_design]
}
if { [info exists ::env(MAX_CAPACITANCE_CONSTRAINT)] } {
    set_max_capacitance $::env(MAX_CAPACITANCE_CONSTRAINT) [current_design]
}

set clocks [get_clocks $clock_name]

set_input_delay $input_delay_value -clock $clocks $all_inputs_wo_clk_rst
set_output_delay $output_delay_value -clock $clocks [all_outputs]

set_driving_cell \
    -lib_cell [lindex [split $::env(SYNTH_DRIVING_CELL) "/"] 0] \
    -pin [lindex [split $::env(SYNTH_DRIVING_CELL) "/"] 1] \
    $all_inputs_wo_clk_rst

set cap_load [expr $::env(OUTPUT_CAP_LOAD) / 1000.0]
puts "\[INFO] Setting load to: $cap_load"
set_load $cap_load [all_outputs]

# --- base.sdc line 72, the one change: separate setup and hold uncertainty ---
puts "\[INFO] Setting setup clock uncertainty to: $::env(CLOCK_UNCERTAINTY_CONSTRAINT), hold to: $zs_hold_uncertainty"
set_clock_uncertainty -setup $::env(CLOCK_UNCERTAINTY_CONSTRAINT) $clocks
set_clock_uncertainty -hold $zs_hold_uncertainty $clocks

# --- base.sdc lines 74-85, unchanged ---
puts "\[INFO] Setting clock transition to: $::env(CLOCK_TRANSITION_CONSTRAINT)"
set_clock_transition $::env(CLOCK_TRANSITION_CONSTRAINT) $clocks

puts "\[INFO] Setting timing derate to: $::env(TIME_DERATING_CONSTRAINT)%"
set_timing_derate -early [expr 1-[expr $::env(TIME_DERATING_CONSTRAINT) / 100.0]]
set_timing_derate -late [expr 1+[expr $::env(TIME_DERATING_CONSTRAINT) / 100.0]]

if { [info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] && $::env(OPENLANE_SDC_IDEAL_CLOCKS) } {
    unset_propagated_clock [all_clocks]
} else {
    set_propagated_clock [all_clocks]
}
