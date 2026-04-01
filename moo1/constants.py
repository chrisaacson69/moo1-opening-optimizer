"""
MOO1 game constants extracted from RotP (Remnants of the Precursors) source code.
https://github.com/rayfowler/rotp-public

All formulas and probability tables validated against the Java source.
"""

from enum import IntEnum, Enum
from dataclasses import dataclass, field
import random as _random


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class StarType(IntEnum):
    RED = 0
    ORANGE = 1
    YELLOW = 2
    BLUE = 3
    WHITE = 4
    PURPLE = 5


class PlanetType(IntEnum):
    NONE = 0        # asteroid belt
    RADIATED = 1
    TOXIC = 2
    INFERNO = 3
    DEAD = 4
    TUNDRA = 5
    BARREN = 6
    MINIMAL = 7
    DESERT = 8
    STEPPE = 9
    ARID = 10
    OCEAN = 11
    JUNGLE = 12
    TERRAN = 13


class Mineral(IntEnum):
    ULTRA_POOR = 1
    POOR = 2
    NORMAL = 3
    RICH = 4
    ULTRA_RICH = 5


class Environment(IntEnum):
    NONE = -1
    HOSTILE = 0
    NORMAL = 1
    FERTILE = 2
    GAIA = 3


class TechCategory(IntEnum):
    COMPUTER = 0
    CONSTRUCTION = 1
    FORCE_FIELD = 2
    PLANETOLOGY = 3
    PROPULSION = 4
    WEAPON = 5


# ---------------------------------------------------------------------------
# Planet type properties
# ---------------------------------------------------------------------------

# Hostility level per planet type (lower = easier to colonize)
PLANET_HOSTILITY = {
    PlanetType.TERRAN: 0,
    PlanetType.JUNGLE: 1,
    PlanetType.OCEAN: 2,
    PlanetType.ARID: 3,
    PlanetType.STEPPE: 4,
    PlanetType.DESERT: 5,
    PlanetType.MINIMAL: 6,
    PlanetType.BARREN: 7,
    PlanetType.TUNDRA: 8,
    PlanetType.DEAD: 9,
    PlanetType.INFERNO: 10,
    PlanetType.TOXIC: 11,
    PlanetType.RADIATED: 12,
    PlanetType.NONE: 99,
}

# Min/max planet size by type (population capacity, in steps of 5)
PLANET_SIZE_RANGE = {
    PlanetType.NONE:     (0, 0),
    PlanetType.RADIATED: (10, 40),
    PlanetType.TOXIC:    (10, 40),
    PlanetType.INFERNO:  (10, 40),
    PlanetType.DEAD:     (20, 50),
    PlanetType.TUNDRA:   (20, 50),
    PlanetType.BARREN:   (30, 55),
    PlanetType.MINIMAL:  (30, 50),
    PlanetType.DESERT:   (35, 55),
    PlanetType.STEPPE:   (45, 60),
    PlanetType.ARID:     (55, 70),
    PlanetType.OCEAN:    (65, 80),
    PlanetType.JUNGLE:   (75, 90),
    PlanetType.TERRAN:   (85, 100),
}

# Environment assigned by planet type
# Hostile types: Radiated, Toxic, Inferno, Dead, Tundra, Barren
# Normal types: Desert, Steppe, Arid, Ocean, Jungle, Terran (8.33% chance Fertile)
HOSTILE_PLANET_TYPES = {
    PlanetType.RADIATED, PlanetType.TOXIC, PlanetType.INFERNO,
    PlanetType.DEAD, PlanetType.TUNDRA, PlanetType.BARREN,
}

# Planets that can roll artifacts (10% chance)
ARTIFACT_ELIGIBLE_TYPES = {
    PlanetType.STEPPE, PlanetType.ARID, PlanetType.OCEAN,
    PlanetType.JUNGLE, PlanetType.TERRAN,
}

# Fertile chance for non-hostile planets
FERTILE_CHANCE = 1 / 12  # 8.33%

# Boundary extension: 20% chance to extend size by 5 if rolled min or max
BOUNDARY_EXTENSION_CHANCE = 0.20
PLANET_SIZE_STEP = 5
PLANET_SIZE_MIN = 10
PLANET_SIZE_MAX = 120


# ---------------------------------------------------------------------------
# Mineral richness
# ---------------------------------------------------------------------------

MINERAL_PRODUCTION_MOD = {
    Mineral.ULTRA_POOR: 0.33,
    Mineral.POOR: 0.50,
    Mineral.NORMAL: 1.00,
    Mineral.RICH: 2.00,
    Mineral.ULTRA_RICH: 3.00,
}

# Environment growth modifiers
ENVIRONMENT_GROWTH_MOD = {
    Environment.HOSTILE: 0.5,
    Environment.NORMAL: 1.0,
    Environment.FERTILE: 1.5,
    Environment.GAIA: 2.0,
}


# ---------------------------------------------------------------------------
# Star type probabilities (cumulative)
# ---------------------------------------------------------------------------

# Probability of each star type in a normal-age galaxy
STAR_TYPE_PROBS_NORMAL = [0.30, 0.55, 0.70, 0.85, 0.95, 1.00]
STAR_TYPE_PROBS_YOUNG = [0.20, 0.40, 0.55, 0.85, 0.95, 1.00]
STAR_TYPE_PROBS_OLD = [0.50, 0.65, 0.75, 0.80, 0.85, 1.00]

# Planet type distribution by star type (cumulative probabilities)
# Columns: NONE, RADIATED, TOXIC, INFERNO, DEAD, TUNDRA, BARREN, MINIMAL,
#          DESERT, STEPPE, ARID, OCEAN, JUNGLE, TERRAN
PLANET_TYPE_PROBS = {
    StarType.RED:    [.05, .10, .15, .20, .25, .30, .35, .40, .50, .60, .75, .85, .95, 1.00],
    StarType.ORANGE: [.05, .10, .15, .20, .25, .30, .35, .40, .45, .55, .65, .75, .85, 1.00],
    StarType.YELLOW: [.00, .00, .00, .05, .05, .10, .15, .20, .25, .30, .40, .50, .60, 1.00],
    StarType.BLUE:   [.15, .25, .35, .45, .55, .65, .75, .85, .90, .95, 1.0, 1.0, 1.0, 1.00],
    StarType.WHITE:  [.10, .15, .25, .35, .45, .55, .65, .75, .85, .90, .95, 1.0, 1.0, 1.00],
    StarType.PURPLE: [.20, .45, .60, .75, .85, .90, .95, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.00],
}

# Mineral richness probabilities by star type
# Poor resource check (ultra-poor chance, poor chance) — some types exempt
POOR_RESOURCE_PROBS = {
    # (ultra_poor_chance, poor_chance) — applied only to eligible planet types
    StarType.RED:    (0.06, 0.20),
    StarType.ORANGE: (0.135, 0.30),
    StarType.YELLOW: (0.025, 0.10),
    StarType.BLUE:   (0.025, 0.10),
    StarType.WHITE:  (0.025, 0.10),
    # Purple stars can never be poor
    StarType.PURPLE: (0.0, 0.0),
}

# Planet types that skip the poor resource check entirely
POOR_EXEMPT_TYPES = {
    PlanetType.RADIATED, PlanetType.TOXIC, PlanetType.INFERNO,
    PlanetType.DEAD, PlanetType.TUNDRA, PlanetType.BARREN,
    PlanetType.JUNGLE, PlanetType.TERRAN,
}

# Rich resource probabilities by planet type index (0=Radiated through 6=Minimal)
# For each hostile type: (ultra_rich_chance, rich_chance)
# Applied only to non-normal planet types (Desert+ never roll rich in base stars)
RICH_RESOURCE_BASE = {
    # planet_type: (ultra_rich_pct, rich_pct) for RED/WHITE/YELLOW/ORANGE stars
    PlanetType.RADIATED: (0.2625, 0.35),
    PlanetType.TOXIC:    (0.225, 0.30),
    PlanetType.INFERNO:  (0.1875, 0.25),
    PlanetType.DEAD:     (0.15, 0.20),
    PlanetType.TUNDRA:   (0.1125, 0.15),
    PlanetType.BARREN:   (0.075, 0.10),
    PlanetType.MINIMAL:  (0.0375, 0.05),
}

# Blue stars have ~30% higher rich probabilities and extend to more types
RICH_RESOURCE_BLUE = {
    PlanetType.RADIATED: (0.2925, 0.45),
    PlanetType.TOXIC:    (0.26, 0.40),
    PlanetType.INFERNO:  (0.2275, 0.35),
    PlanetType.DEAD:     (0.195, 0.30),
    PlanetType.TUNDRA:   (0.1625, 0.25),
    PlanetType.BARREN:   (0.13, 0.20),
    PlanetType.MINIMAL:  (0.0975, 0.15),
    PlanetType.DESERT:   (0.065, 0.10),
    PlanetType.STEPPE:   (0.0325, 0.05),
}

RICH_RESOURCE_PURPLE = {
    PlanetType.RADIATED: (0.30, 0.60),
    PlanetType.TOXIC:    (0.275, 0.55),
    PlanetType.INFERNO:  (0.25, 0.50),
    PlanetType.DEAD:     (0.225, 0.45),
    PlanetType.TUNDRA:   (0.20, 0.40),
    PlanetType.BARREN:   (0.175, 0.35),
    PlanetType.MINIMAL:  (0.15, 0.30),
}


# ---------------------------------------------------------------------------
# Map generation parameters
# ---------------------------------------------------------------------------

# Galaxy size presets: (num_stars, size_factor)
GALAXY_SIZES = {
    "tiny":    (33, 10),
    "small":   (50, 15),
    "medium":  (100, 19),
    "large":   (225, 21),
    "huge":    (500, 23),
}

# Minimum distance between stars by density setting
STAR_DENSITY_BUFFER = {
    "lowest":  2.5,
    "lower":   2.3,
    "low":     2.1,
    "normal":  1.9,
    "high":    1.7,
    "higher":  1.5,
    "highest": 1.3,
}

# Homeworld companion stars
HOMEWORLD_COMPANION_DISTANCE = 3.0  # max ly from homeworld
HOMEWORLD_COMPANION_COUNT = 2

# Edge buffer by galaxy size
EDGE_BUFFER = {
    "tiny": 1.0, "small": 1.0,
    "medium": 2.0, "large": 2.0,
    "huge": 3.0,
}


# ---------------------------------------------------------------------------
# Starting conditions
# ---------------------------------------------------------------------------

STARTING_POP = 50
STARTING_FACTORIES = 30
STARTING_HOMEWORLD_TYPE = PlanetType.TERRAN
STARTING_HOMEWORLD_SIZE = 100
STARTING_HOMEWORLD_MINERAL = Mineral.NORMAL
STARTING_HOMEWORLD_ENVIRONMENT = Environment.NORMAL

# Starting fleet
STARTING_SCOUTS = 2
STARTING_COLONY_SHIPS = 1
SCOUT_COST = 10
COLONY_SHIP_BASE_COST = 570  # Large hull (200) + colony module (350) + engines/armor

# Starting tech
STARTING_WARP = 1
STARTING_FUEL_RANGE = 3
STARTING_SCOUT_RANGE = 6  # fuel_range + reserve_fuel(3)
STARTING_ROBOT_CONTROLS = 2
STARTING_FACTORY_COST = 10
STARTING_WASTE_MOD = 1.0  # full waste
STARTING_WASTE_ELIM = 2   # clean 2 waste per BC
STARTING_COLONIZE_HOSTILITY = 6  # can colonize up to Minimal
STARTING_PLANETOLOGY_LEVEL = 1


# ---------------------------------------------------------------------------
# Economic formulas — constants
# ---------------------------------------------------------------------------

# Worker productivity: (planetology_level * 3 + 50) / 100 * race.worker_prod_mod
WORKER_PROD_BASE_NUMERATOR_ADD = 50
WORKER_PROD_LEVEL_MULTIPLIER = 3
WORKER_PROD_DENOMINATOR = 100

# Factory output: 1 BC per manned factory (before mineral modifier)
FACTORY_OUTPUT = 1.0

# Factory cost: base_factory_cost * robot_controls / 2
# base_factory_cost starts at 10, reduced by Improved Industrial tech
BASE_FACTORY_COST = 10

# Population growth (logistic)
POP_GROWTH_DIVISOR = 10  # base_rate = (1 - pop/max_pop) / 10
POP_GROWTH_MIN = 0.1     # minimum 0.1 pop/turn

# Colonist cost via eco spending
COLONIST_COST = 20  # 20 BC per colonist grown via excess eco

# Fleet maintenance: 2% of total fleet build cost per turn
FLEET_MAINTENANCE_PCT = 0.02

# Missile base maintenance: 2% of base cost per turn
MISSILE_BASE_MAINTENANCE_PCT = 0.02

# Reserve transfer penalty: 50% loss (except Rich planets break even)
RESERVE_TRANSFER_PENALTY = 0.50


# ---------------------------------------------------------------------------
# Tech tiers
# ---------------------------------------------------------------------------

@dataclass
class TechTier:
    level: int
    value: float  # the game-mechanical value (range, RC count, cost, etc.)


# Propulsion — Fuel Range (parsecs from friendly colony)
FUEL_RANGE_TIERS = [
    TechTier(1, 3),    # starting (free)
    TechTier(3, 4),    # Hydrogen Fuel Cells
    TechTier(5, 5),    # Deuterium Fuel Cells
    TechTier(9, 6),    # Irridium Fuel Cells
    TechTier(14, 7),   # Dotomite Crystals
    TechTier(19, 8),   # Uridium Fuel Cells
    TechTier(23, 9),   # Reajax Fuel Cells
    TechTier(29, 10),  # Trilithium Crystals
    TechTier(41, 999), # Thorium Cells (unlimited)
]

# Propulsion — Warp Engines (parsecs per turn)
WARP_TIERS = [
    TechTier(1, 1),    # Nuclear Drive (starting)
    TechTier(6, 2),    # Sub-Light Drive
    TechTier(12, 3),   # Warp 3
    TechTier(18, 4),   # Fusion Drive
    TechTier(24, 5),   # Impulse Drive
    TechTier(30, 6),   # Ion Drive
    TechTier(36, 7),   # Antimatter Drive
    TechTier(42, 8),   # Interphased Drive
    TechTier(48, 9),   # Hyper Drive
]

# Planetology — Colonization (max hostility colonizable)
COLONIZATION_TIERS = [
    TechTier(1, 6),    # Colony Base (starting) — up to Minimal
    TechTier(3, 7),    # Controlled Barren
    TechTier(6, 8),    # Controlled Tundra
    TechTier(9, 9),    # Controlled Dead
    TechTier(12, 10),  # Controlled Inferno
    TechTier(15, 11),  # Controlled Toxic
    TechTier(18, 12),  # Controlled Radiated
]

# Colony ship module cost by colonization tier
COLONY_MODULE_COST = [
    350,  # seq 0: Colony Base
    375,  # seq 1: Controlled Barren
    400,  # seq 2: Controlled Tundra
    425,  # seq 3: Controlled Dead
    450,  # seq 4: Controlled Inferno
    475,  # seq 5: Controlled Toxic
    500,  # seq 6: Controlled Radiated
]

# Computers — Robot Controls (factories per colonist)
ROBOT_CONTROLS_TIERS = [
    TechTier(0, 2),    # starting (RC II)
    TechTier(8, 3),    # RC III
    TechTier(18, 4),   # RC IV
    TechTier(28, 5),   # RC V
    TechTier(38, 6),   # RC VI
    TechTier(48, 7),   # RC VII
]

# Construction — Improved Industrial (base factory cost reduction)
IMPROVED_INDUSTRIAL_TIERS = [
    TechTier(0, 10),   # starting (no tech)
    TechTier(3, 9),    # Improved Industry 9
    TechTier(8, 8),    # Improved Industry 8
    TechTier(13, 7),   # Improved Industry 7
    TechTier(18, 6),   # Improved Industry 6
    TechTier(23, 5),   # Improved Industry 5
    TechTier(28, 4),   # Improved Industry 4
    TechTier(33, 3),   # Improved Industry 3
    TechTier(38, 2),   # Improved Industry 2
]

# Construction — Industrial Waste Reduction (waste_mod multiplier)
WASTE_REDUCTION_TIERS = [
    TechTier(0, 1.0),  # starting (full waste)
    TechTier(5, 0.8),  # Waste Reduction 80%
    TechTier(15, 0.6), # Waste Reduction 60%
    TechTier(25, 0.4), # Waste Reduction 40%
    TechTier(35, 0.2), # Waste Reduction 20%
    TechTier(45, 0.0), # Waste Elimination
]

# Planetology — Eco Restoration (waste cleaned per BC)
ECO_RESTORATION_TIERS = [
    TechTier(1, 2),    # starting (free)
    TechTier(5, 3),    # Eco Restoration 3
    TechTier(13, 5),   # Eco Restoration 5
    TechTier(24, 10),  # Eco Restoration 10
    TechTier(34, 20),  # Eco Restoration 20
]

# Planetology — Terraforming (bonus to max population)
TERRAFORMING_TIERS = [
    TechTier(2, 10),
    TechTier(8, 20),
    TechTier(14, 30),
    TechTier(20, 40),
    TechTier(26, 50),
    TechTier(32, 60),
    TechTier(38, 80),
    TechTier(44, 100),
    TechTier(50, 120),
]

# Terraforming cost per million pop
TERRAFORM_COST_PER_MILLION = [5, 5, 4, 4, 3, 3, 2, 2, 2]


# ---------------------------------------------------------------------------
# Research
# ---------------------------------------------------------------------------

BASE_RESEARCH_MOD = 30.0  # base cost multiplier
# Research cost for a tech = BASE_RESEARCH_MOD * level^2 * racial_mod
# Research interest bonus: 25% of min(total_rp/6, category_rp)
RESEARCH_INTEREST = 0.25

# Tech discovery: each tech has discoveryPct chance per quintile
# 50% for most races, 75% for Psilon
DEFAULT_DISCOVERY_PCT = 0.50
PSILON_DISCOVERY_PCT = 0.75

# Transport speed = max(1, warp_speed - 1)
TRANSPORT_SPEED_PENALTY = 1


# ---------------------------------------------------------------------------
# Race data
# ---------------------------------------------------------------------------

@dataclass
class RaceData:
    name: str
    worker_prod_mod: float = 1.0
    robot_controls_adj: int = 0
    ignores_refit: bool = False
    growth_rate_mod: float = 1.0
    ignores_environment: bool = False
    # Research cost multipliers per category (lower = cheaper)
    # Order: Computer, Construction, ForceField, Planetology, Propulsion, Weapon
    tech_cost_mods: tuple = (1.0, 1.0, 1.0, 1.0, 1.0, 1.0)
    research_bonus: float = 1.0  # multiplier on research points generated
    tech_discovery_pct: float = DEFAULT_DISCOVERY_PCT
    # Tech tier keys excluded from the race's tree (e.g., Silicoids skip
    # colonization, eco_restoration, waste_reduction because they ignore
    # planet environment).  Excluded techs are removed from quintile rolls,
    # improving odds on remaining techs.
    excluded_tier_keys: tuple = ()


RACES = {
    "Human": RaceData(
        name="Human",
        tech_cost_mods=(1.00, 1.00, 0.60, 0.80, 0.80, 1.00),
    ),
    "Klackon": RaceData(
        name="Klackon",
        worker_prod_mod=2.0,
        tech_cost_mods=(1.00, 0.60, 1.00, 1.00, 1.25, 1.00),
    ),
    "Sakkra": RaceData(
        name="Sakkra",
        growth_rate_mod=2.0,
        tech_cost_mods=(1.00, 1.00, 1.00, 0.60, 1.00, 1.00),
    ),
    "Meklar": RaceData(
        name="Meklar",
        robot_controls_adj=2,
        ignores_refit=True,
        tech_cost_mods=(0.60, 1.00, 1.00, 1.25, 1.00, 1.00),
    ),
    "Silicoid": RaceData(
        name="Silicoid",
        growth_rate_mod=0.5,
        ignores_environment=True,
        tech_cost_mods=(0.80, 1.25, 1.25, 1.25, 1.25, 1.25),
        excluded_tier_keys=("colonization", "eco_restoration", "waste_reduction"),
    ),
    "Psilon": RaceData(
        name="Psilon",
        tech_cost_mods=(0.80, 0.80, 0.80, 0.80, 0.80, 0.80),
        research_bonus=1.5,
        tech_discovery_pct=PSILON_DISCOVERY_PCT,
    ),
    "Alkari": RaceData(
        name="Alkari",
        tech_cost_mods=(1.00, 1.00, 1.25, 1.00, 0.60, 1.00),
    ),
    "Bulrathi": RaceData(
        name="Bulrathi",
        tech_cost_mods=(1.25, 0.80, 1.00, 1.00, 1.00, 0.80),
    ),
    "Darlok": RaceData(
        name="Darlok",
        tech_cost_mods=(0.80, 1.00, 1.00, 1.00, 1.00, 1.00),
    ),
    "Mrrshan": RaceData(
        name="Mrrshan",
        tech_cost_mods=(1.00, 1.25, 1.00, 1.00, 1.00, 0.60),
    ),
}


# ---------------------------------------------------------------------------
# Tech tree quintile structure
# ---------------------------------------------------------------------------
# quintile = (level + 4) // 5
# Quintile 1: levels 1-5, Q2: 6-10, Q3: 11-15, Q4: 16-20, ...
#
# For each (category, quintile), we list:
#   - modeled tiers: list of (tier_list_key, tier_index) for techs we simulate
#   - non_modeled_count: how many other techs share this quintile
#
# Tier list keys map to our tier arrays:
#   "fuel_range", "warp", "colonization", "robot_controls",
#   "improved_industrial", "waste_reduction", "eco_restoration", "terraforming"

@dataclass
class QuintileData:
    modeled_tiers: list  # [(tier_list_key, tier_index), ...]
    non_modeled_count: int = 0


# Derived from techs.txt — every non-free tech mapped to quintile.
# Only quintiles containing at least one modeled tech OR relevant for rolling.

QUINTILE_STRUCTURE = {
    # --- PROPULSION (cat 4) ---
    TechCategory.PROPULSION: {
        1: QuintileData([("fuel_range", 1), ("fuel_range", 2)], 0),
        # Q1: Range4(L3), Range5(L5) — both range, GUARANTEED range tech
        2: QuintileData([("warp", 1), ("fuel_range", 3)], 1),
        # Q2: Warp2(L6), Range6(L9), InertialStab(L10)
        3: QuintileData([("warp", 2), ("fuel_range", 4)], 0),
        # Q3: Warp3(L12), Range7(L14)
        4: QuintileData([("warp", 3), ("fuel_range", 5)], 2),
        # Q4: EnergyPulsar(L16), Warp4(L18), Range8(L19), WarpDissipator(L20)
        5: QuintileData([("fuel_range", 6), ("warp", 4)], 0),
        # Q5: Range9(L23), Warp5(L24)
        6: QuintileData([("fuel_range", 7), ("warp", 5)], 1),
        # Q6: Stargate(L27), Range10(L29), Warp6(L30)
        7: QuintileData([], 1),
        # Q7: HighEnergyFocus(L34) — no modeled techs
        8: QuintileData([("warp", 6)], 2),
        # Q8: Warp7(L36), Teleporter(L38), IonicPulsar(L40)
        9: QuintileData([("fuel_range", 8), ("warp", 7)], 2),
        # Q9: Unlimited(L41), Warp8(L42), SubspaceInterdictor(L43), CombatTransporter(L45)
        10: QuintileData([("warp", 8)], 2),
        # Q10: InertialNullifier(L46), Warp9(L48), Displacement(L50)
    },

    # --- COMPUTER (cat 0) ---
    TechCategory.COMPUTER: {
        1: QuintileData([], 3),
        # Q1: ECM1(L2), Scanner1(L4), BC2(L5)
        2: QuintileData([("robot_controls", 1)], 2),
        # Q2: ECM2(L7), RC3(L8), BC3(L10)
        3: QuintileData([], 3),
        # Q3: ECM3(L12), Scanner2(L13), BC4(L15)
        4: QuintileData([("robot_controls", 2)], 2),
        # Q4: ECM4(L17), RC4(L18), BC5(L20)
        5: QuintileData([], 3),
        # Q5: ECM5(L22), Scanner3(L23), BC6(L25)
        6: QuintileData([("robot_controls", 3)], 2),
        # Q6: ECM6(L27), RC5(L28), BC7(L30)
        7: QuintileData([], 3),
        # Q7: ECM7(L32), HyperspaceComm(L34), BC8(L35)
        8: QuintileData([("robot_controls", 4)], 2),
        # Q8: ECM8(L37), RC6(L38), BC9(L40)
        9: QuintileData([], 2),
        # Q9: ECM9(L42), BC10(L45)
        10: QuintileData([("robot_controls", 5)], 4),
        # Q10: OracleInterface(L46), ECM10(L47), RC7(L48), TechNullifier(L49), BC11(L50)
    },

    # --- CONSTRUCTION (cat 1) ---
    TechCategory.CONSTRUCTION: {
        1: QuintileData([("improved_industrial", 1), ("waste_reduction", 1)], 0),
        # Q1: Ind9(L3), WR80(L5)
        2: QuintileData([("improved_industrial", 2)], 1),
        # Q2: Ind8(L8), Duralloy(L10)
        3: QuintileData([("improved_industrial", 3), ("waste_reduction", 2)], 2),
        # Q3: BattleSuit(L11), Ind7(L13), AutoRepair(L14), WR60(L15)
        4: QuintileData([("improved_industrial", 4)], 1),
        # Q4: Zortrium(L17), Ind6(L18)
        5: QuintileData([("improved_industrial", 5), ("waste_reduction", 3)], 1),
        # Q5: Ind5(L23), ArmoredExo(L24), WR40(L25)
        6: QuintileData([("improved_industrial", 6)], 1),
        # Q6: Andrium(L26), Ind4(L28)
        7: QuintileData([("improved_industrial", 7), ("waste_reduction", 4)], 1),
        # Q7: Ind3(L33), Tritanium(L34), WR20(L35)
        8: QuintileData([("improved_industrial", 8)], 2),
        # Q8: AutoRepair2(L36), Ind2(L38), PoweredArmor(L40)
        9: QuintileData([("waste_reduction", 5)], 1),
        # Q9: Adamantium(L42), WRElim(L45)
        10: QuintileData([], 1),
        # Q10: Neutronium(L50)
    },

    # --- PLANETOLOGY (cat 3) ---
    TechCategory.PLANETOLOGY: {
        1: QuintileData([("terraforming", 0), ("colonization", 1), ("eco_restoration", 1)], 0),
        # Q1: TF+10(L2), Barren(L3), ER3(L5)
        2: QuintileData([("colonization", 2), ("terraforming", 1), ("colonization", 3)], 1),
        # Q2: Tundra(L6), TF+20(L8), Dead(L9), DeathSpores(L10)
        3: QuintileData([("colonization", 4), ("eco_restoration", 2), ("terraforming", 2), ("colonization", 5)], 0),
        # Q3: Inferno(L12), ER5(L13), TF+30(L14), Toxic(L15)
        4: QuintileData([("colonization", 6), ("terraforming", 3)], 2),
        # Q4: SoilEnrichment(L16), BiotoxinAntidote(L17), Radiated(L18), TF+40(L20)
        5: QuintileData([("eco_restoration", 3)], 2),
        # Q5: Cloning(L21), AtmoTerraform(L22), ER10(L24)
        6: QuintileData([("terraforming", 4)], 2),
        # Q6: TF+50(L26), DoomVirus(L27), AdvSoilEnrichment(L30)
        7: QuintileData([("terraforming", 5), ("eco_restoration", 4)], 0),
        # Q7: TF+60(L32), ER20(L34)
        8: QuintileData([("terraforming", 6)], 2),
        # Q8: UniversalAntidote(L36), TF+80(L38), BioTerminator(L40)
        9: QuintileData([("terraforming", 7)], 1),
        # Q9: AdvCloning(L42), TF+100(L44)
        10: QuintileData([("terraforming", 8)], 0),
        # Q10: TF+120(L50) — alone, GUARANTEED
    },
}


@dataclass
class TechAvailability:
    """Which tech tiers are available in a randomly rolled tech tree.

    Maps tier_list_key -> set of available tier indices.
    Tier index 0 is always the free starting tech (always available).
    """
    available: dict  # {tier_list_key: set[int]}

    def is_available(self, tier_list_key: str, tier_index: int) -> bool:
        """Check if a specific tech tier was rolled as available."""
        if tier_index == 0:
            return True  # starting/free techs always available
        if tier_list_key not in self.available:
            return True  # tier list not tracked = assume available
        return tier_index in self.available[tier_list_key]

    def next_available_tier(self, tier_list_key: str, current_tier_index: int,
                            max_tier_index: int) -> int:
        """Find the next available tier above current. Returns -1 if none."""
        for i in range(current_tier_index + 1, max_tier_index + 1):
            if self.is_available(tier_list_key, i):
                return i
        return -1


def roll_tech_availability(discovery_pct: float = DEFAULT_DISCOVERY_PCT,
                           rng: _random.Random | None = None,
                           excluded_tier_keys: tuple = ()) -> TechAvailability:
    """Generate a random tech tree by rolling each quintile.

    For each quintile in each category:
    1. Each tech independently passes at discovery_pct probability
    2. If NO tech passes, one random tech is forced

    Args:
        discovery_pct: Probability each tech passes (0.50 normal, 0.75 Psilon)
        rng: Random instance (for reproducibility)
        excluded_tier_keys: Tier keys to exclude from the tree (e.g., Silicoids
            exclude colonization, eco_restoration, waste_reduction).  Excluded
            techs are removed from the quintile before rolling, which reduces
            the total tech count and improves odds on remaining techs.

    Returns:
        TechAvailability with the set of available tier indices per tier list.
    """
    if rng is None:
        rng = _random.Random()

    excluded = set(excluded_tier_keys)

    # Collect available tier indices per tier list key
    result: dict[str, set[int]] = {}

    for category, quintiles in QUINTILE_STRUCTURE.items():
        for q_num, q_data in quintiles.items():
            # Filter out excluded modeled techs
            modeled = [(k, i) for k, i in q_data.modeled_tiers
                       if k not in excluded]
            total_modeled = len(modeled)
            total_non_modeled = q_data.non_modeled_count
            total_techs = total_modeled + total_non_modeled

            if total_techs == 0:
                continue

            # Roll each modeled tech independently
            passed_modeled = []
            for tier_key, tier_idx in modeled:
                if rng.random() < discovery_pct:
                    passed_modeled.append((tier_key, tier_idx))

            # Roll non-modeled techs (just need to know count that passed)
            non_modeled_passed = sum(
                1 for _ in range(total_non_modeled)
                if rng.random() < discovery_pct
            )

            any_passed = len(passed_modeled) > 0 or non_modeled_passed > 0

            # Add passed modeled techs
            for tier_key, tier_idx in passed_modeled:
                if tier_key not in result:
                    result[tier_key] = set()
                result[tier_key].add(tier_idx)

            # If nothing passed, force one random tech from the quintile
            if not any_passed and total_techs > 0:
                forced_idx = rng.randint(0, total_techs - 1)
                if forced_idx < total_modeled:
                    tier_key, tier_idx = modeled[forced_idx]
                    if tier_key not in result:
                        result[tier_key] = set()
                    result[tier_key].add(tier_idx)
                # else: forced a non-modeled tech, nothing to track

    return TechAvailability(available=result)


def tech_availability_all() -> TechAvailability:
    """Return a TechAvailability where everything is available (for testing)."""
    result: dict[str, set[int]] = {}
    for category, quintiles in QUINTILE_STRUCTURE.items():
        for q_num, q_data in quintiles.items():
            for tier_key, tier_idx in q_data.modeled_tiers:
                if tier_key not in result:
                    result[tier_key] = set()
                result[tier_key].add(tier_idx)
    return TechAvailability(available=result)


def tech_availability_probability(tier_list_key: str, tier_index: int,
                                  discovery_pct: float = DEFAULT_DISCOVERY_PCT) -> float:
    """Calculate the exact probability a specific tech tier is available.

    P(available) = discovery_pct + (1-discovery_pct)^N * (1/N)
    where N = total techs in the quintile.
    """
    for category, quintiles in QUINTILE_STRUCTURE.items():
        for q_num, q_data in quintiles.items():
            for tk, ti in q_data.modeled_tiers:
                if tk == tier_list_key and ti == tier_index:
                    total = len(q_data.modeled_tiers) + q_data.non_modeled_count
                    if total == 0:
                        return 1.0
                    p = discovery_pct
                    return p + (1 - p) ** total * (1.0 / total)
    return 1.0  # not found = assume available
