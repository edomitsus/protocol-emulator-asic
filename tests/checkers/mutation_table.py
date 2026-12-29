"""Print the mutation table for verif/README.md from the same mutants the tests run.

Usage:  .venv/bin/python -m tests.checkers.mutation_table
"""
import importlib

MODULES = ["test_uart", "test_spi", "test_i2c", "test_can", "test_onewire", "test_usb_ls", "test_eth10"]


def main():
    print("| Protocol | Mutant | Defect injected | Expected check | Caught | All checks that fired |")
    print("|---|---|---|---|---|---|")
    total = caught = 0
    for name in MODULES:
        mod = importlib.import_module(f"tests.checkers.{name}")
        for m in mod.MUTANTS:
            fired = sorted(m.run().checks_failed())
            ok = m.expect in fired
            total += 1
            caught += ok
            print(f"| {m.protocol} | {m.name} | {m.description} | `{m.expect}` | "
                  f"{'yes' if ok else '**NO**'} | {', '.join(f'`{f}`' for f in fired)} |")
    print(f"\n{caught}/{total} mutants caught.")


if __name__ == "__main__":
    main()
