"""
Data models for the Intze Tank Design Engine.

INPUT SOURCE TRACKING:
Every user-facing parameter can arrive two ways:
  - "manual"     -- typed in directly by the engineer, treated as verified
  - "auto_map"   -- derived from a map/GPS interaction or a bundled dataset
                    (population grid, soil-type map, drawn polygon area)
Auto-derived values -- especially soil bearing capacity -- are NEVER
treated as equal-confidence to a manual entry. They get flagged in
DesignOutputs.warnings until the engineer confirms/overrides them.
This mirrors the existing assumptions/warnings transparency pattern
in the design engine.
"""

from dataclasses import dataclass, field


@dataclass
class InputField:
    """A single parameter value plus where it came from."""
    value: float
    source: str = "manual"   # "manual" | "auto_map"
    confidence_note: str = ""  # populated automatically for auto_map sources


@dataclass
class SiteLocation:
    """Optional location context, captured via map click / GPS / drawn polygon."""
    latitude: float = None
    longitude: float = None
    polygon_coords: list = field(default_factory=list)  # [(lat, lon), ...] if drawn
    area_km2: float = None          # computed from polygon if drawn
    population: float = None
    population_source: str = "manual"   # "manual" | "auto_map"


@dataclass
class DesignInputs:
    """Parameters the engineer/user provides."""
    capacity_liters: float          # required water storage capacity
    staging_height_m: float         # height from ground to bottom of tank
    num_columns: int = 8            # staging columns (6, 8, 10, 12 typical)
    soil_bearing_capacity_kpa: float = 150.0   # from soil report
    soil_source: str = "manual"     # "manual" | "auto_map" -- see note below
    free_board_m: float = 0.30      # air gap above water level
    top_dome_rise_ratio: float = 0.15   # rise / diameter, typical 1/5 to 1/6
    bottom_dome_rise_ratio: float = None    # rise / bottom ring diameter; None = engine picks 1/8 to 1/5 for the best Intze balance
    cone_angle_deg: float = 45.0    # angle of conical bottom with horizontal
    concrete_grade_mpa: float = 25.0    # M25 typical for water-retaining
    steel_grade_mpa: float = 415.0      # Fe415 typical
    permissible_bearing_kpa: float = None  # if None, taken = soil_bearing_capacity_kpa
    location: SiteLocation = None
    basic_wind_speed_m_s: float = 44.0   # IS 875 basic wind speed, site-dependent
    seismic_zone_factor: float = 0.16    # IS 1893 zone factor (Zone III default)
    hd_ratio: float = 0.6                # cylindrical wall height / diameter (a design choice)
    fixed_diameter_m: float = None      # set once the foundation is built: capacity then changes the wall height only
    cone_bottom_ratio: float = None      # bottom ring diameter / D; None = chosen for Intze balance
    seismic_soil_type: str = None        # 'rock', 'medium' or 'soft' for the IS 1893 spectrum


@dataclass
class DesignOutputs:
    """Computed geometry, thicknesses, and material estimates."""
    internal_diameter_m: float = None
    cylindrical_wall_height_m: float = None
    cylindrical_wall_thickness_mm: float = None
    cylindrical_wall_hoop_steel_mm2_per_m: float = None
    top_dome_radius_m: float = None
    top_dome_rise_m: float = None
    top_dome_thickness_mm: float = None
    bottom_dome_radius_m: float = None
    bottom_dome_rise_m: float = None
    bottom_dome_thickness_mm: float = None
    cone_slant_height_m: float = None
    cone_bottom_diameter_m: float = None
    ring_beam_hoop_tension_kn: float = None
    ring_beam_width_mm: float = None
    ring_beam_depth_mm: float = None
    staging_column_diameter_mm: float = None
    staging_num_bracing_tiers: int = None
    foundation_type: str = None
    foundation_size_m: float = None
    total_dead_load_kn: float = None
    staging_extra_axial_per_column_kn: float = None
    governing_lateral_case: str = None
    concrete_volume_m3: float = None
    estimated_steel_kg: float = None
    cone_volume_m3: float = None
    foundation_volume_m3: float = None
    bracing_volume_m3: float = None
    staging_self_weight_kn: float = None      # columns + bracing
    foundation_load_kn: float = None          # tank + staging, used to size the foundation
    seismic_weight_kn: float = None           # tank + 1/3 staging
    actual_water_volume_m3: float = None      # cylinder + cone - bottom dome
    cone_bottom_ratio_used: float = None
    cone_height_m: float = None
    cone_thickness_mm: float = None
    bottom_ring_girder_mm: tuple = None
    intze_cone_push_kn_per_m: float = None
    intze_dome_push_kn_per_m: float = None
    intze_net_push_kn_per_m: float = None
    staging_column_moment_knm: float = None
    column_interaction_ratio: float = None
    governing_lateral_detail: str = None
    base_shear_kn: float = None
    base_moment_knm: float = None
    impulsive_period_s: float = None
    convective_period_s: float = None
    sloshing_height_m: float = None
    foundation_depth_mm: float = None
    free_board_m: float = None
    hd_ratio_used: float = None
    ring_beam_steel_mm2: float = None
    top_ring_hoop_tension_kn: float = None
    top_dome_thrust_kn_per_m: float = None
    bottom_dome_thrust_kn_per_m: float = None
    wall_hoop_tension_kn_per_m: float = None
    girder_support_moment_knm: float = None
    girder_midspan_moment_knm: float = None
    girder_torsion_knm: float = None
    cone_hoop_steel_mm2_per_m: float = None
    stage_volumes_m3: dict = None
    bottom_dome_rise_ratio_used: float = None
    foundation_area_m2: float = None
    roof_live_load_kn: float = None
    columns_volume_m3: float = None
    warnings: list = field(default_factory=list)
    assumptions: list = field(default_factory=list)
