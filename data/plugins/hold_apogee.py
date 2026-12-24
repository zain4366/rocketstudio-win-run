"""Air brakes that stop the climb at a chosen height.

At every step it asks for the predicted apogee with the brakes shut and fully open, and halves the range between them until the predicted
apogee is the target. This is the same method as the built-in "target apogee" law, so both give the same flight.
"""

PARAMS = {"target_m": 1000.0, "halvings": 30}


def air_brakes(state, api):
    target = api.params["target_m"]
    if state.apogee(0.0) <= target:
        return 0.0
    if state.apogee(1.0) >= target:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(int(api.params["halvings"])):
        middle = 0.5 * (low + high)
        if state.apogee(middle) > target:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)
