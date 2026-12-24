"""rocketstudio.thermo: chemical equilibrium and rocket performance via NASA CEA (ADR-002).

Implements PRP-01 (equilibrium properties), PRP-02 (nozzle flow: shifting, frozen at
chamber, frozen at throat) and PRP-05 (custom ingredients from data/propellants).
"""

from .api import (  # noqa: F401
    MODELS,
    Component,
    EquilibriumResult,
    RocketResult,
    StationState,
    ThermoError,
    cea_data_dir,
    cea_version,
    clear_cache,
    equilibrium,
    rocket,
    source_tag,
)
from .ingredients import CustomReactant, IngredientError, library  # noqa: F401
from .units import G0  # noqa: F401
