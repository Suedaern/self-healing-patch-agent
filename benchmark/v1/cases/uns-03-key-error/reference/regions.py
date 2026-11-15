REGIONS = {"TR": "EMEA", "US": "AMER", "JP": "APAC"}


def region_of(country):
    return REGIONS.get(country, "unknown")
