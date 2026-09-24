"""Approximate city-center coordinates as (latitude, longitude) in decimal degrees.

North and east are positive; south and west are negative.
Use latitude with changeBackground.py -a and longitude with -b.
Run this file to list all cities and their coordinates.
"""

CITY_COORDS = {
    "Amsterdam": (52.3676, 4.9041),
    "Athens": (37.9838, 23.7275),
    "Auckland": (-36.8485, 174.7633),
    "Bangkok": (13.7563, 100.5018),
    "Barcelona": (41.3874, 2.1686),
    "Beijing": (39.9042, 116.4074),
    "Berlin": (52.5200, 13.4050),
    "Bogota": (4.7110, -74.0721),
    "Buenos Aires": (-34.6037, -58.3816),
    "Cairo": (30.0444, 31.2357),
    "Cape Town": (-33.9249, 18.4241),
    "Chicago": (41.8781, -87.6298),
    "Copenhagen": (55.6761, 12.5683),
    "Delhi": (28.6139, 77.2090),
    "Dubai": (25.2048, 55.2708),
    "Dublin": (53.3498, -6.2603),
    "Hong Kong": (22.3193, 114.1694),
    "Honolulu": (21.3069, -157.8583),
    "Istanbul": (41.0082, 28.9784),
    "Jakarta": (-6.2088, 106.8456),
    "Lisbon": (38.7223, -9.1393),
    "London": (51.5074, -0.1278),
    "Los Angeles": (34.0522, -118.2437),
    "Madrid": (40.4168, -3.7038),
    "Melbourne": (-37.8136, 144.9631),
    "Mexico City": (19.4326, -99.1332),
    "Miami": (25.7617, -80.1918),
    "Montreal": (45.5017, -73.5673),
    "Mumbai": (19.0760, 72.8777),
    "Nairobi": (-1.2921, 36.8219),
    "New York": (40.7128, -74.0060),
    "Oslo": (59.9139, 10.7522),
    "Paris": (48.8566, 2.3522),
    "Reykjavik": (64.1466, -21.9426),
    "Rio de Janeiro": (-22.9068, -43.1729),
    "Riyadh": (24.7136, 46.6753),
    "Rome": (41.9028, 12.4964),
    "San Francisco": (37.7749, -122.4194),
    "Santiago": (-33.4489, -70.6693),
    "Sao Paulo": (-23.5505, -46.6333),
    "Seattle": (47.6062, -122.3321),
    "Seoul": (37.5665, 126.9780),
    "Shanghai": (31.2304, 121.4737),
    "Singapore": (1.3521, 103.8198),
    "Stockholm": (59.3293, 18.0686),
    "Sydney": (-33.8688, 151.2093),
    "Tokyo": (35.6762, 139.6503),
    "Toronto": (43.6532, -79.3832),
    "Vancouver": (49.2827, -123.1207),
    "Vienna": (48.2082, 16.3738),
}


if __name__ == "__main__":
    for city, (latitude, longitude) in CITY_COORDS.items():
        print(f"{city:<16} {latitude:>9.4f}, {longitude:>9.4f}")
