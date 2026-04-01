"""GA-optimize all 6 races in competitive play across 5 maps."""
import sys
import time
from moo1.optimizer import (
    ga_optimize_competitive, GAConfig, print_results,
    competitive_fitness,
)
from moo1.map_generator import generate_map
from moo1.empire import OpeningStrategy, TechTarget, simulate_competitive

RACES = ['Klackon', 'Silicoid', 'Meklar', 'Psilon', 'Human', 'Sakkra']
HORIZON = 150
NUM_MAPS = 5
NUM_STARS = 70
MAP_SEEDS = [42, 101, 202, 303, 404]

# Start with the single-empire-optimized strategies as initial "other" strategies
initial_strategies = {
    'Klackon': OpeningStrategy(
        factory_target=100, max_colonies=10, hw_min_pop=2,
        transport_fill_ratio=0.5,
        tech_priority=TechTarget.RANGE,
        tech_priority_2=TechTarget.ECO_RESTORE,
        tech_start_phase='after_factories',
        research_fraction=0.37,
    ),
    'Silicoid': OpeningStrategy(
        factory_target=100, max_colonies=10, hw_min_pop=2,
        transport_fill_ratio=0.5,
        tech_priority=TechTarget.RANGE,
        tech_priority_2=TechTarget.PROPULSION,
        tech_start_phase='after_factories',
        research_fraction=0.53,
    ),
    'Meklar': OpeningStrategy(
        factory_target=100, max_colonies=10, hw_min_pop=2,
        transport_fill_ratio=0.5,
        tech_priority=TechTarget.RANGE,
        tech_priority_2=TechTarget.ROBOT_CONTROLS,
        tech_start_phase='after_factories',
        research_fraction=0.40,
    ),
    'Psilon': OpeningStrategy(
        factory_target=127, max_colonies=9, hw_min_pop=2,
        transport_fill_ratio=0.5,
        tech_priority=TechTarget.RANGE,
        tech_priority_2=TechTarget.RANGE,
        tech_start_phase='after_factories',
        research_fraction=0.30,
    ),
    'Human': OpeningStrategy(
        factory_target=86, max_colonies=10, hw_min_pop=2,
        transport_fill_ratio=0.5,
        tech_priority=TechTarget.RANGE,
        tech_priority_2=TechTarget.INDUSTRY,
        tech_start_phase='after_factories',
        research_fraction=0.40,
    ),
    'Sakkra': OpeningStrategy(
        factory_target=80, max_colonies=10, hw_min_pop=2,
        transport_fill_ratio=0.5,
        tech_priority=TechTarget.RANGE,
        tech_priority_2=TechTarget.ECO_RESTORE,
        tech_start_phase='after_factories',
        research_fraction=0.45,
    ),
}

config = GAConfig(population_size=30, generations=20, elite_count=5, mutation_rate=0.3)

print("=" * 90)
print("COMPETITIVE GA: Optimizing each race against 5 others, 5 maps averaged")
print(f"Maps: {NUM_STARS} stars, {len(RACES)} empires, seeds={MAP_SEEDS}")
print(f"GA: pop={config.population_size}, gen={config.generations}")
print("=" * 90)
sys.stdout.flush()

# Describe maps
galaxies = [generate_map(num_stars=NUM_STARS, num_empires=len(RACES), seed=s)
            for s in MAP_SEEDS]
from moo1.constants import PlanetType, HOSTILE_PLANET_TYPES
for i, g in enumerate(galaxies):
    hab = sum(1 for s in g.systems
              if s.planet_type != PlanetType.NONE
              and s.planet_type not in HOSTILE_PLANET_TYPES)
    print(f"  Map {MAP_SEEDS[i]}: {hab} habitable planets")
sys.stdout.flush()

# Round 1: optimize each race with others at initial strategies
current_strategies = dict(initial_strategies)
optimized = {}

for target_idx, target_race in enumerate(RACES):
    print(f"\n{'='*70}")
    print(f"  Optimizing: {target_race} (empire {target_idx})")
    print(f"{'='*70}")
    sys.stdout.flush()

    # Build other strategies list (excluding target)
    other_strats = [current_strategies[r] for i, r in enumerate(RACES) if i != target_idx]

    t0 = time.time()
    results = ga_optimize_competitive(
        target_race_idx=target_idx,
        race_names=RACES,
        other_strategies=other_strats,
        num_maps=NUM_MAPS,
        map_seeds=MAP_SEEDS,
        num_stars=NUM_STARS,
        horizon=HORIZON,
        config=config,
        seed=42,
        verbose=True,
    )
    elapsed = time.time() - t0

    best = results[0]
    s = best['strategy']
    t1 = s.tech_priority.name
    t2 = s.tech_priority_2.name if s.tech_priority_2 != TechTarget.NONE else '--'

    print(f"\n  Best: {best['final_net']:,.0f} avg net BC/turn  ({elapsed:.0f}s)")
    print(f"    fac={s.factory_target} maxC={s.max_colonies} rf={s.research_fraction:.2f} "
          f"tech={t1}+{t2} timing={s.tech_start_phase}")

    optimized[target_race] = s
    current_strategies[target_race] = s  # update for subsequent races
    sys.stdout.flush()

# Final competitive run with all optimized strategies on each map
print("\n\n")
print("=" * 90)
print("FINAL RESULTS: All races using competitively-optimized strategies")
print("=" * 90)

# Run on each map and collect per-race results
from collections import defaultdict
race_cums = defaultdict(list)
race_cols = defaultdict(list)
race_nets = defaultdict(list)

for seed_idx, galaxy in enumerate(galaxies):
    configs = [(race, optimized[race], None) for race in RACES]
    _, summary = simulate_competitive(galaxy, configs, turns=HORIZON)

    for r in summary:
        race_cums[r['race']].append(r['cumulative'])
        race_cols[r['race']].append(r['final_colonies'])
        race_nets[r['race']].append(r['final_net'])

# Print averaged results — rank by final net (economy at turn 150)
print(f"\n{'Rank':>4} {'Race':>10} | {'Avg Net':>7} | {'Avg Cum':>9} | {'Avg Col':>7} | "
      f"{'FacTgt':>6} | {'MaxC':>4} | {'RF':>4} | {'Tech':>20} | {'Timing':>14}")
print("-" * 115)

ranked = []
for race in RACES:
    avg_cum = sum(race_cums[race]) / len(race_cums[race])
    avg_net = sum(race_nets[race]) / len(race_nets[race])
    avg_col = sum(race_cols[race]) / len(race_cols[race])
    ranked.append((race, avg_cum, avg_net, avg_col))
ranked.sort(key=lambda x: x[2], reverse=True)  # sort by avg_net

for i, (race, avg_cum, avg_net, avg_col) in enumerate(ranked):
    s = optimized[race]
    t1 = s.tech_priority.name
    t2 = s.tech_priority_2.name if s.tech_priority_2 != TechTarget.NONE else '--'
    tech_str = f"{t1}+{t2}"
    print(f"{i+1:>4} {race:>10} | {avg_net:>7.0f} | {avg_cum:>9,.0f} | {avg_col:>7.1f} | "
          f"{s.factory_target:>6} | {s.max_colonies:>4} | {s.research_fraction:>4.2f} | "
          f"{tech_str:>20} | {s.tech_start_phase:>14}")

# Compare old vs new strategies
print("\n\n")
print("=" * 90)
print("STRATEGY COMPARISON: Single-empire vs Competitive-optimized")
print("=" * 90)
print(f"\n{'Race':>10} | {'Old Fac':>7} | {'New Fac':>7} | {'Old RF':>6} | {'New RF':>6} | "
      f"{'Old Tech':>20} | {'New Tech':>20}")
print("-" * 105)

for race in RACES:
    old = initial_strategies[race]
    new = optimized[race]
    ot1 = old.tech_priority.name
    ot2 = old.tech_priority_2.name if old.tech_priority_2 != TechTarget.NONE else '--'
    nt1 = new.tech_priority.name
    nt2 = new.tech_priority_2.name if new.tech_priority_2 != TechTarget.NONE else '--'
    print(f"{race:>10} | {old.factory_target:>7} | {new.factory_target:>7} | "
          f"{old.research_fraction:>6.2f} | {new.research_fraction:>6.2f} | "
          f"{ot1}+{ot2:>13} | {nt1}+{nt2:>13}")

# Per-map detail
print("\n\nPer-map colony counts:")
print(f"{'Race':>10}", end="")
for s in MAP_SEEDS:
    print(f" | Map{s:>4}", end="")
print(" | Avg")
print("-" * (12 + 10 * len(MAP_SEEDS) + 6))

for race in RACES:
    print(f"{race:>10}", end="")
    for c in race_cols[race]:
        print(f" | {c:>6}", end="")
    avg = sum(race_cols[race]) / len(race_cols[race])
    print(f" | {avg:>3.1f}")

sys.stdout.flush()
