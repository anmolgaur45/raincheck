"""Coordinates resolved once by scripts/resolve_coords.py, never at pipeline runtime."""

DESTINATIONS = [
    {"slug": "delhi", "name": "Delhi", "state": "National Capital Territory of Delhi", "region": "north", "latitude": 28.6519, "longitude": 77.2315, "elevation_m": 227, "wiki_title": "Delhi"},
    {"slug": "agra", "name": "Agra", "state": "Uttar Pradesh", "region": "north", "latitude": 27.1833, "longitude": 78.0167, "elevation_m": 166, "wiki_title": "Agra"},
    {"slug": "rishikesh", "name": "Rishikesh", "state": "Uttarakhand", "region": "north", "latitude": 30.1078, "longitude": 78.2926, "elevation_m": 361, "wiki_title": "Rishikesh"},
    {"slug": "manali", "name": "Manali", "state": "Himachal Pradesh", "region": "north", "latitude": 32.2574, "longitude": 77.1748, "elevation_m": 2108, "wiki_title": "Manali, Himachal Pradesh"},
    {"slug": "amritsar", "name": "Amritsar", "state": "Punjab", "region": "north", "latitude": 31.6223, "longitude": 74.8753, "elevation_m": 244, "wiki_title": "Amritsar"},
    {"slug": "madikeri", "name": "Madikeri", "state": "Karnataka", "region": "south", "latitude": 12.426, "longitude": 75.7382, "elevation_m": 1141, "wiki_title": "Madikeri"},
    {"slug": "munnar", "name": "Munnar", "state": "Kerala", "region": "south", "latitude": 10.0882, "longitude": 77.0624, "elevation_m": 1470, "wiki_title": "Munnar"},
    {"slug": "hampi", "name": "Hampi", "state": "Karnataka", "region": "south", "latitude": 15.3352, "longitude": 76.4603, "elevation_m": 428, "wiki_title": "Hampi"},
    {"slug": "gokarna", "name": "Gokarna", "state": "Karnataka", "region": "south", "latitude": 14.55, "longitude": 74.3167, "elevation_m": 3, "wiki_title": "Gokarna, Karnataka"},
    {"slug": "ooty", "name": "Ooty", "state": "Tamil Nadu", "region": "south", "latitude": 11.4134, "longitude": 76.6952, "elevation_m": 2242, "wiki_title": "Ooty"},
    {"slug": "darjeeling", "name": "Darjeeling", "state": "West Bengal", "region": "east", "latitude": 27.0333, "longitude": 88.2667, "elevation_m": 2127, "wiki_title": "Darjeeling"},
    {"slug": "gangtok", "name": "Gangtok", "state": "Sikkim", "region": "east", "latitude": 27.3257, "longitude": 88.6122, "elevation_m": 1654, "wiki_title": "Gangtok"},
    {"slug": "shillong", "name": "Shillong", "state": "Meghalaya", "region": "east", "latitude": 25.5689, "longitude": 91.8831, "elevation_m": 1507, "wiki_title": "Shillong"},
    {"slug": "puri", "name": "Puri", "state": "Odisha", "region": "east", "latitude": 19.7982, "longitude": 85.8249, "elevation_m": 16, "wiki_title": "Puri"},
    {"slug": "kolkata", "name": "Kolkata", "state": "West Bengal", "region": "east", "latitude": 22.5626, "longitude": 88.363, "elevation_m": 11, "wiki_title": "Kolkata"},
    {"slug": "panaji", "name": "Panaji", "state": "Goa", "region": "west", "latitude": 15.4957, "longitude": 73.8262, "elevation_m": 16, "wiki_title": "Panaji"},
    {"slug": "udaipur", "name": "Udaipur", "state": "Rajasthan", "region": "west", "latitude": 24.5858, "longitude": 73.7135, "elevation_m": 565, "wiki_title": "Udaipur"},
    {"slug": "jaisalmer", "name": "Jaisalmer", "state": "Rajasthan", "region": "west", "latitude": 26.9176, "longitude": 70.9039, "elevation_m": 234, "wiki_title": "Jaisalmer"},
    {"slug": "mumbai", "name": "Mumbai", "state": "Maharashtra", "region": "west", "latitude": 19.0728, "longitude": 72.8826, "elevation_m": 8, "wiki_title": "Mumbai"},
    {"slug": "mahabaleshwar", "name": "Mahabaleshwar", "state": "Maharashtra", "region": "west", "latitude": 17.56, "longitude": 73.4, "elevation_m": 280, "wiki_title": "Mahabaleshwar"},
]

BY_SLUG = {d["slug"]: d for d in DESTINATIONS}
