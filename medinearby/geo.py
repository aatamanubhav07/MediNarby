import math

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    dlat = lat2 - lat1
    dlng = lng2 - lng1
    a = (math.sin(dlat / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def nearby(pharmacies, lat, lng, radius_km=4.5):
    result = []
    for shop in pharmacies:
        dist = haversine_km(lat, lng, shop["lat"], shop["lng"])
        if dist <= radius_km:
            shop = dict(shop)
            shop["distance_km"] = round(dist, 2)
            result.append(shop)
    result.sort(key=lambda s: s["distance_km"])
    return result
