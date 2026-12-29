"""When the system's disk is too full."""

# A root file system with less than this free fails package updates and
# leaves the desktop unable to save its state.
LEAST_BYTES = 3 * 1024**3
LEAST_FRACTION = 0.05


def low_space(total: int, free: int) -> bool:
    return free < LEAST_BYTES or free < total * LEAST_FRACTION
