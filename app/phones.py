"""Native screen resolutions of common phones, in portrait (width x height).

Add a model by adding a line. The page also has a button that reads the
resolution of the device it is opened on, which is always exact.
"""

PHONES: dict[str, list[tuple[str, int, int]]] = {
    "Apple": [
        ("iPhone 17 Pro Max", 1320, 2868),
        ("iPhone 17 Pro", 1206, 2622),
        ("iPhone Air", 1260, 2736),
        ("iPhone 17", 1206, 2622),
        ("iPhone 16e", 1170, 2532),
        ("iPhone 16 Pro Max", 1320, 2868),
        ("iPhone 16 Pro", 1206, 2622),
        ("iPhone 16 Plus", 1290, 2796),
        ("iPhone 16", 1179, 2556),
        ("iPhone 15 Pro Max", 1290, 2796),
        ("iPhone 15 Pro", 1179, 2556),
        ("iPhone 15 Plus", 1290, 2796),
        ("iPhone 15", 1179, 2556),
        ("iPhone 14 Pro Max", 1290, 2796),
        ("iPhone 14 Pro", 1179, 2556),
        ("iPhone 14 Plus", 1284, 2778),
        ("iPhone 14", 1170, 2532),
        ("iPhone 13 Pro Max", 1284, 2778),
        ("iPhone 13 / 13 Pro", 1170, 2532),
        ("iPhone 13 mini", 1080, 2340),
        ("iPhone 12 Pro Max", 1284, 2778),
        ("iPhone 12 / 12 Pro", 1170, 2532),
        ("iPhone 12 mini", 1080, 2340),
        ("iPhone 11 Pro Max", 1242, 2688),
        ("iPhone 11 Pro", 1125, 2436),
        ("iPhone 11", 828, 1792),
        ("iPhone SE (2nd/3rd gen)", 750, 1334),
    ],
    "Samsung": [
        ("Galaxy S25 Ultra", 1440, 3120),
        ("Galaxy S25+", 1440, 3120),
        ("Galaxy S25", 1080, 2340),
        ("Galaxy S24 Ultra", 1440, 3120),
        ("Galaxy S24+", 1440, 3120),
        ("Galaxy S24", 1080, 2340),
        ("Galaxy S23 Ultra", 1440, 3088),
        ("Galaxy S23+", 1080, 2340),
        ("Galaxy S23", 1080, 2340),
        ("Galaxy A56", 1080, 2340),
        ("Galaxy A55", 1080, 2340),
        ("Galaxy A36", 1080, 2340),
        ("Galaxy A35", 1080, 2340),
        ("Galaxy Z Flip6", 1080, 2640),
    ],
    "Google": [
        ("Pixel 10 Pro XL", 1344, 2992),
        ("Pixel 10 Pro", 1280, 2856),
        ("Pixel 10", 1080, 2424),
        ("Pixel 9 Pro XL", 1344, 2992),
        ("Pixel 9 Pro", 1280, 2856),
        ("Pixel 9", 1080, 2424),
        ("Pixel 9a", 1080, 2424),
        ("Pixel 8 Pro", 1344, 2992),
        ("Pixel 8", 1080, 2400),
        ("Pixel 8a", 1080, 2400),
        ("Pixel 7 Pro", 1440, 3120),
        ("Pixel 7", 1080, 2400),
    ],
    "Fairphone": [
        ("Fairphone 6", 1116, 2484),
        ("Fairphone 5", 1224, 2700),
        ("Fairphone 4", 1080, 2340),
        ("Fairphone 3 / 3+", 1080, 2160),
    ],
    "OnePlus": [
        ("OnePlus 15", 1272, 2772),
        ("OnePlus 15R", 1272, 2800),
        ("OnePlus 13", 1440, 3168),
        ("OnePlus 13R", 1264, 2780),
        ("OnePlus 12", 1440, 3168),
        ("OnePlus 12R", 1264, 2780),
        ("OnePlus 11", 1440, 3216),
        ("OnePlus Nord 5", 1272, 2800),
        ("OnePlus Nord CE5", 1080, 2392),
        ("OnePlus Nord 4", 1240, 2772),
    ],
    "Other": [
        ("Xiaomi 14", 1200, 2670),
    ],
}


def as_list() -> list[dict]:
    return [
        {"brand": brand, "model": model, "width": w, "height": h}
        for brand, models in PHONES.items()
        for model, w, h in models
    ]
