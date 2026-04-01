"""
Opening optimizer: sweep and GA over strategy parameters.

Two modes:
1. Grid sweep: exhaustive search over discrete strategy parameters
2. Genetic algorithm: evolve strategies with continuous parameters

The empire simulator now handles colony target selection automatically —
the optimizer evolves the policy parameters that govern expansion decisions.
"""

import random
import math
from dataclasses import dataclass, field
from copy import deepcopy
from typing import Callable

from .constants import (
    RACES, COLONY_SHIP_BASE_COST,
    TechAvailability, roll_tech_availability, tech_availability_all,
)
from .map_generator import GalaxyMap, StarSystem, generate_map
from .empire import (
    OpeningStrategy, TechTarget, simulate_opening, EmpireSnapshot,
    MultiEmpireSimulator, simulate_competitive,
)
import random as _stdlib_random


# ---------------------------------------------------------------------------
# Fitness evaluation
# ---------------------------------------------------------------------------

def evaluate_strategy(
    galaxy: GalaxyMap,
    empire_id: int,
    race_name: str,
    strategy: OpeningStrategy,
    horizon: int = 100,
    tech_avail: TechAvailability | None = None,
) -> dict:
    """Run a strategy and return fitness metrics."""
    history = simulate_opening(galaxy, empire_id, race_name, strategy, horizon, tech_avail)
    final = history[-1]

    cumulative = sum(h.total_net_production for h in history)

    # Production at milestones
    prod_at = {}
    for t in [25, 50, 75, 100]:
        if t <= horizon:
            prod_at[t] = history[t - 1].total_net_production

    # Find when each new colony lands
    colony_turns = []
    for i, h in enumerate(history):
        if h.colonies > len(colony_turns) + 1:
            colony_turns.append(i + 1)

    return {
        "strategy": strategy,
        "cumulative": cumulative,
        "final_net": final.total_net_production,
        "final_pop": final.total_pop,
        "final_factories": final.total_factories,
        "final_colonies": final.colonies,
        "production_at": prod_at,
        "colony_turns": colony_turns,
        "history": history,
    }


def evaluate_strategy_montecarlo(
    galaxy: GalaxyMap,
    empire_id: int,
    race_name: str,
    strategy: OpeningStrategy,
    horizon: int = 100,
    num_rolls: int = 20,
    tech_seed: int | None = None,
) -> dict:
    """Evaluate a strategy averaged over multiple random tech tree rolls.

    Returns the same dict format as evaluate_strategy, but with
    averaged metrics and an additional 'mc_std' field for variance.
    """
    race = RACES[race_name]
    discovery_pct = race.tech_discovery_pct

    rng = _stdlib_random.Random(tech_seed)
    cumulatives = []
    final_nets = []
    final_colonies_list = []

    best_history = None
    best_cumulative = -1

    for i in range(num_rolls):
        roll_rng = _stdlib_random.Random(rng.randint(0, 2**32))
        ta = roll_tech_availability(discovery_pct, roll_rng,
                                    excluded_tier_keys=race.excluded_tier_keys)
        result = evaluate_strategy(galaxy, empire_id, race_name, strategy,
                                   horizon, tech_avail=ta)
        cumulatives.append(result["cumulative"])
        final_nets.append(result["final_net"])
        final_colonies_list.append(result["final_colonies"])
        if result["cumulative"] > best_cumulative:
            best_cumulative = result["cumulative"]
            best_history = result["history"]

    avg_cum = sum(cumulatives) / len(cumulatives)
    avg_net = sum(final_nets) / len(final_nets)
    avg_col = sum(final_colonies_list) / len(final_colonies_list)

    variance = sum((c - avg_cum) ** 2 for c in cumulatives) / len(cumulatives)
    std_dev = variance ** 0.5

    return {
        "strategy": strategy,
        "cumulative": avg_cum,
        "final_net": avg_net,
        "final_pop": best_history[-1].total_pop if best_history else 0,
        "final_factories": best_history[-1].total_factories if best_history else 0,
        "final_colonies": avg_col,
        "production_at": {},
        "colony_turns": [],
        "history": best_history,
        "mc_std": std_dev,
        "mc_min": min(cumulatives),
        "mc_max": max(cumulatives),
    }


# ---------------------------------------------------------------------------
# Grid sweep
# ---------------------------------------------------------------------------

def grid_sweep(
    galaxy: GalaxyMap,
    empire_id: int,
    race_name: str,
    horizon: int = 100,
    factory_targets: list[int] | None = None,
    hw_min_pops: list[int] | None = None,
    transport_fills: list[float] | None = None,
    tech_priorities: list[TechTarget] | None = None,
    tech_timings: list[str] | None = None,
    max_colonies_list: list[int] | None = None,
) -> list[dict]:
    """Exhaustive grid search over strategy parameters.

    Colony targets are now selected automatically by the simulator —
    the sweep explores policy parameters only.

    Returns results sorted by cumulative production (best first).
    """
    race = RACES[race_name]
    rc = race.robot_controls_adj + 2  # effective starting RC

    # Defaults tuned to race
    if factory_targets is None:
        max_mannable = 50 * rc  # starting pop * effective RC
        factory_targets = [30, 50, 75, max_mannable, max_mannable + 50]
        factory_targets = sorted(set(min(f, 500) for f in factory_targets))

    if hw_min_pops is None:
        hw_min_pops = [5, 15, 25, 40, 50]

    if transport_fills is None:
        transport_fills = [0.25, 0.5, 0.75]

    if tech_priorities is None:
        tech_priorities = [TechTarget.NONE, TechTarget.CLEANUP, TechTarget.ECO_RESTORE]
        if not race.ignores_environment:
            tech_priorities.append(TechTarget.INDUSTRY)

    if tech_timings is None:
        tech_timings = ["always", "no_targets", "after_factories"]

    if max_colonies_list is None:
        max_colonies_list = [4, 6, 8]

    results = []
    total_combos = (len(factory_targets) * len(hw_min_pops) *
                    len(transport_fills) * len(tech_priorities) *
                    len(tech_timings) * len(max_colonies_list))

    for ft in factory_targets:
        for hw_min in hw_min_pops:
            for tf in transport_fills:
                for tp in tech_priorities:
                    for tt in tech_timings:
                        for mc in max_colonies_list:
                            strategy = OpeningStrategy(
                                factory_target=ft,
                                hw_min_pop=hw_min,
                                transport_fill_ratio=tf,
                                tech_priority=tp,
                                tech_start_phase=tt,
                                max_colonies=mc,
                            )
                            result = evaluate_strategy(
                                galaxy, empire_id, race_name, strategy, horizon
                            )
                            results.append(result)

    results.sort(key=lambda r: r["cumulative"], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Genetic Algorithm
# ---------------------------------------------------------------------------

@dataclass
class GAConfig:
    """GA hyperparameters."""
    population_size: int = 100
    generations: int = 50
    elite_count: int = 10
    mutation_rate: float = 0.2
    crossover_rate: float = 0.7
    tournament_size: int = 5


# Genome layout (9 floats, all normalized to [0, 1]):
# 0: factory_target     [10-300]
# 1: hw_min_pop         [2-50]
# 2: transport_fill     [0.1-1.0]
# 3: tech_priority      index into TechTarget enum
# 4: tech_priority_2    index into TechTarget enum (secondary)
# 5: tech_timing        index into timing list
# 6: transport_delay    [0-20]
# 7: max_colonies       [2-10]
# 8: research_fraction  [0.1-0.9]

GENOME_SIZE = 9


def _strategy_to_genome(strategy: OpeningStrategy) -> list[float]:
    """Encode a strategy as a list of floats for GA operations."""
    tech_values = list(TechTarget)
    tech_idx = tech_values.index(strategy.tech_priority)
    tech_idx_2 = tech_values.index(strategy.tech_priority_2)
    timing_values = ["always", "no_targets", "after_factories"]
    timing_idx = timing_values.index(strategy.tech_start_phase)

    return [
        strategy.factory_target / 300,                    # 0: factory target
        strategy.hw_min_pop / 50,                         # 1: hw min pop
        strategy.transport_fill_ratio,                    # 2: transport fill
        tech_idx / max(1, len(tech_values) - 1),          # 3: tech priority
        tech_idx_2 / max(1, len(tech_values) - 1),        # 4: tech priority 2
        timing_idx / (len(timing_values) - 1),            # 5: tech timing
        strategy.transport_delay / 20,                    # 6: transport delay
        (strategy.max_colonies - 2) / 8,                  # 7: max colonies [2-10]
        (strategy.research_fraction - 0.1) / 0.8,         # 8: research fraction [0.1-0.9]
    ]


def _genome_to_strategy(genome: list[float]) -> OpeningStrategy:
    """Decode a genome back to a strategy."""
    tech_values = list(TechTarget)
    timing_values = ["always", "no_targets", "after_factories"]

    factory_target = max(10, int(genome[0] * 300))
    hw_min_pop = max(2, int(genome[1] * 50))
    transport_fill = max(0.1, min(1.0, genome[2]))
    tech_idx = int(round(genome[3] * (len(tech_values) - 1)))
    tech_idx = max(0, min(len(tech_values) - 1, tech_idx))
    tech_idx_2 = int(round(genome[4] * (len(tech_values) - 1)))
    tech_idx_2 = max(0, min(len(tech_values) - 1, tech_idx_2))
    timing_idx = int(round(genome[5] * (len(timing_values) - 1)))
    timing_idx = max(0, min(len(timing_values) - 1, timing_idx))
    transport_delay = max(0, int(genome[6] * 20))
    max_colonies = max(2, min(10, int(genome[7] * 8) + 2))
    research_fraction = max(0.1, min(0.9, genome[8] * 0.8 + 0.1))

    return OpeningStrategy(
        factory_target=factory_target,
        hw_min_pop=hw_min_pop,
        transport_fill_ratio=transport_fill,
        tech_priority=tech_values[tech_idx],
        tech_priority_2=tech_values[tech_idx_2],
        tech_start_phase=timing_values[timing_idx],
        transport_delay=transport_delay,
        max_colonies=max_colonies,
        research_fraction=research_fraction,
    )


def _mutate(genome: list[float], rate: float) -> list[float]:
    """Mutate a genome with Gaussian noise."""
    result = genome.copy()
    for i in range(len(result)):
        if random.random() < rate:
            result[i] += random.gauss(0, 0.15)
            result[i] = max(0.0, min(1.0, result[i]))
    return result


def _crossover(parent1: list[float], parent2: list[float]) -> list[float]:
    """Uniform crossover."""
    child = []
    for g1, g2 in zip(parent1, parent2):
        child.append(g1 if random.random() < 0.5 else g2)
    return child


def _tournament_select(population: list[tuple[float, list[float]]],
                       size: int) -> list[float]:
    """Select a genome via tournament selection."""
    contestants = random.sample(population, min(size, len(population)))
    return max(contestants, key=lambda x: x[0])[1]


def ga_optimize(
    galaxy: GalaxyMap,
    empire_id: int,
    race_name: str,
    horizon: int = 100,
    config: GAConfig | None = None,
    fitness_key: str = "cumulative",
    seed: int | None = None,
    verbose: bool = True,
    tech_avail: TechAvailability | None = None,
    montecarlo_rolls: int = 0,
) -> list[dict]:
    """Optimize opening strategy using a genetic algorithm.

    Colony targets are selected automatically by the simulator.
    The GA evolves the policy parameters that control expansion behavior.

    Args:
        galaxy: Map to optimize on
        empire_id: Which empire to play
        race_name: Race to play
        horizon: Turns to simulate
        config: GA hyperparameters
        fitness_key: "cumulative" or "final_net"
        seed: Random seed
        verbose: Print generation stats
        tech_avail: Fixed tech availability (None = all available)
        montecarlo_rolls: If > 0, average fitness over this many random
                          tech tree rolls instead of using tech_avail

    Returns:
        Top strategies sorted by fitness (best first)
    """
    if config is None:
        config = GAConfig()
    if seed is not None:
        random.seed(seed)

    race = RACES[race_name]

    def fitness(genome: list[float]) -> float:
        strategy = _genome_to_strategy(genome)
        if montecarlo_rolls > 0:
            result = evaluate_strategy_montecarlo(
                galaxy, empire_id, race_name, strategy, horizon,
                num_rolls=montecarlo_rolls)
        else:
            result = evaluate_strategy(galaxy, empire_id, race_name, strategy,
                                       horizon, tech_avail=tech_avail)
        return result[fitness_key]

    # Initialize population with random genomes + some seeded strategies
    population: list[tuple[float, list[float]]] = []

    # Seed with known-good strategies
    seeds = [
        OpeningStrategy(factory_target=100, hw_min_pop=50,
                        transport_fill_ratio=0.5, max_colonies=6),
        OpeningStrategy(factory_target=86, hw_min_pop=2,
                        transport_fill_ratio=0.5, max_colonies=10,
                        tech_priority=TechTarget.RANGE,
                        tech_start_phase="after_factories"),
        OpeningStrategy(factory_target=100, hw_min_pop=50,
                        transport_fill_ratio=0.5, max_colonies=6,
                        tech_priority=TechTarget.ECO_RESTORE,
                        tech_priority_2=TechTarget.RANGE,
                        tech_start_phase="after_factories"),
        OpeningStrategy(factory_target=50, hw_min_pop=25,
                        transport_fill_ratio=0.5, max_colonies=8,
                        tech_priority=TechTarget.RANGE,
                        tech_start_phase="always", research_fraction=0.3),
    ]
    for s in seeds:
        g = _strategy_to_genome(s)
        f = fitness(g)
        population.append((f, g))

    # Fill rest with random genomes
    while len(population) < config.population_size:
        genome = [random.random() for _ in range(GENOME_SIZE)]
        f = fitness(genome)
        population.append((f, genome))

    population.sort(key=lambda x: x[0], reverse=True)

    best_ever = population[0]
    best_history = []

    for gen in range(config.generations):
        new_pop = []

        # Elitism: keep top N
        for i in range(config.elite_count):
            new_pop.append(population[i])

        # Breed the rest
        while len(new_pop) < config.population_size:
            # Tournament selection
            p1 = _tournament_select(population, config.tournament_size)
            p2 = _tournament_select(population, config.tournament_size)

            # Crossover
            if random.random() < config.crossover_rate:
                child = _crossover(p1, p2)
            else:
                child = p1.copy()

            # Mutation
            child = _mutate(child, config.mutation_rate)

            f = fitness(child)
            new_pop.append((f, child))

        population = sorted(new_pop, key=lambda x: x[0], reverse=True)

        if population[0][0] > best_ever[0]:
            best_ever = population[0]

        best_history.append(best_ever[0])

        if verbose and (gen + 1) % 10 == 0:
            avg = sum(f for f, _ in population) / len(population)
            print(f"Gen {gen+1:3d}: best={population[0][0]:,.0f}  avg={avg:,.0f}  "
                  f"all-time={best_ever[0]:,.0f}")

    # Evaluate top strategies and return full results
    results = []
    seen = set()
    for f, genome in population[:20]:
        strategy = _genome_to_strategy(genome)
        key = (strategy.factory_target, strategy.hw_min_pop,
               strategy.transport_fill_ratio, strategy.max_colonies,
               strategy.tech_priority, strategy.tech_priority_2,
               strategy.tech_start_phase, round(strategy.research_fraction, 2))
        if key in seen:
            continue
        seen.add(key)

        if montecarlo_rolls > 0:
            result = evaluate_strategy_montecarlo(
                galaxy, empire_id, race_name, strategy, horizon,
                num_rolls=montecarlo_rolls)
        else:
            result = evaluate_strategy(galaxy, empire_id, race_name, strategy,
                                       horizon, tech_avail=tech_avail)
        results.append(result)

    results.sort(key=lambda r: r[fitness_key], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def print_results(results: list[dict], top_n: int = 10, galaxy: GalaxyMap | None = None):
    """Print a summary of optimization results."""
    has_mc = any("mc_std" in r for r in results[:top_n])

    header = (f"{'Rank':>4} | {'Cum BC':>9} | {'Net':>8} | "
              f"{'Col':>4} | {'FacTgt':>6} | {'MaxC':>4} | "
              f"{'RF':>4} | {'Tech1':>12} | {'Tech2':>12} | {'Timing':>14}")
    if has_mc:
        header += f" | {'Std':>7} | {'Min':>8} | {'Max':>8}"
    print(header)
    print("-" * (len(header) + 5))

    for i, r in enumerate(results[:top_n]):
        s = r["strategy"]
        t2 = s.tech_priority_2.name if s.tech_priority_2 != TechTarget.NONE else "--"
        col_str = f"{r['final_colonies']:>4.1f}" if isinstance(r['final_colonies'], float) else f"{r['final_colonies']:>4}"

        line = (f"{i+1:>4} | {r['cumulative']:>9,.0f} | {r['final_net']:>8.1f} | "
                f"{col_str} | {s.factory_target:>6} | {s.max_colonies:>4} | "
                f"{s.research_fraction:>4.2f} | "
                f"{s.tech_priority.name:>12} | {t2:>12} | {s.tech_start_phase:>14}")
        if has_mc and "mc_std" in r:
            line += f" | {r['mc_std']:>7,.0f} | {r['mc_min']:>8,.0f} | {r['mc_max']:>8,.0f}"
        print(line)


# ---------------------------------------------------------------------------
# Competitive GA (multi-empire, multi-map)
# ---------------------------------------------------------------------------

def competitive_fitness(
    target_race_idx: int,
    target_strategy: OpeningStrategy,
    race_names: list[str],
    other_strategies: list[OpeningStrategy],
    galaxies: list[GalaxyMap],
    horizon: int = 150,
) -> float:
    """Evaluate a strategy for one race in competitive play across multiple maps.

    Args:
        target_race_idx: Index of the race being optimized
        target_strategy: The strategy to evaluate
        race_names: All race names in empire order
        other_strategies: Strategies for all OTHER races (len = len(race_names) - 1)
        galaxies: List of maps to average over
        horizon: Turns per simulation

    Returns:
        Average final net BC/turn for the target race across all maps.
    """
    total_net = 0.0
    for galaxy in galaxies:
        # Build race configs
        configs = []
        other_idx = 0
        for i, race in enumerate(race_names):
            if i == target_race_idx:
                configs.append((race, target_strategy, None))
            else:
                configs.append((race, other_strategies[other_idx], None))
                other_idx += 1

        _, summary = simulate_competitive(galaxy, configs, turns=horizon)

        # Find our race's result
        target_name = race_names[target_race_idx]
        for r in summary:
            if r["race"] == target_name:
                total_net += r["final_net"]
                break

    return total_net / len(galaxies)


def ga_optimize_competitive(
    target_race_idx: int,
    race_names: list[str],
    other_strategies: list[OpeningStrategy],
    num_maps: int = 5,
    map_seeds: list[int] | None = None,
    num_stars: int = 70,
    horizon: int = 150,
    config: GAConfig | None = None,
    seed: int | None = None,
    verbose: bool = True,
) -> list[dict]:
    """GA-optimize one race's strategy in competitive multi-empire play.

    Averages fitness across multiple random maps to avoid map bias.

    Args:
        target_race_idx: Which race in race_names to optimize
        race_names: All race names in empire order
        other_strategies: Fixed strategies for the other races
        num_maps: Number of maps to average over
        map_seeds: Specific seeds for maps (or auto-generate)
        num_stars: Stars per map
        horizon: Turns to simulate
        config: GA hyperparameters
        seed: Random seed for GA
        verbose: Print progress

    Returns:
        Top strategies sorted by competitive fitness.
    """
    if config is None:
        config = GAConfig(population_size=40, generations=25,
                          elite_count=6, mutation_rate=0.25)
    if seed is not None:
        random.seed(seed)

    # Generate maps
    if map_seeds is None:
        map_seeds = list(range(100, 100 + num_maps))
    galaxies = [
        generate_map(num_stars=num_stars, num_empires=len(race_names), seed=s)
        for s in map_seeds
    ]

    target_name = race_names[target_race_idx]

    def fitness(genome: list[float]) -> float:
        strategy = _genome_to_strategy(genome)
        return competitive_fitness(
            target_race_idx, strategy, race_names, other_strategies,
            galaxies, horizon)

    # Initialize population with seeds + random
    population: list[tuple[float, list[float]]] = []

    seeds_strats = [
        OpeningStrategy(factory_target=100, hw_min_pop=50,
                        transport_fill_ratio=0.5, max_colonies=10,
                        tech_priority=TechTarget.RANGE,
                        tech_start_phase="after_factories",
                        research_fraction=0.37),
        OpeningStrategy(factory_target=50, hw_min_pop=25,
                        transport_fill_ratio=0.5, max_colonies=10,
                        tech_priority=TechTarget.RANGE,
                        tech_start_phase="after_factories",
                        research_fraction=0.25),
        OpeningStrategy(factory_target=30, hw_min_pop=15,
                        transport_fill_ratio=0.5, max_colonies=10,
                        tech_priority=TechTarget.RANGE,
                        tech_start_phase="always",
                        research_fraction=0.30),
        # Aggressive early ship
        OpeningStrategy(factory_target=40, hw_min_pop=10,
                        transport_fill_ratio=0.3, max_colonies=10,
                        tech_priority=TechTarget.RANGE,
                        tech_start_phase="always",
                        research_fraction=0.20),
    ]
    for s in seeds_strats:
        g = _strategy_to_genome(s)
        f = fitness(g)
        population.append((f, g))
        if verbose:
            print(f"  Seed eval: fac={s.factory_target} -> {f:,.0f}")
            import sys; sys.stdout.flush()

    while len(population) < config.population_size:
        genome = [random.random() for _ in range(GENOME_SIZE)]
        f = fitness(genome)
        population.append((f, genome))

    population.sort(key=lambda x: x[0], reverse=True)
    best_ever = population[0]

    if verbose:
        print(f"  Init done: best={best_ever[0]:,.0f}")
        import sys; sys.stdout.flush()

    for gen in range(config.generations):
        new_pop = []
        for i in range(config.elite_count):
            new_pop.append(population[i])

        while len(new_pop) < config.population_size:
            p1 = _tournament_select(population, config.tournament_size)
            p2 = _tournament_select(population, config.tournament_size)
            if random.random() < config.crossover_rate:
                child = _crossover(p1, p2)
            else:
                child = p1.copy()
            child = _mutate(child, config.mutation_rate)
            f = fitness(child)
            new_pop.append((f, child))

        population = sorted(new_pop, key=lambda x: x[0], reverse=True)
        if population[0][0] > best_ever[0]:
            best_ever = population[0]

        if verbose and (gen + 1) % 5 == 0:
            avg = sum(f for f, _ in population) / len(population)
            s = _genome_to_strategy(best_ever[1])
            print(f"  Gen {gen+1:3d}: best={population[0][0]:,.0f}  avg={avg:,.0f}  "
                  f"all-time={best_ever[0]:,.0f}  (fac={s.factory_target})")
            import sys; sys.stdout.flush()

    # Extract top results
    results = []
    seen = set()
    for f, genome in population[:15]:
        strategy = _genome_to_strategy(genome)
        key = (strategy.factory_target, strategy.hw_min_pop,
               strategy.max_colonies, strategy.tech_priority,
               strategy.tech_priority_2, strategy.tech_start_phase,
               round(strategy.research_fraction, 2))
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "strategy": strategy,
            "cumulative": 0,
            "final_net": f,
            "final_pop": 0,
            "final_factories": 0,
            "final_colonies": 0,
            "production_at": {},
            "colony_turns": [],
            "history": None,
        })

    results.sort(key=lambda r: r["cumulative"], reverse=True)
    return results
