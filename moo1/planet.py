"""
Single-planet turn-by-turn economic engine.

Models production, population growth, factory building, and waste cleanup
following RotP's exact formulas.
"""

from dataclasses import dataclass, field
from copy import deepcopy

from .constants import (
    Mineral, Environment, PlanetType, RaceData,
    MINERAL_PRODUCTION_MOD, ENVIRONMENT_GROWTH_MOD,
    WORKER_PROD_BASE_NUMERATOR_ADD, WORKER_PROD_LEVEL_MULTIPLIER, WORKER_PROD_DENOMINATOR,
    FACTORY_OUTPUT, POP_GROWTH_DIVISOR, POP_GROWTH_MIN, COLONIST_COST,
    FLEET_MAINTENANCE_PCT,
    STARTING_WARP, STARTING_FUEL_RANGE, STARTING_ROBOT_CONTROLS,
    STARTING_FACTORY_COST, STARTING_WASTE_MOD, STARTING_WASTE_ELIM,
    STARTING_COLONIZE_HOSTILITY, STARTING_PLANETOLOGY_LEVEL,
    RACES,
)


@dataclass
class TechState:
    """Empire-wide technology state relevant to economics."""
    planetology_level: float = STARTING_PLANETOLOGY_LEVEL
    robot_controls: int = STARTING_ROBOT_CONTROLS  # base RC (before race adj)
    factory_cost: int = STARTING_FACTORY_COST  # base factory cost
    waste_mod: float = STARTING_WASTE_MOD  # waste generation multiplier
    waste_elim: int = STARTING_WASTE_ELIM  # waste cleaned per BC
    fuel_range: int = STARTING_FUEL_RANGE
    warp_speed: int = STARTING_WARP
    colonize_hostility: int = STARTING_COLONIZE_HOSTILITY
    terraform_bonus: int = 0  # bonus to max pop from terraforming tech


@dataclass
class SpendingAlloc:
    """Fractional spending allocation for a planet (must sum to 1.0)."""
    ship: float = 0.0      # shipyard (colony ships, etc.)
    defense: float = 0.0   # missile bases
    industry: float = 0.0  # factory building
    ecology: float = 0.0   # waste cleanup + pop growth + terraforming
    research: float = 0.0  # tech research

    def __post_init__(self):
        total = self.ship + self.defense + self.industry + self.ecology + self.research
        if total > 0 and abs(total - 1.0) > 0.01:
            # Normalize
            self.ship /= total
            self.defense /= total
            self.industry /= total
            self.ecology /= total
            self.research /= total


@dataclass
class PlanetState:
    """Mutable state of a single planet."""
    pop: float = 0.0
    max_pop: int = 0       # base planet size
    factories: int = 0
    waste: float = 0.0

    # Planet properties (immutable after creation)
    planet_type: PlanetType = PlanetType.TERRAN
    mineral: Mineral = Mineral.NORMAL
    environment: Environment = Environment.NORMAL

    # Shipyard accumulator (partial build)
    ship_build_bc: float = 0.0
    ship_building_cost: float = 0.0  # cost of current ship being built

    @property
    def effective_max_pop(self) -> int:
        """Max pop including terraforming (set externally)."""
        return self._effective_max_pop if hasattr(self, '_effective_max_pop') else self.max_pop

    @effective_max_pop.setter
    def effective_max_pop(self, value: int):
        self._effective_max_pop = value


@dataclass
class TurnResult:
    """Results of simulating one turn on a planet."""
    turn: int
    pop: float
    factories: int
    production: float          # gross production (before deductions)
    net_production: float      # after waste cleanup and maintenance
    waste_cleanup_cost: float
    maintenance_cost: float
    industry_spent: float
    ecology_spent: float
    research_spent: float
    ship_spent: float
    factories_built: float     # fractional factories built this turn
    pop_growth: float          # population added this turn
    ship_completed: bool       # did a ship finish this turn?


# ---------------------------------------------------------------------------
# Core formulas
# ---------------------------------------------------------------------------

def worker_productivity(tech: TechState, race: RaceData) -> float:
    """BC per colonist from working population."""
    base = (tech.planetology_level * WORKER_PROD_LEVEL_MULTIPLIER
            + WORKER_PROD_BASE_NUMERATOR_ADD) / WORKER_PROD_DENOMINATOR
    return base * race.worker_prod_mod


def effective_robot_controls(tech: TechState, race: RaceData) -> int:
    """Factories per colonist."""
    return tech.robot_controls + race.robot_controls_adj


def manned_factories(planet: PlanetState, tech: TechState, race: RaceData) -> int:
    """Number of factories that are manned (producing output)."""
    rc = effective_robot_controls(tech, race)
    return int(min(planet.factories, planet.pop * rc))


def gross_production(planet: PlanetState, tech: TechState, race: RaceData) -> float:
    """Total production before any deductions."""
    worker_out = planet.pop * worker_productivity(tech, race)
    factory_out = manned_factories(planet, tech, race) * FACTORY_OUTPUT
    mineral_mod = MINERAL_PRODUCTION_MOD[planet.mineral]
    # Mineral modifier applies to the sum of worker + factory output
    return (worker_out + factory_out) * mineral_mod


def waste_generated(planet: PlanetState, tech: TechState, race: RaceData) -> float:
    """New waste generated this turn."""
    if race.ignores_environment:
        return 0.0
    return manned_factories(planet, tech, race) * tech.waste_mod


def waste_cleanup_cost(planet: PlanetState, tech: TechState, race: RaceData) -> float:
    """BC required to clean up waste this turn."""
    if race.ignores_environment:
        return 0.0
    new_waste = waste_generated(planet, tech, race)
    total_waste = planet.waste + new_waste
    return total_waste / tech.waste_elim


def factory_build_cost(tech: TechState, race: RaceData) -> float:
    """BC to build one factory at current tech level.

    Cost is based on BASE robot controls (from tech), NOT effective RC
    (which includes racial bonuses like Meklar +2). This means Meklar
    pays the same per factory as everyone else — they just get to use
    more factories per colonist.
    """
    base_rc = tech.robot_controls  # tech-only RC, no racial adjustment
    return tech.factory_cost * base_rc / 2


def max_factories_for_planet(planet: PlanetState, tech: TechState,
                              race: RaceData) -> int:
    """Maximum factories this planet can hold."""
    rc = effective_robot_controls(tech, race)
    return planet.effective_max_pop * rc


def pop_growth(planet: PlanetState, tech: TechState, race: RaceData,
               eco_excess: float = 0.0) -> float:
    """Population growth this turn.

    Args:
        eco_excess: BC of ecology spending beyond waste cleanup, used to grow pop
    """
    max_p = planet.effective_max_pop
    if max_p <= 0 or planet.pop >= max_p:
        return 0.0

    # Logistic growth: rate = (1 - pop/max_pop) / 10
    base_rate = max(0.0, (1 - planet.pop / max_p) / POP_GROWTH_DIVISOR)
    base_rate *= race.growth_rate_mod

    if not race.ignores_environment:
        base_rate *= ENVIRONMENT_GROWTH_MOD.get(planet.environment, 1.0)

    # Natural growth (minimum 0.1 per turn)
    natural = max(POP_GROWTH_MIN, planet.pop * base_rate)

    # Excess eco spending grows colonists at 20 BC each
    purchased = eco_excess / COLONIST_COST if eco_excess > 0 else 0.0

    total = natural + purchased
    # Cap at remaining capacity
    return min(total, max_p - planet.pop)


# ---------------------------------------------------------------------------
# Turn simulation
# ---------------------------------------------------------------------------

def simulate_turn(
    planet: PlanetState,
    tech: TechState,
    race: RaceData,
    spending: SpendingAlloc,
    fleet_value: float = 0.0,
    empire_production: float = 0.0,
    turn: int = 0,
) -> TurnResult:
    """Simulate one turn of planet economics.

    Args:
        planet: Planet state (modified in place)
        tech: Current tech state
        race: Race modifiers
        spending: How to allocate production
        fleet_value: Total empire fleet value (for maintenance calc)
        empire_production: Total empire production (for maintenance proportion)
        turn: Turn number (for reporting)

    Returns:
        TurnResult with all details of what happened
    """
    # Update effective max pop with terraforming
    planet.effective_max_pop = planet.max_pop + tech.terraform_bonus

    # 1. Calculate production
    prod = gross_production(planet, tech, race)

    # 2. Waste cleanup (mandatory, comes off the top)
    cleanup = waste_cleanup_cost(planet, tech, race)

    # 3. Fleet maintenance (proportional to this planet's share of empire production)
    if empire_production > 0 and fleet_value > 0:
        total_maintenance = fleet_value * FLEET_MAINTENANCE_PCT
        planet_share = prod / empire_production
        maintenance = total_maintenance * planet_share
    else:
        maintenance = fleet_value * FLEET_MAINTENANCE_PCT  # single planet = all maintenance

    # 4. Net production available for allocation
    net_prod = max(0.0, prod - cleanup - maintenance)

    # 5. Allocate spending
    ship_bc = net_prod * spending.ship
    defense_bc = net_prod * spending.defense
    industry_bc = net_prod * spending.industry
    ecology_bc = net_prod * spending.ecology
    research_bc = net_prod * spending.research

    # 6. Build factories
    factories_built = 0.0
    if industry_bc > 0:
        cost_per = factory_build_cost(tech, race)
        max_fac = max_factories_for_planet(planet, tech, race)
        if planet.factories < max_fac:
            can_build = industry_bc / cost_per
            room = max_fac - planet.factories
            factories_built = min(can_build, room)
            planet.factories += int(factories_built)
            # TODO: track fractional factory accumulation

    # 7. Ecology: pay waste cleanup, remainder grows pop
    # (Cleanup was already deducted from gross; ecology spending is extra growth)
    eco_excess = ecology_bc  # all eco spending beyond minimum goes to growth
    growth = pop_growth(planet, tech, race, eco_excess)
    planet.pop = min(planet.effective_max_pop, planet.pop + growth)

    # 8. Update waste
    if not race.ignores_environment:
        new_waste = waste_generated(planet, tech, race)
        cleaned = cleanup * tech.waste_elim
        planet.waste = max(0.0, planet.waste + new_waste - cleaned)

    # 9. Ship building
    ship_completed = False
    if ship_bc > 0 and planet.ship_building_cost > 0:
        planet.ship_build_bc += ship_bc
        if planet.ship_build_bc >= planet.ship_building_cost:
            ship_completed = True
            planet.ship_build_bc -= planet.ship_building_cost

    return TurnResult(
        turn=turn,
        pop=planet.pop,
        factories=planet.factories,
        production=prod,
        net_production=net_prod,
        waste_cleanup_cost=cleanup,
        maintenance_cost=maintenance,
        industry_spent=industry_bc,
        ecology_spent=ecology_bc,
        research_spent=research_bc,
        ship_spent=ship_bc,
        factories_built=factories_built,
        pop_growth=growth,
        ship_completed=ship_completed,
    )


def simulate_planet(
    planet: PlanetState,
    tech: TechState,
    race: RaceData,
    spending: SpendingAlloc,
    turns: int = 50,
    fleet_value: float = 0.0,
) -> list[TurnResult]:
    """Run a multi-turn simulation on a single planet.

    Args:
        planet: Initial planet state (will be modified)
        tech: Tech state (assumed constant for this simulation)
        race: Race modifiers
        spending: Fixed spending allocation
        turns: Number of turns to simulate
        fleet_value: Total fleet value for maintenance

    Returns:
        List of TurnResult for each turn
    """
    results = []
    for t in range(1, turns + 1):
        result = simulate_turn(
            planet=planet,
            tech=tech,
            race=race,
            spending=spending,
            fleet_value=fleet_value,
            empire_production=0.0,  # single planet sim
            turn=t,
        )
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# Factory helpers
# ---------------------------------------------------------------------------

def make_homeworld(race_name: str = "Human") -> PlanetState:
    """Create a standard homeworld."""
    from .constants import (
        STARTING_POP, STARTING_FACTORIES,
        STARTING_HOMEWORLD_TYPE, STARTING_HOMEWORLD_SIZE,
        STARTING_HOMEWORLD_MINERAL, STARTING_HOMEWORLD_ENVIRONMENT,
    )
    return PlanetState(
        pop=STARTING_POP,
        max_pop=STARTING_HOMEWORLD_SIZE,
        factories=STARTING_FACTORIES,
        waste=0.0,
        planet_type=STARTING_HOMEWORLD_TYPE,
        mineral=STARTING_HOMEWORLD_MINERAL,
        environment=STARTING_HOMEWORLD_ENVIRONMENT,
    )


def make_colony(planet_size: int, planet_type: PlanetType = PlanetType.TERRAN,
                mineral: Mineral = Mineral.NORMAL,
                environment: Environment = Environment.NORMAL,
                seed_pop: int = 2) -> PlanetState:
    """Create a new colony."""
    return PlanetState(
        pop=seed_pop,
        max_pop=planet_size,
        factories=0,
        waste=0.0,
        planet_type=planet_type,
        mineral=mineral,
        environment=environment,
    )


def starting_fleet_value() -> float:
    """Total fleet value at game start (2 scouts + 1 colony ship)."""
    from .constants import SCOUT_COST, COLONY_SHIP_BASE_COST, STARTING_SCOUTS
    return STARTING_SCOUTS * SCOUT_COST + COLONY_SHIP_BASE_COST
