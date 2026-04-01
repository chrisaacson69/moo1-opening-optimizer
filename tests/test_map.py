"""Tests for map generation against RotP probability distributions."""

import pytest
from collections import Counter
from moo1.constants import (
    StarType, PlanetType, Mineral, Environment,
    PLANET_TYPE_PROBS, STAR_DENSITY_BUFFER,
)
from moo1.map_generator import (
    generate_map, roll_star_type, roll_planet_type, roll_planet_size,
    roll_mineral, roll_environment, GalaxyMap,
)


class TestStarTypeDistribution:
    def test_distribution_roughly_matches(self):
        """Star type distribution should approximately match expected probs."""
        n = 10000
        counts = Counter(roll_star_type() for _ in range(n))

        # Expected: RED=30%, ORANGE=25%, YELLOW=15%, BLUE=15%, WHITE=10%, PURPLE=5%
        assert 0.25 < counts[StarType.RED] / n < 0.35
        assert 0.20 < counts[StarType.ORANGE] / n < 0.30
        assert 0.10 < counts[StarType.YELLOW] / n < 0.20
        assert 0.10 < counts[StarType.BLUE] / n < 0.20
        assert 0.05 < counts[StarType.WHITE] / n < 0.15
        assert 0.02 < counts[StarType.PURPLE] / n < 0.08


class TestPlanetTypeDistribution:
    def test_yellow_stars_favor_terran(self):
        """Yellow stars should produce Terran 40% of the time."""
        n = 10000
        counts = Counter(roll_planet_type(StarType.YELLOW) for _ in range(n))
        terran_pct = counts[PlanetType.TERRAN] / n
        assert 0.35 < terran_pct < 0.45

    def test_yellow_stars_no_asteroids(self):
        """Yellow stars should never produce asteroid belts."""
        n = 5000
        counts = Counter(roll_planet_type(StarType.YELLOW) for _ in range(n))
        assert counts[PlanetType.NONE] == 0

    def test_purple_stars_mostly_hostile(self):
        """Purple stars should rarely produce habitable worlds."""
        n = 5000
        counts = Counter(roll_planet_type(StarType.PURPLE) for _ in range(n))
        habitable = sum(counts[pt] for pt in [
            PlanetType.DESERT, PlanetType.STEPPE, PlanetType.ARID,
            PlanetType.OCEAN, PlanetType.JUNGLE, PlanetType.TERRAN,
        ])
        assert habitable / n < 0.10  # should be ~5%


class TestPlanetSize:
    def test_terran_size_range(self):
        """Terran planets should mostly be 85-100, occasionally larger."""
        sizes = [roll_planet_size(PlanetType.TERRAN) for _ in range(1000)]
        assert all(s >= 10 for s in sizes)  # absolute minimum
        assert all(s <= 120 for s in sizes)  # absolute maximum
        # Most should be in normal range
        in_range = sum(1 for s in sizes if 85 <= s <= 100)
        assert in_range / len(sizes) > 0.7

    def test_asteroid_size_zero(self):
        assert roll_planet_size(PlanetType.NONE) == 0

    def test_radiated_small(self):
        sizes = [roll_planet_size(PlanetType.RADIATED) for _ in range(500)]
        assert all(5 <= s <= 120 for s in sizes)
        avg = sum(sizes) / len(sizes)
        assert avg < 40  # should average around 25


class TestMineralDistribution:
    def test_normal_most_common(self):
        """Most planets should be Normal mineral."""
        n = 5000
        counts = Counter(
            roll_mineral(StarType.YELLOW, PlanetType.TERRAN) for _ in range(n)
        )
        # Terran is exempt from poor rolls and has no rich rolls
        assert counts[Mineral.NORMAL] / n > 0.95

    def test_radiated_can_be_rich(self):
        """Radiated planets should frequently be rich/ultra-rich."""
        n = 5000
        counts = Counter(
            roll_mineral(StarType.YELLOW, PlanetType.RADIATED) for _ in range(n)
        )
        rich_pct = (counts[Mineral.RICH] + counts[Mineral.ULTRA_RICH]) / n
        assert rich_pct > 0.20  # ~35% expected


class TestEnvironment:
    def test_hostile_types(self):
        assert roll_environment(PlanetType.RADIATED) == Environment.HOSTILE
        assert roll_environment(PlanetType.BARREN) == Environment.HOSTILE
        assert roll_environment(PlanetType.NONE) == Environment.NONE

    def test_normal_types_occasionally_fertile(self):
        n = 5000
        envs = [roll_environment(PlanetType.TERRAN) for _ in range(n)]
        fertile = sum(1 for e in envs if e == Environment.FERTILE)
        # ~8.33% expected
        assert 0.05 < fertile / n < 0.12


class TestMapGeneration:
    def test_generates_correct_star_count(self):
        galaxy = generate_map(num_stars=50, num_empires=4, seed=42)
        assert len(galaxy.systems) == 50

    def test_homeworlds_placed(self):
        galaxy = generate_map(num_stars=50, num_empires=4, seed=42)
        assert len(galaxy.homeworld_indices) == 4
        for idx in galaxy.homeworld_indices:
            sys = galaxy.systems[idx]
            assert sys.is_homeworld
            assert sys.planet_type == PlanetType.TERRAN
            assert sys.planet_size == 100

    def test_minimum_star_separation(self):
        """Stars should respect minimum distance buffer."""
        galaxy = generate_map(num_stars=50, num_empires=4, seed=42)
        buffer = STAR_DENSITY_BUFFER["normal"]
        violations = 0
        for i in range(len(galaxy.systems)):
            for j in range(i + 1, len(galaxy.systems)):
                d = galaxy.distance(i, j)
                if d < buffer * 0.9:  # small tolerance for forced placements
                    violations += 1
        # Allow a small number of violations from forced placements
        assert violations < len(galaxy.systems) * 0.05

    def test_homeworld_has_habitable_neighbor(self):
        """Each homeworld should have at least one habitable companion."""
        galaxy = generate_map(num_stars=50, num_empires=4, seed=42)
        for hw_idx in galaxy.homeworld_indices:
            hw = galaxy.systems[hw_idx]
            nearby = galaxy.nearest_systems(hw_idx, n=3)
            has_habitable = any(
                galaxy.systems[idx].is_habitable
                for idx, dist in nearby
                if dist <= 3.5  # companion distance + tolerance
            )
            assert has_habitable, f"Homeworld at ({hw.x:.1f}, {hw.y:.1f}) has no habitable neighbor"

    def test_reproducible_with_seed(self):
        g1 = generate_map(num_stars=30, num_empires=2, seed=123)
        g2 = generate_map(num_stars=30, num_empires=2, seed=123)
        for s1, s2 in zip(g1.systems, g2.systems):
            assert s1.x == s2.x
            assert s1.y == s2.y
            assert s1.planet_type == s2.planet_type

    def test_describe_neighborhood(self):
        """Smoke test for neighborhood description."""
        from moo1.map_generator import describe_neighborhood
        galaxy = generate_map(num_stars=50, num_empires=4, seed=42)
        desc = describe_neighborhood(galaxy, 0)
        assert "Empire 0 homeworld" in desc
        assert "TERRAN" in desc
