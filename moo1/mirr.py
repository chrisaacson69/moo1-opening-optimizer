"""
MIRR-based investment analysis for MOO1 opening decisions.

Computes the Modified Internal Rate of Return for:
1. Building the next factory on homeworld
2. Building a colony ship to colonize a target planet

The decision rule: whichever has the higher MIRR is the better investment.
"""

from dataclasses import dataclass
from copy import deepcopy

from .constants import (
    Mineral, Environment, PlanetType, RaceData, RACES,
    MINERAL_PRODUCTION_MOD, FACTORY_OUTPUT, COLONY_SHIP_BASE_COST,
    FLEET_MAINTENANCE_PCT,
)
from .planet import (
    PlanetState, TechState, SpendingAlloc, TurnResult,
    make_homeworld, make_colony,
    gross_production, factory_build_cost, effective_robot_controls,
    max_factories_for_planet, simulate_planet, simulate_turn,
    worker_productivity, manned_factories,
)


@dataclass
class MIRRResult:
    """Result of an MIRR calculation for a single investment."""
    investment_type: str        # "factory" or "colony"
    cost: float                 # total BC cost of the investment
    mirr: float                 # Modified Internal Rate of Return (per turn)
    payback_turns: int          # turns to break even
    cumulative_return: float    # total BC returned over horizon
    net_value: float            # cumulative_return - cost
    description: str            # human-readable summary


def factory_mirr(
    planet: PlanetState,
    tech: TechState,
    race: RaceData,
    horizon: int = 50,
    reinvestment_rate: float = 0.0,
) -> MIRRResult:
    """Compute MIRR for building one additional factory.

    Simulation-based: runs two projections (with and without the extra
    factory) and computes MIRR from the difference in production streams.
    Captures: manning delays, factory cap limits, population growth effects.
    """
    cost = factory_build_cost(tech, race)
    rc = effective_robot_controls(tech, race)
    max_fac = max_factories_for_planet(planet, tech, race)

    # No room at all
    if planet.factories >= max_fac:
        return MIRRResult(
            investment_type="factory",
            cost=cost,
            mirr=0.0,
            payback_turns=horizon + 1,
            cumulative_return=0.0,
            net_value=-cost,
            description="No benefit — factory cap reached",
        )

    # Simulate WITHOUT the extra factory
    base_planet = deepcopy(planet)
    spending = SpendingAlloc(industry=0.5, ecology=0.3, research=0.2)
    base_results = simulate_planet(base_planet, tech, race, spending, turns=horizon)

    # Simulate WITH the extra factory
    plus_planet = deepcopy(planet)
    plus_planet.factories += 1
    plus_results = simulate_planet(plus_planet, tech, race, spending, turns=horizon)

    # Marginal production = difference between the two streams
    fv_returns = 0.0
    cumulative = 0.0
    payback = horizon + 1

    for t in range(horizon):
        delta = plus_results[t].net_production - base_results[t].net_production
        if delta < 0:
            delta = 0.0  # factory can't hurt (at worst, unmanned = no difference)
        turns_remaining = horizon - t - 1
        fv_returns += delta * (1 + reinvestment_rate) ** turns_remaining
        cumulative += delta
        if cumulative >= cost and payback > horizon:
            payback = t + 1

    # MIRR
    if cost > 0 and fv_returns > 0:
        mirr = (fv_returns / cost) ** (1.0 / horizon) - 1.0
    else:
        mirr = 0.0

    avg_delta = cumulative / horizon if horizon > 0 else 0.0
    return MIRRResult(
        investment_type="factory",
        cost=cost,
        mirr=mirr,
        payback_turns=payback,
        cumulative_return=cumulative,
        net_value=cumulative - cost,
        description=f"Factory: {cost:.0f} BC, avg +{avg_delta:.2f} BC/turn, payback {payback}t, fac={planet.factories+1}/{max_fac}",
    )


def colony_mirr(
    homeworld: PlanetState,
    tech: TechState,
    race: RaceData,
    target_size: int = 80,
    target_mineral: Mineral = Mineral.NORMAL,
    target_environment: Environment = Environment.NORMAL,
    target_type: PlanetType = PlanetType.TERRAN,
    distance: int = 3,
    seed_pop: int = 2,
    horizon: int = 50,
    reinvestment_rate: float = 0.0,
) -> MIRRResult:
    """Compute MIRR for building a colony ship and colonizing a target.

    Costs include:
    - Colony ship construction (590 BC)
    - Fleet maintenance during build + transit
    - Opportunity cost: lost homeworld production while building
    - Lost population (seed colonists removed from homeworld)

    Returns:
    - New colony's net production stream over the horizon
    """
    ship_cost = COLONY_SHIP_BASE_COST

    # Estimate turns to build the ship
    hw_prod = gross_production(homeworld, tech, race)
    # Assume we dedicate ~50% of net production to ship building
    # (rest still goes to factories/eco)
    net_available = hw_prod * 0.5
    if net_available <= 0:
        net_available = 1.0
    build_turns = max(1, int(ship_cost / net_available + 0.5))

    # Transit time (turns at warp speed)
    transit_turns = max(1, distance // tech.warp_speed)

    # Total delay before colony starts producing
    delay = build_turns + transit_turns

    # --- Costs ---
    # 1. Ship construction cost
    construction_cost = ship_cost

    # 2. Maintenance during build + transit
    # Fleet value increases by ship_cost when ship is built
    total_fleet = ship_cost  # simplified: just the colony ship
    maintenance_per_turn = total_fleet * FLEET_MAINTENANCE_PCT
    maintenance_cost = maintenance_per_turn * (build_turns + transit_turns)

    # 3. Lost homeworld population (seed colonists)
    # Each colonist produces worker_productivity BC/turn
    wp = worker_productivity(tech, race)
    pop_loss_per_turn = seed_pop * wp * MINERAL_PRODUCTION_MOD[homeworld.mineral]
    pop_loss_cost = pop_loss_per_turn * horizon  # lost for remainder of horizon

    total_cost = construction_cost + maintenance_cost + pop_loss_cost

    # --- Returns ---
    # Simulate the new colony from landing to horizon
    colony = make_colony(
        planet_size=target_size,
        planet_type=target_type,
        mineral=target_mineral,
        environment=target_environment,
        seed_pop=seed_pop,
    )

    # Colony spending: industry-heavy to build factories fast
    colony_spending = SpendingAlloc(
        industry=0.6,
        ecology=0.2,
        research=0.2,
    )

    remaining_turns = max(0, horizon - delay)
    colony_results = simulate_planet(
        planet=colony,
        tech=tech,
        race=race,
        spending=colony_spending,
        turns=remaining_turns,
    )

    # Compute future value of colony production stream
    fv_returns = 0.0
    cumulative = 0.0
    payback = horizon + 1

    for i, result in enumerate(colony_results):
        t = delay + i + 1  # actual turn number
        if t > horizon:
            break
        turns_remaining = horizon - t
        fv_returns += result.net_production * (1 + reinvestment_rate) ** turns_remaining
        cumulative += result.net_production
        if cumulative >= total_cost and payback > horizon:
            payback = t

    # MIRR
    if total_cost > 0 and fv_returns > 0:
        mirr = (fv_returns / total_cost) ** (1.0 / horizon) - 1.0
    else:
        mirr = 0.0

    return MIRRResult(
        investment_type="colony",
        cost=total_cost,
        mirr=mirr,
        payback_turns=payback,
        cumulative_return=cumulative,
        net_value=cumulative - total_cost,
        description=(
            f"Colony: {target_size} {target_mineral.name} @ {distance}pc, "
            f"build {build_turns}t + transit {transit_turns}t = {delay}t delay, "
            f"total cost {total_cost:.0f} BC, payback {payback}t"
        ),
    )


def compare_investments(
    homeworld: PlanetState,
    tech: TechState,
    race: RaceData,
    target_size: int = 80,
    target_mineral: Mineral = Mineral.NORMAL,
    target_environment: Environment = Environment.NORMAL,
    distance: int = 3,
    seed_pop: int = 2,
    horizon: int = 50,
) -> dict:
    """Compare factory vs colony investment at current game state.

    Returns dict with both MIRR results and the recommendation.
    """
    fac = factory_mirr(homeworld, tech, race, horizon)
    col = colony_mirr(
        homeworld, tech, race,
        target_size=target_size,
        target_mineral=target_mineral,
        target_environment=target_environment,
        distance=distance,
        seed_pop=seed_pop,
        horizon=horizon,
    )

    if fac.mirr > col.mirr:
        decision = "BUILD FACTORY"
        reason = f"Factory MIRR ({fac.mirr:.4f}) > Colony MIRR ({col.mirr:.4f})"
    elif col.mirr > fac.mirr:
        decision = "BUILD COLONY SHIP"
        reason = f"Colony MIRR ({col.mirr:.4f}) > Factory MIRR ({fac.mirr:.4f})"
    else:
        decision = "INDIFFERENT"
        reason = "Equal MIRR"

    return {
        "factory": fac,
        "colony": col,
        "decision": decision,
        "reason": reason,
    }


def find_crossover(
    race_name: str = "Human",
    target_size: int = 80,
    target_mineral: Mineral = Mineral.NORMAL,
    target_environment: Environment = Environment.NORMAL,
    distance: int = 3,
    seed_pop: int = 2,
    horizon: int = 50,
    max_factories: int = 200,
) -> list[dict]:
    """Simulate homeworld factory building and find when colony MIRR exceeds factory MIRR.

    Grows the homeworld turn by turn, computing both MIRRs at each step.
    Returns the full trajectory.
    """
    race = RACES[race_name]
    tech = TechState()
    hw = make_homeworld(race_name)

    # Spend everything on industry + eco
    spending = SpendingAlloc(industry=0.7, ecology=0.3)

    trajectory = []

    for turn in range(1, max_factories + 1):
        # Compute MIRRs at current state
        result = compare_investments(
            homeworld=deepcopy(hw),
            tech=tech,
            race=race,
            target_size=target_size,
            target_mineral=target_mineral,
            target_environment=target_environment,
            distance=distance,
            seed_pop=seed_pop,
            horizon=horizon,
        )

        trajectory.append({
            "turn": turn,
            "pop": hw.pop,
            "factories": hw.factories,
            "production": gross_production(hw, tech, race),
            "factory_mirr": result["factory"].mirr,
            "colony_mirr": result["colony"].mirr,
            "decision": result["decision"],
            "factory_desc": result["factory"].description,
            "colony_desc": result["colony"].description,
        })

        # Advance one turn
        simulate_turn(hw, tech, race, spending, turn=turn)

        # Stop if factories can't grow anymore
        if hw.factories >= max_factories_for_planet(hw, tech, race):
            break

    return trajectory


def print_crossover(trajectory: list[dict]):
    """Pretty-print the crossover analysis."""
    print(f"{'Turn':>4} | {'Pop':>5} | {'Fac':>4} | {'Prod':>7} | "
          f"{'Fac MIRR':>9} | {'Col MIRR':>9} | Decision")
    print("-" * 75)

    prev_decision = None
    for row in trajectory:
        marker = ""
        if prev_decision and row["decision"] != prev_decision:
            marker = " <<<< CROSSOVER"
        prev_decision = row["decision"]

        print(f"{row['turn']:>4} | {row['pop']:>5.1f} | {row['factories']:>4} | "
              f"{row['production']:>7.1f} | {row['factory_mirr']:>9.5f} | "
              f"{row['colony_mirr']:>9.5f} | {row['decision']}{marker}")
