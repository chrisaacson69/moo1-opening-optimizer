"""Tests for single-planet economic engine against RotP formulas."""

import pytest
from moo1.constants import (
    Mineral, Environment, PlanetType, RACES,
    STARTING_POP, STARTING_FACTORIES, STARTING_HOMEWORLD_SIZE,
    MINERAL_PRODUCTION_MOD, POP_GROWTH_MIN,
)
from moo1.planet import (
    worker_productivity, effective_robot_controls, manned_factories,
    gross_production, waste_cleanup_cost, waste_generated,
    factory_build_cost, pop_growth, max_factories_for_planet,
    simulate_planet, make_homeworld, make_colony,
    TechState, SpendingAlloc, PlanetState, starting_fleet_value,
)


class TestWorkerProductivity:
    def test_base_productivity_at_level_1(self):
        tech = TechState(planetology_level=1)
        race = RACES["Human"]
        # (1*3 + 50) / 100 = 0.53
        assert abs(worker_productivity(tech, race) - 0.53) < 0.01

    def test_klackon_doubles(self):
        tech = TechState(planetology_level=1)
        human = worker_productivity(tech, RACES["Human"])
        klackon = worker_productivity(tech, RACES["Klackon"])
        assert abs(klackon - human * 2) < 0.01

    def test_productivity_scales_with_planetology(self):
        race = RACES["Human"]
        t1 = TechState(planetology_level=1)
        t10 = TechState(planetology_level=10)
        # level 1: (3+50)/100 = 0.53
        # level 10: (30+50)/100 = 0.80
        assert abs(worker_productivity(t1, race) - 0.53) < 0.01
        assert abs(worker_productivity(t10, race) - 0.80) < 0.01


class TestRobotControls:
    def test_base_rc(self):
        tech = TechState()
        assert effective_robot_controls(tech, RACES["Human"]) == 2

    def test_meklar_bonus(self):
        tech = TechState()
        assert effective_robot_controls(tech, RACES["Meklar"]) == 4

    def test_rc_with_tech(self):
        tech = TechState(robot_controls=3)
        assert effective_robot_controls(tech, RACES["Human"]) == 3
        assert effective_robot_controls(tech, RACES["Meklar"]) == 5


class TestProduction:
    def test_homeworld_starting_production(self):
        """Standard homeworld: 50 pop, 30 factories, Terran Normal."""
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Human"]

        # Worker output: 50 * 0.53 = 26.5
        # Manned factories: min(30, 50*2) = 30
        # Factory output: 30 * 1.0 = 30
        # Total: (26.5 + 30) * 1.0 (normal mineral) = 56.5
        prod = gross_production(planet, tech, race)
        assert abs(prod - 56.5) < 0.5

    def test_klackon_homeworld_production(self):
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Klackon"]

        # Worker output: 50 * 1.06 = 53.0
        # Factory output: 30
        # Total: 83.0
        prod = gross_production(planet, tech, race)
        assert abs(prod - 83.0) < 0.5

    def test_rich_planet_doubles_production(self):
        planet = make_homeworld()
        planet.mineral = Mineral.RICH
        tech = TechState()
        race = RACES["Human"]

        normal_planet = make_homeworld()
        normal_prod = gross_production(normal_planet, tech, race)
        rich_prod = gross_production(planet, tech, race)
        assert abs(rich_prod - normal_prod * 2.0) < 0.5

    def test_ultra_poor_production(self):
        planet = make_homeworld()
        planet.mineral = Mineral.ULTRA_POOR
        tech = TechState()
        race = RACES["Human"]

        normal_planet = make_homeworld()
        normal_prod = gross_production(normal_planet, tech, race)
        poor_prod = gross_production(planet, tech, race)
        assert abs(poor_prod - normal_prod * 0.33) < 1.0


class TestWaste:
    def test_starting_waste(self):
        """30 manned factories * 1.0 waste_mod = 30 waste."""
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Human"]
        assert abs(waste_generated(planet, tech, race) - 30.0) < 0.1

    def test_starting_cleanup_cost(self):
        """30 waste / 2 waste_elim = 15 BC cleanup."""
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Human"]
        cost = waste_cleanup_cost(planet, tech, race)
        assert abs(cost - 15.0) < 0.5

    def test_silicoid_no_waste(self):
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Silicoid"]
        assert waste_generated(planet, tech, race) == 0.0
        assert waste_cleanup_cost(planet, tech, race) == 0.0

    def test_waste_reduction_tech(self):
        planet = make_homeworld()
        tech = TechState(waste_mod=0.6)  # 40% reduction
        race = RACES["Human"]
        waste = waste_generated(planet, tech, race)
        assert abs(waste - 18.0) < 0.1  # 30 * 0.6

    def test_eco_restoration_tech(self):
        planet = make_homeworld()
        tech = TechState(waste_elim=5)  # Eco Restoration 5
        race = RACES["Human"]
        cost = waste_cleanup_cost(planet, tech, race)
        assert abs(cost - 6.0) < 0.5  # 30 / 5


class TestFactoryBuilding:
    def test_starting_factory_cost(self):
        tech = TechState()
        race = RACES["Human"]
        # base_cost(10) * rc(2) / 2 = 10
        assert abs(factory_build_cost(tech, race) - 10.0) < 0.01

    def test_meklar_factory_cost(self):
        tech = TechState()
        race = RACES["Meklar"]
        # Cost uses BASE tech RC (2), not effective RC (4)
        # base_cost(10) * base_rc(2) / 2 = 10 — same as everyone else
        assert abs(factory_build_cost(tech, race) - 10.0) < 0.01

    def test_improved_industrial(self):
        tech = TechState(factory_cost=6)  # Improved Industry 6
        race = RACES["Human"]
        # 6 * 2 / 2 = 6
        assert abs(factory_build_cost(tech, race) - 6.0) < 0.01

    def test_max_factories(self):
        planet = make_homeworld()  # size 100
        tech = TechState()
        race = RACES["Human"]
        # 100 * 2 = 200
        assert max_factories_for_planet(planet, tech, race) == 200

    def test_meklar_max_factories(self):
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Meklar"]
        # 100 * 4 = 400
        assert max_factories_for_planet(planet, tech, race) == 400


class TestPopGrowth:
    def test_growth_at_half_capacity(self):
        """Peak growth at pop = max_pop / 2."""
        planet = PlanetState(pop=50, max_pop=100, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        tech = TechState()
        race = RACES["Human"]
        # rate = (1 - 50/100) / 10 = 0.05
        # growth = 50 * 0.05 = 2.5
        growth = pop_growth(planet, tech, race)
        assert abs(growth - 2.5) < 0.1

    def test_growth_minimum_floor(self):
        """Even at near-full, growth is at least 0.1."""
        planet = PlanetState(pop=99, max_pop=100, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        tech = TechState()
        race = RACES["Human"]
        growth = pop_growth(planet, tech, race)
        assert growth >= POP_GROWTH_MIN

    def test_sakkra_double_growth(self):
        planet = PlanetState(pop=50, max_pop=100, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        tech = TechState()
        human_growth = pop_growth(planet, tech, RACES["Human"])
        sakkra_growth = pop_growth(planet, tech, RACES["Sakkra"])
        assert abs(sakkra_growth - human_growth * 2) < 0.1

    def test_hostile_halves_growth(self):
        normal = PlanetState(pop=25, max_pop=50, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        hostile = PlanetState(pop=25, max_pop=50, planet_type=PlanetType.TUNDRA,
                              environment=Environment.HOSTILE)
        tech = TechState()
        race = RACES["Human"]
        normal_g = pop_growth(normal, tech, race)
        hostile_g = pop_growth(hostile, tech, race)
        assert abs(hostile_g - normal_g * 0.5) < 0.1

    def test_silicoid_ignores_environment(self):
        hostile = PlanetState(pop=25, max_pop=50, planet_type=PlanetType.TUNDRA,
                              environment=Environment.HOSTILE)
        normal = PlanetState(pop=25, max_pop=50, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        tech = TechState()
        race = RACES["Silicoid"]
        # Silicoid ignores environment, but has 0.5x growth mod
        hostile_g = pop_growth(hostile, tech, race)
        normal_g = pop_growth(normal, tech, race)
        # Both should be the same (environment ignored)
        assert abs(hostile_g - normal_g) < 0.01

    def test_eco_spending_grows_pop(self):
        planet = PlanetState(pop=50, max_pop=100, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        tech = TechState()
        race = RACES["Human"]
        base_growth = pop_growth(planet, tech, race)
        eco_growth = pop_growth(planet, tech, race, eco_excess=20.0)
        # 20 BC / 20 BC per colonist = 1.0 extra
        assert abs(eco_growth - base_growth - 1.0) < 0.1

    def test_no_growth_at_cap(self):
        planet = PlanetState(pop=100, max_pop=100, planet_type=PlanetType.TERRAN,
                             environment=Environment.NORMAL)
        tech = TechState()
        race = RACES["Human"]
        assert pop_growth(planet, tech, race) == 0.0


class TestSimulation:
    def test_homeworld_30_turns_industry(self):
        """Simulate 30 turns of pure industry on a standard homeworld."""
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Human"]
        spending = SpendingAlloc(industry=0.5, ecology=0.5)

        results = simulate_planet(planet, tech, race, spending, turns=30)

        # After 30 turns, factories should have grown significantly
        assert results[-1].factories > STARTING_FACTORIES
        # Population should have grown
        assert results[-1].pop > STARTING_POP
        # Production should be increasing
        assert results[-1].production > results[0].production

    def test_fleet_maintenance_deduction(self):
        """Fleet maintenance reduces net production."""
        planet = make_homeworld()
        tech = TechState()
        race = RACES["Human"]
        spending = SpendingAlloc(industry=1.0)
        fleet_val = starting_fleet_value()

        results_with_fleet = simulate_planet(
            planet, tech, race, spending, turns=1, fleet_value=fleet_val
        )

        planet2 = make_homeworld()
        results_no_fleet = simulate_planet(
            planet2, tech, race, spending, turns=1, fleet_value=0
        )

        # Net production should be lower with fleet
        assert results_with_fleet[0].net_production < results_no_fleet[0].net_production
        # Maintenance should be ~2% of 390 BC = ~7.8 BC
        expected_maint = fleet_val * 0.02
        assert abs(results_with_fleet[0].maintenance_cost - expected_maint) < 1.0

    def test_colony_growth_from_scratch(self):
        """New colony at 2 pop, 0 factories should grow over time."""
        planet = make_colony(planet_size=50, seed_pop=2)
        tech = TechState()
        race = RACES["Human"]
        spending = SpendingAlloc(industry=0.5, ecology=0.5)

        results = simulate_planet(planet, tech, race, spending, turns=50)

        # Should have some factories and more pop after 50 turns
        assert results[-1].factories > 0
        assert results[-1].pop > 2
