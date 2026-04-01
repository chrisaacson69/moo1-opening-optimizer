"""
Multi-planet empire simulator with colony ships, transports, and research.

Ties together the single-planet economic engine with fleet movement,
colonization decisions, and tech progression.
"""

import math
from dataclasses import dataclass, field
from copy import deepcopy
from enum import Enum, auto

from .constants import (
    RACES, RaceData, TechCategory, Mineral, Environment, PlanetType,
    COLONY_SHIP_BASE_COST, FLEET_MAINTENANCE_PCT,
    STARTING_WARP, STARTING_FUEL_RANGE, STARTING_SCOUT_RANGE,
    STARTING_POP, STARTING_FACTORIES,
    SCOUT_COST, COLONIST_COST, TRANSPORT_SPEED_PENALTY,
    BASE_RESEARCH_MOD, RESEARCH_INTEREST,
    FUEL_RANGE_TIERS, WARP_TIERS, COLONIZATION_TIERS,
    ROBOT_CONTROLS_TIERS, IMPROVED_INDUSTRIAL_TIERS,
    WASTE_REDUCTION_TIERS, ECO_RESTORATION_TIERS,
    TERRAFORMING_TIERS,
    PLANET_HOSTILITY, STARTING_COLONIZE_HOSTILITY,
    TechAvailability, tech_availability_all,
)
from .planet import (
    TechState, SpendingAlloc, PlanetState,
    gross_production, waste_cleanup_cost, manned_factories,
    effective_robot_controls, worker_productivity,
    pop_growth, factory_build_cost, max_factories_for_planet,
    make_homeworld, make_colony, starting_fleet_value,
)
from .map_generator import GalaxyMap, StarSystem


# ---------------------------------------------------------------------------
# Strategy definition
# ---------------------------------------------------------------------------

class TechTarget(Enum):
    """Which tech category to prioritize research in."""
    NONE = auto()          # no research spending
    RANGE = auto()         # propulsion — fuel range
    PROPULSION = auto()    # propulsion — warp speed
    PLANETOLOGY = auto()   # colonization gates
    CLEANUP = auto()       # construction — waste reduction
    ECO_RESTORE = auto()   # planetology — eco restoration
    INDUSTRY = auto()      # construction — improved industrial
    ROBOT_CONTROLS = auto()  # computers — robot controls


@dataclass
class OpeningStrategy:
    """Continuous expansion policy.

    Turn 1: send starting colony ship to best available target.
    Then loop: build factories -> build colony ship -> repeat.
    Research when no viable targets exist or as configured.
    Transport pop to colonies continuously.

    The GA evolves these policy parameters — the simulator handles
    target selection automatically based on what's reachable.
    """
    # Factory policy: build to this many before each colony ship
    factory_target: int = 100

    # Colony target selection
    min_planet_size: int = 30        # don't colonize planets smaller than this
    colony_ship_cost: float = COLONY_SHIP_BASE_COST

    # Transport policy (continuous)
    hw_min_pop: int = 5              # keep at least this many on homeworld
    transport_fill_ratio: float = 0.5  # fill colony to this fraction of capacity
    transport_delay: int = 0         # turns after founding to start transports

    # Tech research
    tech_priority: TechTarget = TechTarget.NONE
    tech_priority_2: TechTarget = TechTarget.NONE  # secondary tech (after first maxes or as fallback)
    # When to research: "always" (split with industry), "no_targets" (only when
    # nothing to expand to), "after_factories" (after hitting factory target)
    tech_start_phase: str = "no_targets"
    research_fraction: float = 0.5  # fraction of available BC to research (when splitting)

    # Expansion limits (for tractability, not game rules)
    max_colonies: int = 8


# ---------------------------------------------------------------------------
# Empire state
# ---------------------------------------------------------------------------

@dataclass
class ColonyState:
    """A colonized planet in the empire."""
    system_idx: int            # index into GalaxyMap.systems
    planet: PlanetState        # mutable economic state
    spending: SpendingAlloc = field(default_factory=lambda: SpendingAlloc(industry=1.0))
    founded_turn: int = 0


@dataclass
class Fleet:
    """A fleet in transit."""
    origin_idx: int
    dest_idx: int
    ship_type: str             # "colony_ship", "transport", "scout"
    colonists: int = 0         # pop carried (deducted from origin on launch)
    turns_remaining: int = 0
    cost: float = 0.0          # build cost (for maintenance tracking)


@dataclass
class ResearchState:
    """Accumulated research progress."""
    # BC accumulated per category
    accumulated: dict = field(default_factory=lambda: {cat: 0.0 for cat in TechCategory})
    # Current research target per category (tech tier index)
    target_tier: dict = field(default_factory=lambda: {cat: 0 for cat in TechCategory})


@dataclass
class EmpireSnapshot:
    """State of the empire at a given turn."""
    turn: int
    colonies: int
    total_pop: float
    total_factories: int
    total_production: float       # gross
    total_net_production: float   # after waste + maintenance
    total_research: float         # research BC generated this turn
    fleet_value: float
    tech: TechState
    waste_cost: float
    maintenance_cost: float
    # Per-colony detail
    colony_details: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Tech progression
# ---------------------------------------------------------------------------

# Maps TechTarget to (TechCategory, tier_list, tech_state_field, tier_list_key)
# tier_list_key is used for TechAvailability lookups
TECH_TARGET_MAP = {
    TechTarget.RANGE: (TechCategory.PROPULSION, FUEL_RANGE_TIERS, "fuel_range", "fuel_range"),
    TechTarget.PROPULSION: (TechCategory.PROPULSION, WARP_TIERS, "warp_speed", "warp"),
    TechTarget.PLANETOLOGY: (TechCategory.PLANETOLOGY, COLONIZATION_TIERS, "colonize_hostility", "colonization"),
    TechTarget.CLEANUP: (TechCategory.CONSTRUCTION, WASTE_REDUCTION_TIERS, "waste_mod", "waste_reduction"),
    TechTarget.ECO_RESTORE: (TechCategory.PLANETOLOGY, ECO_RESTORATION_TIERS, "waste_elim", "eco_restoration"),
    TechTarget.INDUSTRY: (TechCategory.CONSTRUCTION, IMPROVED_INDUSTRIAL_TIERS, "factory_cost", "improved_industrial"),
    TechTarget.ROBOT_CONTROLS: (TechCategory.COMPUTER, ROBOT_CONTROLS_TIERS, "robot_controls", "robot_controls"),
}


def research_cost(tech_level: int, racial_mod: float) -> float:
    """BC required to discover a tech at the given level."""
    return BASE_RESEARCH_MOD * (tech_level ** 2) * racial_mod


def advance_tech(tech: TechState, research: ResearchState,
                 research_bc: float, target: TechTarget,
                 race: RaceData,
                 tech_avail: TechAvailability | None = None) -> bool:
    """Apply research spending and check for tech breakthrough.

    Skips tiers that aren't available in the rolled tech tree.
    Returns True if a new tech was discovered.
    """
    if target == TechTarget.NONE or research_bc <= 0:
        return False

    category, tiers, field_name, tier_key = TECH_TARGET_MAP[target]

    # Find current tier index
    current_value = getattr(tech, field_name)
    current_tier = 0
    for i, tier in enumerate(tiers):
        if tier.value == current_value:
            current_tier = i
            break

    # Find next AVAILABLE tier (skip unavailable ones)
    next_tier = -1
    for i in range(current_tier + 1, len(tiers)):
        if tech_avail is None or tech_avail.is_available(tier_key, i):
            next_tier = i
            break

    if next_tier < 0:
        return False  # no available tiers above current

    next_tech = tiers[next_tier]
    racial_mod = race.tech_cost_mods[category]
    cost = research_cost(next_tech.level, racial_mod)

    # Accumulate and check
    research.accumulated[category] += research_bc
    if research.accumulated[category] >= cost:
        research.accumulated[category] -= cost
        setattr(tech, field_name, next_tech.value)
        return True

    return False


# ---------------------------------------------------------------------------
# Empire simulator
# ---------------------------------------------------------------------------

class EmpireSimulator:
    """Simulates a single empire's continuous expansion.

    Turn 1: send starting colony ship to best target.
    Each subsequent turn: build factories, build colony ships,
    research tech, transport pop — based on policy parameters.
    Automatically selects next colony target from available options.
    """

    def __init__(self, galaxy: GalaxyMap, empire_id: int,
                 race_name: str, strategy: OpeningStrategy,
                 tech_avail: TechAvailability | None = None,
                 global_claimed: set | None = None):
        self.galaxy = galaxy
        self.empire_id = empire_id
        self.race = RACES[race_name]
        self.race_name = race_name
        self.strategy = strategy
        self.tech = TechState()
        self.research = ResearchState()
        self.tech_avail = tech_avail  # None = all techs available
        # Shared set of systems claimed by ANY empire (None = single-empire mode)
        self.global_claimed = global_claimed

        # Initialize homeworld
        hw_idx = galaxy.homeworld_indices[empire_id]
        hw_planet = make_homeworld(race_name)
        self.colonies: list[ColonyState] = [
            ColonyState(system_idx=hw_idx, planet=hw_planet, founded_turn=0)
        ]

        # Fleet tracking
        self.fleets: list[Fleet] = []
        self.fleet_value = starting_fleet_value()
        self.friendly_systems: set[int] = {hw_idx}

        # State tracking
        self.turn = 0
        self.ship_build_progress = 0.0
        self.building_colony_ship = False
        self.colony_ship_target_idx = -1  # where the current ship is going
        self.starting_ship_sent = False
        self.colony_landed_turns: dict[int, int] = {}
        self.colonized_systems: set[int] = {hw_idx}
        self.ships_in_transit: set[int] = set()  # target systems with ships en route

    @property
    def homeworld(self) -> ColonyState:
        return self.colonies[0]

    def total_production(self) -> float:
        """Sum of gross production across all colonies."""
        return sum(
            gross_production(c.planet, self.tech, self.race)
            for c in self.colonies
        )

    def total_waste_cost(self) -> float:
        return sum(
            waste_cleanup_cost(c.planet, self.tech, self.race)
            for c in self.colonies
        )

    def total_maintenance(self) -> float:
        return self.fleet_value * FLEET_MAINTENANCE_PCT

    def total_net_production(self) -> float:
        return max(0, self.total_production() - self.total_waste_cost()
                   - self.total_maintenance())

    def _find_next_colony_target(self) -> int:
        """Find the best colonizable system not yet claimed or targeted.

        Scores each candidate by planet quality PLUS a connectivity bonus
        for how many new habitable planets colonizing it would bring into
        fuel range (the "stepping stone" heuristic).

        Returns system index or -1 if nothing available.
        """
        strat = self.strategy

        if len(self.colonies) >= strat.max_colonies:
            return -1

        candidates = []
        reachable = self.galaxy.systems_in_range(
            0, self.tech.fuel_range, self.friendly_systems
        )

        # Pre-compute the set of already-reachable system indices for
        # the connectivity bonus (avoid counting planets we can already reach).
        reachable_set = set(reachable) | self.friendly_systems
        claimed = self.colonized_systems | self.ships_in_transit
        if self.global_claimed:
            claimed = claimed | self.global_claimed

        from .constants import MINERAL_PRODUCTION_MOD

        for idx in reachable:
            if idx in self.colonized_systems or idx in self.ships_in_transit:
                continue
            if self.global_claimed and idx in self.global_claimed:
                continue
            sys = self.galaxy.systems[idx]
            if sys.planet_type == PlanetType.NONE:
                continue
            if sys.planet_size < strat.min_planet_size:
                continue
            if not sys.colonizable_with_hostility(self.tech.colonize_hostility):
                if not self.race.ignores_environment:
                    continue

            # Expansion scoring: grab land fast, quality is secondary.
            # Distance dominates (closer = claimed sooner = less likely
            # stolen by competitors).  Small quality tiebreaker.
            dist = min(self.galaxy.systems[f].distance_to(sys)
                       for f in self.friendly_systems)
            mineral_mod = MINERAL_PRODUCTION_MOD.get(sys.mineral, 1.0)
            quality = sys.planet_size * mineral_mod * 0.1  # tiebreaker only
            base_score = 200 - dist * 10 + quality

            # Connectivity bonus: count habitable planets that would become
            # newly reachable from this candidate (one-level lookahead).
            new_planets = 0
            for j, other in enumerate(self.galaxy.systems):
                if j in reachable_set or j in claimed:
                    continue
                if other.planet_type == PlanetType.NONE:
                    continue
                if sys.distance_to(other) <= self.tech.fuel_range:
                    colonizable = (
                        other.colonizable_with_hostility(self.tech.colonize_hostility)
                        or self.race.ignores_environment
                    )
                    if colonizable:
                        new_planets += 1

            # Each unlocked planet is a big deal — prioritize stepping stones
            score = base_score + new_planets * 80
            candidates.append((idx, score))

        if not candidates:
            return -1

        candidates.sort(key=lambda x: x[1], reverse=True)
        return candidates[0][0]

    def _has_expansion_targets(self) -> bool:
        """Check if there are any viable expansion targets."""
        return self._find_next_colony_target() >= 0

    def _colony_spending(self, colony: ColonyState) -> SpendingAlloc:
        """Determine spending allocation for a colony this turn based on policy."""
        planet = colony.planet
        is_homeworld = (colony == self.homeworld)
        max_fac = max_factories_for_planet(planet, self.tech, self.race)
        eco_need = self._eco_fraction(colony)
        should_research = self._should_research()

        if is_homeworld:
            # Currently building a colony ship?
            if self.building_colony_ship:
                return SpendingAlloc(ship=1.0 - eco_need, ecology=eco_need)

            # Factories below target? Build them.
            if planet.factories < min(self.strategy.factory_target, max_fac):
                if should_research:
                    avail = 1.0 - eco_need
                    rf = self.strategy.research_fraction
                    return SpendingAlloc(industry=avail * (1 - rf), research=avail * rf,
                                        ecology=eco_need)
                return SpendingAlloc(industry=1.0 - eco_need, ecology=eco_need)

            # Factories at target — should we build a colony ship?
            next_target = self._find_next_colony_target()
            if next_target >= 0:
                self.building_colony_ship = True
                self.colony_ship_target_idx = next_target
                return SpendingAlloc(ship=1.0 - eco_need, ecology=eco_need)

            # Nothing to expand to — research
            return SpendingAlloc(research=1.0 - eco_need, ecology=eco_need)
        else:
            # Colony: build factories until full, then research
            if planet.factories < max_fac:
                return SpendingAlloc(industry=1.0 - eco_need, ecology=eco_need)
            return SpendingAlloc(research=1.0 - eco_need, ecology=eco_need)

    def _should_research(self) -> bool:
        """Determine if we should be investing in research."""
        strat = self.strategy
        if strat.tech_priority == TechTarget.NONE and strat.tech_priority_2 == TechTarget.NONE:
            return False
        if strat.tech_start_phase == "always":
            return True
        if strat.tech_start_phase == "no_targets":
            return not self._has_expansion_targets()
        if strat.tech_start_phase == "after_factories":
            return self.homeworld.planet.factories >= strat.factory_target
        return False

    def _has_researchable_tiers(self, target: TechTarget) -> bool:
        """Check if there are any available tiers above current for this target."""
        if target == TechTarget.NONE or target not in TECH_TARGET_MAP:
            return False
        _, tiers, field_name, tier_key = TECH_TARGET_MAP[target]
        current_value = getattr(self.tech, field_name)

        # Find current tier index
        current_tier = 0
        for i, tier in enumerate(tiers):
            if tier.value == current_value:
                current_tier = i
                break

        # Check if any tier above current is available
        for i in range(current_tier + 1, len(tiers)):
            if self.tech_avail is None or self.tech_avail.is_available(tier_key, i):
                return True
        return False

    def _current_tech_target(self) -> TechTarget:
        """Return which tech to research right now.

        Uses primary tech until maxed/exhausted, then falls back to secondary.
        """
        strat = self.strategy
        if strat.tech_priority != TechTarget.NONE:
            if self._has_researchable_tiers(strat.tech_priority):
                return strat.tech_priority
        # Primary maxed/unavailable — try secondary
        if strat.tech_priority_2 != TechTarget.NONE:
            if self._has_researchable_tiers(strat.tech_priority_2):
                return strat.tech_priority_2
        return TechTarget.NONE

    def _eco_fraction(self, colony: ColonyState) -> float:
        """Minimum ecology spending needed for waste cleanup.

        Returns fraction of production needed for cleanup.
        """
        if self.race.ignores_environment:
            return 0.0

        prod = gross_production(colony.planet, self.tech, self.race)
        if prod <= 0:
            return 0.0

        cleanup = waste_cleanup_cost(colony.planet, self.tech, self.race)
        # Need at least cleanup cost in ecology. Add a small buffer for pop growth.
        needed = cleanup + 1.0  # +1 BC for minimal pop growth
        return min(0.5, needed / prod)  # cap at 50% ecology

    def _process_colony_turn(self, colony: ColonyState) -> dict:
        """Process one turn for a single colony. Returns turn details."""
        planet = colony.planet
        planet.effective_max_pop = planet.max_pop + self.tech.terraform_bonus

        spending = self._colony_spending(colony)
        prod = gross_production(planet, self.tech, self.race)
        cleanup = waste_cleanup_cost(planet, self.tech, self.race)

        # Empire-wide maintenance distributed proportionally
        total_prod = self.total_production()
        total_maint = self.total_maintenance()
        if total_prod > 0:
            maint_share = total_maint * (prod / total_prod)
        else:
            maint_share = 0

        net = max(0, prod - cleanup - maint_share)

        # Allocate
        ship_bc = net * spending.ship
        industry_bc = net * spending.industry
        ecology_bc = net * spending.ecology
        research_bc = net * spending.research

        # Build factories
        factories_built = 0
        if industry_bc > 0:
            cost_per = factory_build_cost(self.tech, self.race)
            max_fac = max_factories_for_planet(planet, self.tech, self.race)
            if planet.factories < max_fac:
                can_build = industry_bc / cost_per
                room = max_fac - planet.factories
                factories_built = min(can_build, room)
                planet.factories = min(max_fac, planet.factories + int(factories_built))

        # Ecology: waste cleanup + pop growth
        eco_excess = max(0, ecology_bc - cleanup)
        growth = pop_growth(planet, self.tech, self.race, eco_excess)
        planet.pop = min(planet.effective_max_pop, planet.pop + growth)

        # Waste
        if not self.race.ignores_environment:
            from .planet import waste_generated
            new_waste = waste_generated(planet, self.tech, self.race)
            cleaned = cleanup * self.tech.waste_elim
            planet.waste = max(0, planet.waste + new_waste - cleaned)

        # Ship building (homeworld only, during building_ship phase)
        ship_completed = False
        if ship_bc > 0:
            self.ship_build_progress += ship_bc
            if self.ship_build_progress >= self.strategy.colony_ship_cost:
                ship_completed = True
                self.ship_build_progress -= self.strategy.colony_ship_cost

        # Research — try primary tech, if maxed switch to secondary
        if research_bc > 0:
            effective_rp = research_bc * self.race.research_bonus
            target = self._current_tech_target()
            if target != TechTarget.NONE:
                advance_tech(self.tech, self.research, effective_rp,
                            target, self.race, self.tech_avail)

        return {
            "system_idx": colony.system_idx,
            "pop": planet.pop,
            "factories": planet.factories,
            "production": prod,
            "net": net,
            "cleanup": cleanup,
            "maintenance": maint_share,
            "industry": industry_bc,
            "ecology": ecology_bc,
            "research": research_bc,
            "ship": ship_bc,
            "factories_built": factories_built,
            "growth": growth,
            "ship_completed": ship_completed,
        }

    def simulate_turn(self) -> EmpireSnapshot:
        """Simulate one turn of the entire empire."""
        self.turn += 1

        # Turn 1: send starting colony ship to best available target
        if self.turn == 1 and not self.starting_ship_sent:
            target = self._find_next_colony_target()
            if target >= 0:
                self._send_colony_ship_to(target, cost=0)  # starting ship is free
                self.starting_ship_sent = True

        # Process fleets (move ships)
        landed_fleets = []
        for fleet in self.fleets:
            fleet.turns_remaining -= 1
            if fleet.turns_remaining <= 0:
                landed_fleets.append(fleet)

        for fleet in landed_fleets:
            self.fleets.remove(fleet)
            if fleet.ship_type == "colony_ship":
                self._land_colony_ship(fleet)
                self.fleet_value = max(0, self.fleet_value - fleet.cost)
            elif fleet.ship_type == "transport":
                self._land_transport(fleet)

        # Process each colony
        details = []
        for colony in self.colonies:
            detail = self._process_colony_turn(colony)
            details.append(detail)

            # Colony ship completed — launch it
            if detail["ship_completed"] and self.building_colony_ship:
                self._send_colony_ship_to(
                    self.colony_ship_target_idx,
                    cost=self.strategy.colony_ship_cost,
                )
                self.building_colony_ship = False
                self.colony_ship_target_idx = -1

        # Continuous transport policy
        self._process_transports()

        # Build snapshot
        total_prod = sum(d["production"] for d in details)
        total_net = sum(d["net"] for d in details)
        total_research = sum(d["research"] for d in details)
        total_waste = sum(d["cleanup"] for d in details)
        total_maint = sum(d["maintenance"] for d in details)

        return EmpireSnapshot(
            turn=self.turn,
            colonies=len(self.colonies),
            total_pop=sum(c.planet.pop for c in self.colonies),
            total_factories=sum(c.planet.factories for c in self.colonies),
            total_production=total_prod,
            total_net_production=total_net,
            total_research=total_research,
            fleet_value=self.fleet_value,
            tech=deepcopy(self.tech),
            waste_cost=total_waste,
            maintenance_cost=total_maint,
            colony_details=details,
        )

    def _send_colony_ship_to(self, target_idx: int, cost: float):
        """Send a colony ship to a target system."""
        target_sys = self.galaxy.systems[target_idx]

        # Transit time from nearest friendly system
        min_dist = min(
            self.galaxy.systems[idx].distance_to(target_sys)
            for idx in self.friendly_systems
        )
        transit_turns = math.ceil(min_dist / self.tech.warp_speed)

        fleet = Fleet(
            origin_idx=self.colonies[0].system_idx,
            dest_idx=target_idx,
            ship_type="colony_ship",
            colonists=2,  # fixed colony ship population
            turns_remaining=transit_turns,
            cost=cost,
        )
        self.fleets.append(fleet)
        self.ships_in_transit.add(target_idx)
        if cost > 0:
            self.fleet_value += cost

    def _land_colony_ship(self, fleet: Fleet):
        """Land a colony ship and establish a new colony."""
        target = self.galaxy.systems[fleet.dest_idx]

        # Check if another empire claimed it first (competitive mode)
        if self.global_claimed and fleet.dest_idx in self.global_claimed:
            self.ships_in_transit.discard(fleet.dest_idx)
            return  # another empire got there first, ship wasted

        # Check if planet is colonizable
        if not target.colonizable_with_hostility(self.tech.colonize_hostility):
            self.ships_in_transit.discard(fleet.dest_idx)
            return  # can't colonize — ship wasted

        colony_planet = make_colony(
            planet_size=target.planet_size,
            planet_type=target.planet_type,
            mineral=target.mineral,
            environment=target.environment,
            seed_pop=2,
        )
        colony = ColonyState(
            system_idx=fleet.dest_idx,
            planet=colony_planet,
            founded_turn=self.turn,
        )
        self.colonies.append(colony)
        self.friendly_systems.add(fleet.dest_idx)
        self.colonized_systems.add(fleet.dest_idx)
        self.ships_in_transit.discard(fleet.dest_idx)
        self.colony_landed_turns[fleet.dest_idx] = self.turn
        if self.global_claimed is not None:
            self.global_claimed.add(fleet.dest_idx)

    def _process_transports(self):
        """Continuous transport policy: each turn, send excess homeworld pop to colonies.

        For each non-homeworld colony that's below transport_fill_ratio of capacity:
        - Send all homeworld pop above hw_min_pop
        - Respect transport_delay (turns after colony founding)
        - Keep enough pop to man homeworld factories (factories / robot_controls)
        """
        if len(self.colonies) < 2:
            return

        strat = self.strategy
        rc = effective_robot_controls(self.tech, self.race)

        # Minimum pop to keep: max of hw_min_pop and factories/rc (to man factories)
        factory_min = math.ceil(self.homeworld.planet.factories / rc) if rc > 0 else 0
        keep_pop = max(strat.hw_min_pop, factory_min)

        for colony in self.colonies[1:]:
            # Check transport delay
            landed_turn = self.colony_landed_turns.get(colony.system_idx, -1)
            if landed_turn < 0:
                continue
            if self.turn < landed_turn + strat.transport_delay:
                continue

            # Check if colony needs more pop
            fill_target = colony.planet.max_pop * strat.transport_fill_ratio
            if colony.planet.pop >= fill_target:
                continue

            # How many can we send?
            available = int(self.homeworld.planet.pop) - keep_pop
            if available <= 0:
                continue

            # Don't overfill the colony (accounting for in-transit transports)
            needed = int(fill_target - colony.planet.pop)
            pop_to_send = min(available, max(1, needed))

            if pop_to_send <= 0:
                continue

            self.homeworld.planet.pop -= pop_to_send

            target_sys = self.galaxy.systems[colony.system_idx]
            transport_speed = max(1, self.tech.warp_speed - TRANSPORT_SPEED_PENALTY)
            min_dist = min(
                self.galaxy.systems[idx].distance_to(target_sys)
                for idx in self.friendly_systems
            )
            transit_turns = math.ceil(min_dist / transport_speed)

            fleet = Fleet(
                origin_idx=self.colonies[0].system_idx,
                dest_idx=colony.system_idx,
                ship_type="transport",
                colonists=pop_to_send,
                turns_remaining=transit_turns,
                cost=0,
            )
            self.fleets.append(fleet)

    def _land_transport(self, fleet: Fleet):
        """Land a transport — add colonists to the target colony."""
        for colony in self.colonies:
            if colony.system_idx == fleet.dest_idx:
                max_p = colony.planet.max_pop + self.tech.terraform_bonus
                colony.planet.pop = min(max_p, colony.planet.pop + fleet.colonists)
                return


def simulate_opening(
    galaxy: GalaxyMap,
    empire_id: int,
    race_name: str,
    strategy: OpeningStrategy,
    turns: int = 100,
    tech_avail: TechAvailability | None = None,
) -> list[EmpireSnapshot]:
    """Run a full opening simulation.

    Args:
        tech_avail: If provided, constrains which tech tiers are researchable.
                    None means all techs available (backward compatible).

    Returns a list of EmpireSnapshot, one per turn.
    """
    sim = EmpireSimulator(galaxy, empire_id, race_name, strategy, tech_avail=tech_avail)
    history = []
    for _ in range(turns):
        snapshot = sim.simulate_turn()
        history.append(snapshot)
    return history


# ---------------------------------------------------------------------------
# Analysis helpers
# ---------------------------------------------------------------------------

def compare_strategies(
    galaxy: GalaxyMap,
    empire_id: int,
    race_name: str,
    strategies: list[OpeningStrategy],
    turns: int = 100,
    tech_avail: TechAvailability | None = None,
) -> list[dict]:
    """Run multiple strategies on the same map and compare results."""
    results = []
    for i, strategy in enumerate(strategies):
        history = simulate_opening(galaxy, empire_id, race_name, strategy, turns, tech_avail)
        final = history[-1]

        # Find production at key milestones
        prod_at = {}
        for milestone in [25, 50, 75, 100]:
            if milestone <= turns:
                prod_at[milestone] = history[milestone - 1].total_net_production

        results.append({
            "strategy_idx": i,
            "strategy": strategy,
            "final_production": final.total_net_production,
            "final_pop": final.total_pop,
            "final_factories": final.total_factories,
            "final_colonies": final.colonies,
            "cumulative_production": sum(h.total_net_production for h in history),
            "production_at": prod_at,
            "tech_at_end": deepcopy(final.tech),
        })

    results.sort(key=lambda r: r["cumulative_production"], reverse=True)
    return results


def print_history(history: list[EmpireSnapshot], every: int = 1):
    """Print a turn-by-turn history table."""
    print(f"{'Turn':>4} | {'Col':>3} | {'Pop':>7} | {'Fac':>5} | "
          f"{'Gross':>7} | {'Net':>7} | {'Waste':>7} | {'Maint':>7} | "
          f"{'Range':>5} | {'Warp':>4} | {'RC':>2}")
    print("-" * 85)
    for snap in history:
        if snap.turn % every != 0 and snap.turn != 1:
            continue
        print(f"{snap.turn:4d} | {snap.colonies:3d} | {snap.total_pop:7.1f} | "
              f"{snap.total_factories:5d} | {snap.total_production:7.1f} | "
              f"{snap.total_net_production:7.1f} | {snap.waste_cost:7.1f} | "
              f"{snap.maintenance_cost:7.1f} | {snap.tech.fuel_range:5d} | "
              f"{snap.tech.warp_speed:4d} | {snap.tech.robot_controls:2d}")


# ---------------------------------------------------------------------------
# Multi-empire competitive simulation
# ---------------------------------------------------------------------------

class MultiEmpireSimulator:
    """Simulate multiple empires competing for planets on the same map.

    No combat — empires simply block each other by claiming systems first.
    All empires share a global_claimed set so they can't colonize the
    same planet twice.
    """

    def __init__(self, galaxy: GalaxyMap,
                 race_configs: list[tuple]):
        """
        Args:
            galaxy: Shared galaxy map with homeworld_indices for each empire
            race_configs: List of (race_name, strategy, tech_avail|None) per empire.
                          Order matches galaxy.homeworld_indices.
        """
        self.galaxy = galaxy
        self.race_configs = race_configs

        # Shared set: all homeworlds start claimed
        self.global_claimed: set[int] = set(galaxy.homeworld_indices[:len(race_configs)])

        # Create one simulator per empire
        self.simulators: list[EmpireSimulator] = []
        for i, (race_name, strategy, tech_avail) in enumerate(race_configs):
            sim = EmpireSimulator(
                galaxy, i, race_name, strategy,
                tech_avail=tech_avail,
                global_claimed=self.global_claimed,
            )
            self.simulators.append(sim)

    def simulate(self, turns: int = 150) -> dict[str, list[EmpireSnapshot]]:
        """Run the full multi-empire simulation.

        Each turn, all empires process in order. The global_claimed set
        is updated in real-time so later empires in turn order see
        earlier empires' colonizations immediately.

        Returns dict mapping race_name to list of EmpireSnapshot.
        """
        histories: dict[str, list[EmpireSnapshot]] = {}
        for sim in self.simulators:
            histories[sim.race_name] = []

        for _ in range(turns):
            for sim in self.simulators:
                snap = sim.simulate_turn()
                histories[sim.race_name].append(snap)

        return histories

    def summary(self, histories: dict[str, list[EmpireSnapshot]]) -> list[dict]:
        """Summarize results for each empire, sorted by cumulative BC."""
        results = []
        for sim in self.simulators:
            name = sim.race_name
            history = histories[name]
            final = history[-1]
            cumulative = sum(h.total_net_production for h in history)

            colony_turns = []
            for i, h in enumerate(history):
                if h.colonies > len(colony_turns) + 1:
                    colony_turns.append(i + 1)

            results.append({
                "race": name,
                "cumulative": cumulative,
                "final_net": final.total_net_production,
                "final_pop": final.total_pop,
                "final_factories": final.total_factories,
                "final_colonies": final.colonies,
                "colony_turns": colony_turns,
                "tech": final.tech,
            })

        results.sort(key=lambda r: r["cumulative"], reverse=True)
        return results


def simulate_competitive(
    galaxy: GalaxyMap,
    race_configs: list[tuple],
    turns: int = 150,
) -> tuple[dict[str, list[EmpireSnapshot]], list[dict]]:
    """Convenience function for competitive simulation.

    Args:
        galaxy: Map with homeworld_indices for each empire
        race_configs: [(race_name, strategy, tech_avail|None), ...]
        turns: How many turns to simulate

    Returns:
        (histories, summary) where histories is per-race snapshot lists
        and summary is sorted race rankings.
    """
    multi = MultiEmpireSimulator(galaxy, race_configs)
    histories = multi.simulate(turns)
    summary = multi.summary(histories)
    return histories, summary
