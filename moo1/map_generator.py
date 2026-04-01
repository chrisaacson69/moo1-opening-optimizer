"""
Galaxy map generator matching RotP's algorithm.

Star placement via rejection sampling with minimum-distance constraints.
Planet properties (type, size, mineral, environment) rolled from probability tables.
"""

import math
import random
from dataclasses import dataclass, field

from .constants import (
    StarType, PlanetType, Mineral, Environment,
    STAR_TYPE_PROBS_NORMAL, PLANET_TYPE_PROBS,
    PLANET_SIZE_RANGE, PLANET_SIZE_STEP, PLANET_SIZE_MIN, PLANET_SIZE_MAX,
    BOUNDARY_EXTENSION_CHANCE,
    HOSTILE_PLANET_TYPES, ARTIFACT_ELIGIBLE_TYPES, FERTILE_CHANCE,
    POOR_RESOURCE_PROBS, POOR_EXEMPT_TYPES,
    RICH_RESOURCE_BASE, RICH_RESOURCE_BLUE, RICH_RESOURCE_PURPLE,
    GALAXY_SIZES, STAR_DENSITY_BUFFER, EDGE_BUFFER,
    HOMEWORLD_COMPANION_DISTANCE, HOMEWORLD_COMPANION_COUNT,
    STARTING_HOMEWORLD_TYPE, STARTING_HOMEWORLD_SIZE,
    STARTING_HOMEWORLD_MINERAL, STARTING_HOMEWORLD_ENVIRONMENT,
    PLANET_HOSTILITY, STARTING_COLONIZE_HOSTILITY,
)


@dataclass
class StarSystem:
    x: float
    y: float
    star_type: StarType
    planet_type: PlanetType
    planet_size: int  # max population capacity
    mineral: Mineral
    environment: Environment
    artifacts: bool = False
    is_homeworld: bool = False
    empire_id: int = -1  # which empire's homeworld (-1 = none)

    def distance_to(self, other: "StarSystem") -> float:
        return math.sqrt((self.x - other.x) ** 2 + (self.y - other.y) ** 2)

    def colonizable_with_hostility(self, max_hostility: int) -> bool:
        if self.planet_type == PlanetType.NONE:
            return False
        return PLANET_HOSTILITY[self.planet_type] <= max_hostility

    @property
    def is_habitable(self) -> bool:
        """Colonizable with starting tech (up to Minimal)."""
        return self.colonizable_with_hostility(STARTING_COLONIZE_HOSTILITY)


@dataclass
class GalaxyMap:
    systems: list[StarSystem] = field(default_factory=list)
    homeworld_indices: list[int] = field(default_factory=list)
    width: float = 0.0
    height: float = 0.0

    def distance(self, i: int, j: int) -> float:
        return self.systems[i].distance_to(self.systems[j])

    def systems_in_range(self, from_idx: int, fuel_range: float,
                         friendly_indices: set[int] | None = None) -> list[int]:
        """Return indices of systems reachable from from_idx given fuel range.

        If friendly_indices is provided, checks range from any friendly system.
        Otherwise just checks from from_idx.
        """
        if friendly_indices is None:
            friendly_indices = {from_idx}

        reachable = []
        for i, sys in enumerate(self.systems):
            if i in friendly_indices:
                continue
            min_dist = min(self.systems[f].distance_to(sys) for f in friendly_indices)
            if min_dist <= fuel_range:
                reachable.append(i)
        return reachable

    def nearest_systems(self, from_idx: int, n: int = 5) -> list[tuple[int, float]]:
        """Return the n nearest systems to from_idx as (index, distance) pairs."""
        distances = []
        for i, sys in enumerate(self.systems):
            if i == from_idx:
                continue
            distances.append((i, self.systems[from_idx].distance_to(sys)))
        distances.sort(key=lambda x: x[1])
        return distances[:n]


# ---------------------------------------------------------------------------
# Rolling functions
# ---------------------------------------------------------------------------

def _roll_cumulative(cumulative_probs: list[float]) -> int:
    """Pick an index from a cumulative probability distribution."""
    r = random.random()
    for i, p in enumerate(cumulative_probs):
        if r < p:
            return i
    return len(cumulative_probs) - 1


def roll_star_type() -> StarType:
    return StarType(_roll_cumulative(STAR_TYPE_PROBS_NORMAL))


def roll_planet_type(star_type: StarType) -> PlanetType:
    probs = PLANET_TYPE_PROBS[star_type]
    return PlanetType(_roll_cumulative(probs))


def roll_planet_size(planet_type: PlanetType) -> int:
    if planet_type == PlanetType.NONE:
        return 0

    min_size, max_size = PLANET_SIZE_RANGE[planet_type]
    # Roll in steps of 5
    steps = (max_size - min_size) // PLANET_SIZE_STEP
    size = min_size + random.randint(0, steps) * PLANET_SIZE_STEP

    # Boundary extension: if hit min or max, 20% chance to extend by 5
    if size == min_size:
        while random.random() < BOUNDARY_EXTENSION_CHANCE and size > PLANET_SIZE_MIN:
            size -= PLANET_SIZE_STEP
    elif size == max_size:
        while random.random() < BOUNDARY_EXTENSION_CHANCE and size < PLANET_SIZE_MAX:
            size += PLANET_SIZE_STEP

    return max(PLANET_SIZE_MIN, min(PLANET_SIZE_MAX, size))


def roll_environment(planet_type: PlanetType) -> Environment:
    if planet_type == PlanetType.NONE:
        return Environment.NONE
    if planet_type in HOSTILE_PLANET_TYPES:
        return Environment.HOSTILE
    # Non-hostile: 8.33% chance of Fertile, otherwise Normal
    if random.random() < FERTILE_CHANCE:
        return Environment.FERTILE
    return Environment.NORMAL


def roll_mineral(star_type: StarType, planet_type: PlanetType) -> Mineral:
    if planet_type == PlanetType.NONE:
        return Mineral.NORMAL

    mineral = Mineral.NORMAL

    # Poor resource check (skip for exempt types and purple stars)
    if planet_type not in POOR_EXEMPT_TYPES and star_type != StarType.PURPLE:
        ultra_poor_chance, poor_chance = POOR_RESOURCE_PROBS[star_type]
        r = random.random()
        if r < ultra_poor_chance:
            return Mineral.ULTRA_POOR
        elif r < poor_chance:
            return Mineral.POOR

    # Rich resource check (only for hostile/minimal types)
    if mineral == Mineral.NORMAL:
        if star_type == StarType.BLUE:
            rich_table = RICH_RESOURCE_BLUE
        elif star_type == StarType.PURPLE:
            rich_table = RICH_RESOURCE_PURPLE
        else:
            rich_table = RICH_RESOURCE_BASE

        if planet_type in rich_table:
            ultra_rich_chance, rich_chance = rich_table[planet_type]
            r = random.random()
            if r < ultra_rich_chance:
                return Mineral.ULTRA_RICH
            elif r < rich_chance:
                return Mineral.RICH

    return mineral


def roll_artifacts(planet_type: PlanetType) -> bool:
    if planet_type in ARTIFACT_ELIGIBLE_TYPES:
        return random.random() < 0.10
    return False


def generate_star_system(x: float, y: float,
                         star_type: StarType | None = None) -> StarSystem:
    """Generate a complete star system at the given position."""
    if star_type is None:
        star_type = roll_star_type()

    planet_type = roll_planet_type(star_type)
    planet_size = roll_planet_size(planet_type)
    mineral = roll_mineral(star_type, planet_type)
    environment = roll_environment(planet_type)
    artifacts = roll_artifacts(planet_type)

    return StarSystem(
        x=x, y=y,
        star_type=star_type,
        planet_type=planet_type,
        planet_size=planet_size,
        mineral=mineral,
        environment=environment,
        artifacts=artifacts,
    )


def _make_homeworld(x: float, y: float, empire_id: int) -> StarSystem:
    """Create a homeworld system."""
    return StarSystem(
        x=x, y=y,
        star_type=StarType.YELLOW,
        planet_type=STARTING_HOMEWORLD_TYPE,
        planet_size=STARTING_HOMEWORLD_SIZE,
        mineral=STARTING_HOMEWORLD_MINERAL,
        environment=STARTING_HOMEWORLD_ENVIRONMENT,
        is_homeworld=True,
        empire_id=empire_id,
    )


# ---------------------------------------------------------------------------
# Map generation
# ---------------------------------------------------------------------------

def generate_map(
    num_stars: int = 50,
    num_empires: int = 6,
    galaxy_size: str = "small",
    star_density: str = "normal",
    seed: int | None = None,
    max_placement_attempts: int = 2000,
) -> GalaxyMap:
    """Generate a galaxy map matching RotP's algorithm.

    Args:
        num_stars: Total number of star systems (including homeworlds)
        num_empires: Number of empires (each gets a homeworld + 2 companions)
        galaxy_size: Size preset for map dimensions
        star_density: Density preset for minimum star separation
        seed: Random seed for reproducibility
        max_placement_attempts: Max retries for rejection sampling per star

    Returns:
        GalaxyMap with all systems placed and properties rolled
    """
    if seed is not None:
        random.seed(seed)

    _, size_factor = GALAXY_SIZES.get(galaxy_size, GALAXY_SIZES["small"])
    sys_buffer = STAR_DENSITY_BUFFER.get(star_density, 1.9)
    edge_buf = EDGE_BUFFER.get(galaxy_size, 1.0)

    # Map dimensions (4:3 aspect ratio)
    width = math.sqrt(4 / 3 * num_stars * size_factor) + 2 * edge_buf
    height = math.sqrt(3 / 4 * num_stars * size_factor) + 2 * edge_buf

    # Empire buffer: minimum distance between homeworlds
    empire_buffer = min(15 * sys_buffer, max(3 * sys_buffer, num_stars / (num_empires * 2)))

    systems: list[StarSystem] = []
    homeworld_indices: list[int] = []

    def _too_close(x: float, y: float, min_dist: float,
                   exclude_indices: set[int] | None = None) -> bool:
        for i, s in enumerate(systems):
            if exclude_indices and i in exclude_indices:
                continue
            if math.sqrt((s.x - x) ** 2 + (s.y - y) ** 2) < min_dist:
                return True
        return False

    def _in_bounds(x: float, y: float) -> bool:
        return edge_buf <= x <= width - edge_buf and edge_buf <= y <= height - edge_buf

    # Phase 1: Place homeworlds
    for emp_id in range(num_empires):
        placed = False
        for _ in range(max_placement_attempts):
            x = random.uniform(edge_buf, width - edge_buf)
            y = random.uniform(edge_buf, height - edge_buf)

            # Check distance to other homeworlds
            too_close = False
            for hw_idx in homeworld_indices:
                hw = systems[hw_idx]
                if math.sqrt((hw.x - x) ** 2 + (hw.y - y) ** 2) < empire_buffer:
                    too_close = True
                    break

            if not too_close:
                hw = _make_homeworld(x, y, emp_id)
                hw_idx = len(systems)
                systems.append(hw)
                homeworld_indices.append(hw_idx)
                placed = True
                break

        if not placed:
            # Relax constraints and try again
            x = random.uniform(edge_buf, width - edge_buf)
            y = random.uniform(edge_buf, height - edge_buf)
            hw = _make_homeworld(x, y, emp_id)
            hw_idx = len(systems)
            systems.append(hw)
            homeworld_indices.append(hw_idx)

    # Phase 2: Place companion stars near each homeworld
    for hw_idx in homeworld_indices:
        hw = systems[hw_idx]
        companions_placed = 0
        habitable_placed = False

        for _ in range(max_placement_attempts):
            if companions_placed >= HOMEWORLD_COMPANION_COUNT:
                break

            # Random position within companion distance of homeworld
            angle = random.uniform(0, 2 * math.pi)
            dist = random.uniform(sys_buffer, HOMEWORLD_COMPANION_DISTANCE)
            x = hw.x + dist * math.cos(angle)
            y = hw.y + dist * math.sin(angle)

            if not _in_bounds(x, y):
                continue
            if _too_close(x, y, sys_buffer):
                continue

            # Generate the companion system
            companion = generate_star_system(x, y)

            # Ensure at least one companion is habitable (non-hostile)
            if not habitable_placed and companions_placed == HOMEWORLD_COMPANION_COUNT - 1:
                # Last companion slot — force habitable if none yet
                while companion.planet_type in HOSTILE_PLANET_TYPES or companion.planet_type == PlanetType.NONE:
                    companion = generate_star_system(x, y)
                habitable_placed = True
            elif companion.planet_type not in HOSTILE_PLANET_TYPES and companion.planet_type != PlanetType.NONE:
                habitable_placed = True

            systems.append(companion)
            companions_placed += 1

    # Phase 3: Fill remaining stars
    remaining = num_stars - len(systems)
    for _ in range(remaining):
        placed = False
        for _ in range(max_placement_attempts):
            x = random.uniform(edge_buf, width - edge_buf)
            y = random.uniform(edge_buf, height - edge_buf)

            if not _too_close(x, y, sys_buffer):
                systems.append(generate_star_system(x, y))
                placed = True
                break

        if not placed:
            # Force place with relaxed constraints
            x = random.uniform(edge_buf, width - edge_buf)
            y = random.uniform(edge_buf, height - edge_buf)
            systems.append(generate_star_system(x, y))

    return GalaxyMap(
        systems=systems,
        homeworld_indices=homeworld_indices,
        width=width,
        height=height,
    )


def describe_neighborhood(galaxy: GalaxyMap, empire_id: int,
                          fuel_range: float = 3.0,
                          scout_range: float = 6.0) -> str:
    """Human-readable summary of what an empire can see/reach from their homeworld."""
    hw_idx = galaxy.homeworld_indices[empire_id]
    hw = galaxy.systems[hw_idx]

    lines = [f"Empire {empire_id} homeworld at ({hw.x:.1f}, {hw.y:.1f})"]
    lines.append(f"  {hw.planet_type.name} size {hw.planet_size} {hw.mineral.name} {hw.environment.name}")
    lines.append("")

    nearest = galaxy.nearest_systems(hw_idx, n=10)
    lines.append("Nearest systems:")
    for idx, dist in nearest:
        sys = galaxy.systems[idx]
        colonizable = "COLONIZABLE" if sys.is_habitable else f"needs tech (hostility {PLANET_HOSTILITY.get(sys.planet_type, '?')})"
        in_range = "IN RANGE" if dist <= fuel_range else f"need range {math.ceil(dist)}"
        in_scout = "scoutable" if dist <= scout_range else ""
        artifacts = " ARTIFACTS" if sys.artifacts else ""
        hw_marker = f" [Empire {sys.empire_id} HW]" if sys.is_homeworld else ""

        lines.append(
            f"  {dist:5.1f} ly: {sys.planet_type.name:8s} size {sys.planet_size:3d} "
            f"{sys.mineral.name:10s} {sys.environment.name:8s} "
            f"| {colonizable:20s} | {in_range}{hw_marker}{artifacts}"
        )
        if in_scout:
            lines[-1] += f" ({in_scout})"

    return "\n".join(lines)
