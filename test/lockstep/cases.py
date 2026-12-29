"""Lockstep cases: model tests (tests/model) replayed against the RTL, grouped by rtl-plan.md gate.

Each case is (name, module, function, args). The model test function runs unchanged under the
recorder (recorder.py): its devices, pulls and checks are reused as-is.
"""
GATES = {
    3: [
        ('i2c_ctrl_FM', 'test_i2c_ctrl', 'test_i2c_controller_write_then_read', ('FM', 0)),
        ('i2c_ctrl_SM_stretch', 'test_i2c_ctrl', 'test_i2c_controller_write_then_read', ('FM', 300)),
        ('i2c_target_FM', 'test_i2c_target', 'test_i2c_target_registers_restart_nack', (60, 40, 'FM')),
        ('i2c_target_stretch', 'test_i2c_target', 'test_i2c_target_stretches_by_table_value', ()),
        ('spi_ctrl_cpha0_FAST', 'test_spi', 'test_spi_controller', (0, 'FAST')),
        ('spi_ctrl_cpha1_MID', 'test_spi', 'test_spi_controller', (3, 'MID')),
        ('i2c_clocksync', 'test_i2c_clocksync', 'test_two_controllers_synchronise_without_code', ()),
        ('guard_demo', 'test_sonar', 'test_contention_guard_releases_the_pin', ()),
    ],
    4: [
        ('uart_tx_921600', 'test_uart', 'test_uart_tx', (921600,)),
        ('uart_rx_115200', 'test_uart', 'test_uart_rx', (115200, 0.03)),
        ('can_b_wins', 'test_can', 'test_can_arbitration_b_wins', (6,)),
        ('can_a_wins_late', 'test_can', 'test_can_arbitration_a_wins_late_bit', ()),
        ('usb_ls_tx', 'test_usb', 'test_usb_ls_tx_data0', (b'\x01\x02\x03',)),
        ('usb_ls_rx_bad_crc', 'test_usb', 'test_usb_ls_rx_bad_crc', ()),
        ('usb_ls_rx_stuff', 'test_usb', 'test_usb_ls_rx_missing_stuff_bit', ()),
        ('eth10_tx', 'test_eth10', 'test_eth10_frame', (bytes(range(46)),)),
        ('onewire_readrom', 'test_onewire', 'test_onewire_read_rom', (15, 60, 16)),
        ('onewire_none', 'test_onewire', 'test_onewire_no_device', ()),
        ('sonar_rise', 'test_sonar', 'test_rise_time_probe_matches_rc', (4.7e3, 100e-12)),
        ('sonar_slow_bus', 'test_sonar', 'test_slow_bus_chip_switches_itself_to_standard_mode', ()),
    ],
    5: [
        ('why_overflow', 'test_spec_v11', 'test_why_fifo_overflow_is_never_silent', ()),
        ('owner_lane_park', 'test_spec_v11', 'test_owner_lane_model_parks_with_cause_not_owner', ()),
        ('why_pops_while_running', 'extra_cases', 'why_pops_while_running', ()),
        ('mailbox_stop_run', 'extra_cases', 'mailbox_stop_run', ()),
        ('uart_rx_read_dmem', 'extra_cases', 'uart_rx_then_read_dmem', ()),
    ],
    6: [(f'random_{s}', 'extra_cases', 'random_image_run', (s,)) for s in range(1, 41)],
    # 6r: gate 6 plus row byte 0 / byte 1 / CLASSLANE rewrites in ~4% of cycles (row-local reload path)
    '6r': [(f'reload_{s}', 'extra_cases', 'random_image_reload', (s,)) for s in range(1, 21)],
}
