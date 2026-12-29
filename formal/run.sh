#!/bin/sh
# Run scheduler proofs and print one result line per task: task, status, wall seconds.
# Usage: ./run.sh [task ...]     (default: the `all` set of the Makefile; `./run.sh chip_equiv chip_rtl` for chip size)
SBY=${SBY:-$HOME/tools/oss-cad-suite/bin/sby}
cd "$(dirname "$0")" || exit 1
TASKS=${*:-"spec_prove rtl_prove equiv_prove free_prove frac_spec frac_rtl slow_spec slow_prove rule3 top_prove top_256 top_sram branch_128 branch_256 branch_sram spec_cover rtl_cover top_cover branch_cover"}
rc=0
for t in $TASKS; do
    s=$(date +%s)
    "$SBY" -f sched.sby "$t" > /dev/null 2>&1
    e=$(date +%s)
    st=$(sed -n 's/.*DONE (\([A-Z]*\).*/\1/p' "sched_$t/logfile.txt" | tail -1)
    printf '%-12s %-8s %5ss\n' "$t" "${st:-ERROR}" "$((e - s))"
    [ "$st" = PASS ] || rc=1
done
exit $rc
