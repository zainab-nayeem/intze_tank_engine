"""
Site values from a place: seismic zone (IS 1893) and basic wind speed (IS 875 Part 3).

Both codes give, besides their national maps, a table of important towns:
  - basic wind speed Vb at 10 m height:  IS 875 (Part 3), Annex A "Basic wind speed at 10 m height
    for some important cities/towns" (same values in the 1987 Appendix A and the 2015 Annex A)
  - seismic zone:  the BIS list of important towns and their zones, IS 1893 (Part 1)
    (published by the Ministry of Earth Sciences, Lok Sabha answer No. 3220, 16 March 2016)
Only towns that appear in BOTH lists are kept below (76 towns). Coordinates are approximate
town centres (2 decimals, about 1 km).

How a site is looked up
  1. Pick a town by name, OR give latitude/longitude.
  2. For a lat/lon, every listed town within SEARCH_RADIUS_KM is found. The site takes the
     HIGHEST zone and HIGHEST wind speed among them (near a zone boundary, the higher zone is
     the safe choice). If no town is that close, the nearest town is used and a warning says so.
  3. The result always says which towns were used, so the engineer can check it against the
     code maps. A site-specific value from the code map always overrides this table.
"""

import math

SEARCH_RADIUS_KM = 75.0
ZONE_FACTOR = {"II": 0.10, "III": 0.16, "IV": 0.24, "V": 0.36}   # IS 1893 (Part 1):2016, Table 3

# name, state, lat, lon, basic wind speed (m/s), seismic zone
TOWNS = [
    ("Agra", "Uttar Pradesh", 27.18, 78.01, 47, "III"),
    ("Ahmedabad", "Gujarat", 23.02, 72.57, 39, "III"),
    ("Ajmer", "Rajasthan", 26.45, 74.64, 47, "II"),
    ("Almora", "Uttarakhand", 29.60, 79.66, 47, "IV"),
    ("Amritsar", "Punjab", 31.63, 74.87, 47, "IV"),
    ("Asansol", "West Bengal", 23.68, 86.98, 47, "III"),
    ("Aurangabad", "Maharashtra", 19.88, 75.34, 39, "II"),
    ("Bahraich", "Uttar Pradesh", 27.57, 81.60, 47, "IV"),
    ("Bengaluru", "Karnataka", 12.97, 77.59, 33, "II"),
    ("Barauni", "Bihar", 25.47, 85.98, 47, "IV"),
    ("Bareilly", "Uttar Pradesh", 28.37, 79.43, 47, "III"),
    ("Bathinda", "Punjab", 30.21, 74.95, 47, "III"),
    ("Bhilai", "Chhattisgarh", 21.21, 81.38, 39, "II"),
    ("Bhopal", "Madhya Pradesh", 23.26, 77.41, 39, "II"),
    ("Bhubaneswar", "Odisha", 20.30, 85.82, 50, "III"),
    ("Bhuj", "Gujarat", 23.24, 69.67, 50, "V"),
    ("Bikaner", "Rajasthan", 28.02, 73.31, 47, "III"),
    ("Bokaro", "Jharkhand", 23.67, 86.15, 47, "III"),
    ("Chandigarh", "Chandigarh", 30.73, 76.78, 47, "IV"),
    ("Chennai", "Tamil Nadu", 13.08, 80.27, 50, "III"),
    ("Coimbatore", "Tamil Nadu", 11.02, 76.96, 39, "III"),
    ("Cuttack", "Odisha", 20.46, 85.88, 50, "III"),
    ("Darbhanga", "Bihar", 26.15, 85.90, 55, "V"),
    ("Darjeeling", "West Bengal", 27.04, 88.26, 47, "IV"),
    ("Dehradun", "Uttarakhand", 30.32, 78.03, 47, "IV"),
    ("Delhi", "Delhi", 28.61, 77.21, 47, "IV"),
    ("Durgapur", "West Bengal", 23.52, 87.31, 47, "III"),
    ("Gangtok", "Sikkim", 27.33, 88.61, 47, "IV"),
    ("Gaya", "Bihar", 24.79, 85.00, 39, "III"),
    ("Gorakhpur", "Uttar Pradesh", 26.76, 83.37, 47, "IV"),
    ("Guwahati", "Assam", 26.14, 91.74, 50, "V"),
    ("Hyderabad", "Telangana", 17.39, 78.49, 44, "II"),
    ("Imphal", "Manipur", 24.82, 93.94, 47, "V"),
    ("Jabalpur", "Madhya Pradesh", 23.18, 79.99, 47, "III"),
    ("Jaipur", "Rajasthan", 26.91, 75.79, 47, "II"),
    ("Jamshedpur", "Jharkhand", 22.80, 86.20, 47, "II"),
    ("Jhansi", "Uttar Pradesh", 25.45, 78.57, 47, "II"),
    ("Jodhpur", "Rajasthan", 26.24, 73.02, 47, "II"),
    ("Kanpur", "Uttar Pradesh", 26.45, 80.33, 47, "III"),
    ("Kohima", "Nagaland", 25.67, 94.11, 44, "V"),
    ("Kolkata", "West Bengal", 22.57, 88.36, 50, "III"),
    ("Kozhikode", "Kerala", 11.26, 75.78, 39, "III"),
    ("Kurnool", "Andhra Pradesh", 15.83, 78.04, 39, "II"),
    ("Lucknow", "Uttar Pradesh", 26.85, 80.95, 47, "III"),
    ("Ludhiana", "Punjab", 30.90, 75.86, 47, "IV"),
    ("Madurai", "Tamil Nadu", 9.93, 78.12, 39, "II"),
    ("Mandi", "Himachal Pradesh", 31.71, 76.93, 39, "V"),
    ("Mangaluru", "Karnataka", 12.91, 74.86, 39, "III"),
    ("Moradabad", "Uttar Pradesh", 28.84, 78.77, 47, "IV"),
    ("Mumbai", "Maharashtra", 19.08, 72.88, 44, "III"),
    ("Mysuru", "Karnataka", 12.30, 76.64, 33, "II"),
    ("Nagpur", "Maharashtra", 21.15, 79.09, 44, "II"),
    ("Nainital", "Uttarakhand", 29.38, 79.46, 47, "IV"),
    ("Nashik", "Maharashtra", 20.00, 73.79, 39, "III"),
    ("Nellore", "Andhra Pradesh", 14.44, 79.99, 50, "III"),
    ("Panaji", "Goa", 15.49, 73.83, 39, "III"),
    ("Patiala", "Punjab", 30.34, 76.39, 47, "III"),
    ("Patna", "Bihar", 25.59, 85.14, 47, "IV"),
    ("Puducherry", "Puducherry", 11.94, 79.81, 50, "II"),
    ("Port Blair", "Andaman and Nicobar", 11.62, 92.73, 44, "V"),
    ("Pune", "Maharashtra", 18.52, 73.86, 39, "III"),
    ("Raipur", "Chhattisgarh", 21.25, 81.63, 39, "II"),
    ("Rajkot", "Gujarat", 22.30, 70.80, 39, "III"),
    ("Ranchi", "Jharkhand", 23.34, 85.31, 39, "II"),
    ("Roorkee", "Uttarakhand", 29.85, 77.89, 39, "IV"),
    ("Rourkela", "Odisha", 22.26, 84.85, 39, "II"),
    ("Shimla", "Himachal Pradesh", 31.10, 77.17, 39, "IV"),
    ("Srinagar", "Jammu and Kashmir", 34.08, 74.80, 39, "V"),
    ("Surat", "Gujarat", 21.17, 72.83, 44, "III"),
    ("Thiruvananthapuram", "Kerala", 8.52, 76.94, 39, "III"),
    ("Tiruchirappalli", "Tamil Nadu", 10.79, 78.70, 47, "II"),
    ("Udaipur", "Rajasthan", 24.59, 73.71, 47, "II"),
    ("Vadodara", "Gujarat", 22.31, 73.18, 44, "III"),
    ("Varanasi", "Uttar Pradesh", 25.32, 82.97, 47, "III"),
    ("Vijayawada", "Andhra Pradesh", 16.51, 80.65, 50, "III"),
    ("Visakhapatnam", "Andhra Pradesh", 17.69, 83.22, 50, "II"),
]
_ZONE_RANK = {"II": 2, "III": 3, "IV": 4, "V": 5}


def distance_km(lat1, lon1, lat2, lon2):
    """Great-circle distance (haversine formula), Earth radius 6371 km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def town_names():
    return [t[0] for t in TOWNS]


def _as_site(towns, note, warn=None):
    zone = max((t[5] for t in towns), key=_ZONE_RANK.get)
    wind = max(t[4] for t in towns)
    return {"seismic_zone": zone, "seismic_zone_factor": ZONE_FACTOR[zone], "wind_speed_m_s": float(wind),
            "towns_used": [t[0] for t in towns], "note": note, "warning": warn}


def site_from_town(name):
    for t in TOWNS:
        if t[0].lower() == name.strip().lower():
            return _as_site([t], f"{t[0]} ({t[1]}): zone {t[5]} (IS 1893 town list), basic wind speed "
                                 f"{t[4]} m/s (IS 875 Part 3, Annex A).")
    raise ValueError(f"'{name}' is not in the town list. Give latitude and longitude instead.")


def site_from_point(lat, lon):
    near = sorted(((distance_km(lat, lon, t[2], t[3]), t) for t in TOWNS), key=lambda x: x[0])
    close = [t for d, t in near if d <= SEARCH_RADIUS_KM]
    if close:
        names = ", ".join(f"{t[0]} {d:.0f} km" for d, t in near if d <= SEARCH_RADIUS_KM)
        site = _as_site(close, f"Listed towns within {SEARCH_RADIUS_KM:.0f} km: {names}. The highest zone and "
                               "wind speed among them are used.")
    else:
        d, t = near[0]
        site = _as_site([t], f"Nearest listed town: {t[0]} ({d:.0f} km).",
                        f"No listed town within {SEARCH_RADIUS_KM:.0f} km (nearest {t[0]}, {d:.0f} km): read the "
                        "zone and wind speed from the IS 1893 and IS 875 maps for this site.")
    site["nearest_town"], site["nearest_km"] = near[0][1][0], round(near[0][0], 1)
    return site


if __name__ == "__main__":
    # SMIT, Majitar (East Sikkim), approximate
    s = site_from_point(27.19, 88.50)
    print("SMIT Majitar ->", s["seismic_zone"], s["seismic_zone_factor"], s["wind_speed_m_s"], "m/s")
    print(" ", s["note"])
    print("Kolkata ->", site_from_town("Kolkata"))
