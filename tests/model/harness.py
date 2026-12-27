"""Shared test helpers: assemble a program, load it, run it against devices."""
import os
from zsio.asm import assemble
from zsio.model import Chip
from zsio.sim import Sim, load_image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))


def prog(name):
    return os.path.join(ROOT, 'programs', name)


def run_program(name, params=None, devices=(), pull=None, lanes=1, max_cycles=400000, tail=60, setup=None):
    img = assemble(prog(name), params or {})
    chip = Chip()
    if setup:
        setup(chip, img, phase='preload')
    load_image(chip, img)
    sim = Sim(chip, devices, pull=pull)
    if setup:
        setup(chip, img, phase='loaded')
    done = sim.run(until=lambda s: s.lanes_idle(lanes), max_cycles=max_cycles)
    sim.run(tail)
    return sim, chip, img, done
