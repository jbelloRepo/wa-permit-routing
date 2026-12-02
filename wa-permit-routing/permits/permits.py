"""
10 Washington test permits. Text is written in permit style; origin/destination are
approximate town-centre coordinates (lon, lat). 'expect' says what a correct run should
do, and 'approx_miles' is a rough figure to sanity-check against (check routes in Pro).
"""

PERMITS = [
    {
        "id": "P01", "case": "Interstate exit, then state-route milepost (the smoke-test leg)",
        "text": "I-5 NB to Exit 230. SR-20 EB to MP 75.",
        "origin": (-122.3341, 48.4212),            # Mount Vernon
        "dest": None, "expect": "OK", "approx_miles": 20,
    },
    {
        "id": "P02", "case": "Interstate to interstate junction, then exit",
        "text": "I-5 N to I-90. I-90 EB to Exit 109.",
        "origin": (-122.4443, 47.2529),            # Tacoma
        "dest": None, "expect": "OK", "approx_miles": 140,
    },
    {
        "id": "P03", "case": "Three roads chained by junctions, ends at a town",
        "text": "I-90 EB to US-97. US-97 NB to US-2. US-2 EB to destination.",
        "origin": (-120.9392, 47.1954),            # Cle Elum
        "dest": (-120.3103, 47.4235),              # Wenatchee
        "expect": "OK", "approx_miles": 100,
    },
    {
        "id": "P04", "case": "Concurrency (I-90 and US-395 share pavement), then south",
        "text": "I-90 E to US-395. US-395 S to destination.",
        "origin": (-119.2781, 47.1301),            # Moses Lake
        "dest": (-119.1006, 46.2396),              # Pasco
        "expect": "OK", "approx_miles": 125,
    },
    {
        "id": "P05", "case": "Milepost to milepost on one US highway",
        "text": "US-2 EB from MP 14 to MP 50.",
        "origin": None, "dest": None,
        "expect": "OK", "approx_miles": 36,
    },
    {
        "id": "P06", "case": "US highway to state route to US highway",
        "text": "US-101 N to SR 8. SR-8 WB to US-12. US-12 WB to destination.",
        "origin": (-122.9007, 47.0379),            # Olympia
        "dest": (-123.8157, 46.9754),              # Aberdeen
        "expect": "OK", "approx_miles": 50,
    },
    {
        "id": "P07", "case": "Messy wording: no hyphens, 'Interstate', 'milepost', 'thru'",
        "text": "Interstate 5 northbound to exit 230; State Route 20 eastbound thru milepost 75.0",
        "origin": (-122.3341, 48.4212),            # Mount Vernon (same trip as P01)
        "dest": None, "expect": "OK", "approx_miles": 20,
    },
    {
        "id": "P08", "case": "State route junction, then milepost",
        "text": "SR-16 WB to SR 3. SR-3 NB to MP 40.",
        "origin": (-122.4443, 47.2529),            # Tacoma
        "dest": None, "expect": "OK", "approx_miles": None,
    },
    {
        "id": "P09", "case": "Failure case: exit number that does not exist",
        "text": "I-5 SB to Exit 999.",
        "origin": (-122.3321, 47.6062),            # Seattle
        "dest": None, "expect": "LOW_CONFIDENCE", "approx_miles": None,
    },
    {
        "id": "P10", "case": "Failure case: road with no OSM name match (SR 41)",
        "text": "US-2 EB to SR 41. SR-41 NB to MP 3.",
        "origin": (-117.2, 48.17),                 # near Newport
        "dest": None, "expect": "LOW_CONFIDENCE", "approx_miles": None,
    },
]
