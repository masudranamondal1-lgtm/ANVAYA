"""Map the engine's internal classes onto the researcher's own taxonomy category names."""

CLASS_KEYWORDS = {
    "person": ("person", "people", "character", "ব্যক্তি", "চরিত্র"),
    "river": ("river", "hydro", "water", "নদী", "জল"),
    "place": ("place", "location", "settlement", "স্থান", "জায়গা"),
    "institution": ("institution", "organisation", "organization", "প্রতিষ্ঠান", "সংস্থা"),
    "event": ("event", "movement", "ঘটনা"),
    "plant": ("plant", "flora", "উদ্ভিদ"),
    "animal": ("animal", "fauna", "প্রাণী"),
    "other": ("other", "অন্যান্য"),
}


def category_for(cls: str, cat_map: dict):
    """Category id for an internal class: exact key first, then a keyword contained in a category name."""
    if cls in cat_map:
        return cat_map[cls]
    for keyword in CLASS_KEYWORDS.get(cls, (cls,)):
        for name, cid in cat_map.items():
            if keyword in name.lower():
                return cid
    if cls == "river":
        return category_for("place", cat_map)
    return cat_map.get("other") if cls != "other" else None
