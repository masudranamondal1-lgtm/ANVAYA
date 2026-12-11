"""Optional category and relationship-type packs, and on-the-spot category creation.

Nothing here is added automatically: the researcher previews a pack and ticks what to add to the
active taxonomy profile. Categories are hierarchical (Fruit under Plant, Bird under Animal), so
counts and exports can be read at either level.
"""
from __future__ import annotations

from . import db

# (name, parent name or None, description)
ENTITY_CATEGORIES = [
    # people and society
    ("Profession / occupation", None, "Roles by work: মাঝি, জেলে, কবিরাজ, দারোগা, নায়েব, তাঁতি …"),
    ("Kinship term", None, "Family roles used as references: মা, দাদা, বৌদি, জামাই …"),
    ("Social group / community", None, "Castes as named in the text, communities, religious or ethnic groups, classes"),
    ("Title / honorific", None, "সাহেব, বাবু, মশাই, দেওয়ান … when studied in their own right"),
    ("Deity / mythological figure", None, "Gods, goddesses, saints, pirs, mythological beings"),
    ("Fictional / literary character", "Person", "Characters from other works referred to in the text"),
    ("Historical person", "Person", "Real historical people mentioned in the text"),
    # living world
    ("Tree", "Plant", "বট, অশ্বত্থ, ছাতিম, শিমুল …"),
    ("Flower", "Plant", "কদম, কৃষ্ণচূড়া, শাপলা, কাশফুল …"),
    ("Fruit", "Plant", "আম, জাম, কাঁঠাল, তাল, বেল …"),
    ("Crop / grain", "Plant", "ধান, পাট, নীল, সর্ষে …"),
    ("Vegetable / herb", "Plant", "শাক, কচু, ডাঁটা, তেলাকুচো …"),
    ("Grass / creeper / aquatic plant", "Plant", "কাশ, লতা, কচুরিপানা, শ্যাওলা …"),
    ("Bird", "Animal", "দোয়েল, শালিক, বক, মাছরাঙা …"),
    ("Fish", "Animal", "রুই, কই, খয়রা, চিংড়ি …"),
    ("Insect", "Animal", "জোনাকি, ঝিঁঝিঁ, প্রজাপতি …"),
    ("Mammal", "Animal", "শেয়াল, বাঘ, গরু, বেজি …"),
    ("Reptile / amphibian", "Animal", "গোখরো, ঢোঁড়া, কুমির, ব্যাঙ …"),
    ("Livestock / domestic animal", "Animal", "গরু, ছাগল, হাঁস, মুরগি …"),
    # places and landscape
    ("Settlement (village / town)", "Place", "Villages, towns, paras"),
    ("Administrative region", "Place", "District, block, pargana, thana, state"),
    ("Country", "Place", None),
    ("Landform / landscape feature", "Place", "মাঠ, চর, বিল-পাড়, জঙ্গল, ডাঙা"),
    ("Building / built structure", "Place", "নীলকুঠি, মন্দির, ঘাট, হাট, স্কুল-বাড়ি"),
    ("Ghat / crossing / route", "Place", "ঘাট, খেয়া, রাস্তা, রেলপথ"),
    # culture and things
    ("Food / dish", "Material object", "Cooked foods and sweets"),
    ("Tool / implement", "Material object", "লাঙল, জাল, কোদাল …"),
    ("Vehicle / boat", "Material object", "নৌকা, ডিঙি, গরুর গাড়ি, টোটো …"),
    ("Clothing / ornament", "Material object", None),
    ("Musical instrument / song genre", "Cultural practice", None),
    ("Festival / ritual", "Cultural practice", "পুজো, উৎসব, মেলা, ব্রত"),
    ("Language / dialect", "Cultural practice", None),
    ("Text / book / newspaper", None, "Books, scriptures, newspapers, songs cited by title"),
    ("Organisation / movement", "Institution", "Societies, political parties, movements"),
    ("Law / court / government office", "Institution", None),
    ("Money / measure / unit", "Economic activity", "টাকা, আনা, মণ, বিঘে …"),
    ("Commodity / trade good", "Economic activity", "নীল, পাট, মাছ as trade goods"),
    ("Time / season / date", None, "Seasons, months, named years, periods"),
    ("Natural phenomenon / weather", "Ecological entity", "বন্যা, খরা, ঝড়, জোয়ার-ভাটা"),
    ("Emotion / abstract concept", None, "For thematic tagging (দুঃখ, স্বপ্ন …)"),
]

# (name, group, directed, description)
RELATIONSHIP_TYPES = [
    ("parent_of", "Kinship", 1, "Source is mother or father of target"),
    ("child_of", "Kinship", 1, "Source is son or daughter of target"),
    ("sibling_of", "Kinship", 0, "Brother or sister"),
    ("spouse_of", "Kinship", 0, "Husband or wife"),
    ("relative_of", "Kinship", 0, "Other family relation (describe in the notes)"),
    ("in_law_of", "Kinship", 0, "Relation by marriage"),
    ("friend_of", "Social", 0, "Friendship"),
    ("loves", "Social", 1, "Source loves or desires target"),
    ("conflicts_with", "Social", 0, "Quarrel, rivalry, enmity"),
    ("helps", "Social", 1, "Source helps or supports target"),
    ("teaches", "Social", 1, "Source teaches or guides target"),
    ("speaks_to", "Social", 1, "Dialogue from source to target"),
    ("mentions", "Social", 1, "Source talks or writes about target"),
    ("works_for", "Work & power", 1, "Source is employed by target"),
    ("employs", "Work & power", 1, "Source employs target"),
    ("has_profession", "Work & power", 1, "Person -> Profession"),
    ("member_of", "Work & power", 1, "Person -> group, organisation or movement"),
    ("leads", "Work & power", 1, "Source leads target"),
    ("oppresses", "Work & power", 1, "Source oppresses or exploits target"),
    ("resists", "Work & power", 1, "Source resists target"),
    ("lives_in", "Space", 1, "Person -> place of residence"),
    ("born_in", "Space", 1, "Person -> place of birth"),
    ("travels_to", "Space", 1, "Source goes to target"),
    ("located_in", "Space", 1, "Place -> larger place"),
    ("near", "Space", 0, "Spatial closeness"),
    ("flows_through", "Space", 1, "River -> place"),
    ("tributary_of", "Space", 1, "River -> river"),
    ("grows_in", "Ecology", 1, "Plant -> place or habitat"),
    ("lives_in_habitat", "Ecology", 1, "Animal -> place or habitat"),
    ("eats", "Ecology", 1, "Person or animal -> food"),
    ("cultivates", "Ecology", 1, "Person -> crop or plant"),
    ("catches", "Ecology", 1, "Person -> fish or animal"),
    ("sells", "Economy", 1, "Person -> commodity"),
    ("owns_land_in", "Economy", 1, "Person -> place"),
    ("worships", "Belief", 1, "Person -> deity"),
    ("celebrates", "Belief", 1, "Person or group -> festival"),
    ("symbolises", "Interpretation", 1, "Source stands for target (researcher's reading)"),
    ("compared_to", "Interpretation", 1, "Simile or comparison in the text (উপমা)"),
    ("part_of", "Interpretation", 1, "Source is a part of target"),
]


def _existing(conn, profile_id):
    cats = {r["name"].strip().lower(): r["category_id"] for r in conn.execute("SELECT category_id, name FROM entity_categories WHERE profile_id = ?", (profile_id,))}
    types = {r["name"].strip().lower() for r in conn.execute("SELECT name FROM relationship_types WHERE profile_id = ?", (profile_id,))}
    return cats, types


def preview(conn, profile_id) -> tuple[list[dict], list[dict]]:
    cats, types = _existing(conn, profile_id)
    c = [{"name": n, "parent": p, "description": d or "", "exists": n.lower() in cats,
          "parent_missing": bool(p) and p.lower() not in cats} for n, p, d in ENTITY_CATEGORIES]
    t = [{"name": n, "group": g, "directed": bool(dr), "description": d, "exists": n.lower() in types} for n, g, dr, d in RELATIONSHIP_TYPES]
    return c, t


def create_category(conn, profile_id, name, parent_id=None, description="") -> int:
    """Create a category (or return the existing one with the same name)."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Category name cannot be empty.")
    row = conn.execute("SELECT category_id FROM entity_categories WHERE profile_id = ? AND lower(name) = lower(?)", (profile_id, name)).fetchone()
    if row:
        return row[0]
    cid = db.save_category(conn, profile_id=profile_id, name=name, description=description or "", parent_id=parent_id)
    db.log_audit(conn, "entity_categories", str(cid), "created", new_value=name)
    return cid


def create_relationship_type(conn, profile_id, name, group="General", directed=True, description="") -> int:
    name = (name or "").strip()
    if not name:
        raise ValueError("Relationship type name cannot be empty.")
    row = conn.execute("SELECT type_id FROM relationship_types WHERE profile_id = ? AND lower(name) = lower(?)", (profile_id, name)).fetchone()
    if row:
        return row[0]
    tid = db.save_relationship_type(conn, profile_id=profile_id, group_name=group or "General", name=name, description=description or "", directed=1 if directed else 0)
    db.log_audit(conn, "relationship_types", str(tid), "created", new_value=name)
    return tid


def apply(conn, profile_id, category_names=(), type_names=()) -> tuple[int, int]:
    """Add the chosen pack entries. Parents missing from the profile are created first (top level)."""
    added_c = added_t = 0
    wanted = set(category_names)
    cats, types = _existing(conn, profile_id)
    for n, p, d in ENTITY_CATEGORIES:
        if n not in wanted or n.lower() in cats:
            continue
        parent_id = None
        if p:
            parent_id = cats.get(p.lower()) or create_category(conn, profile_id, p)
            cats[p.lower()] = parent_id
        cats[n.lower()] = create_category(conn, profile_id, n, parent_id, d or "")
        added_c += 1
    for n, g, dr, d in RELATIONSHIP_TYPES:
        if n in set(type_names) and n.lower() not in types:
            create_relationship_type(conn, profile_id, n, g, bool(dr), d)
            types.add(n.lower())
            added_t += 1
    return added_c, added_t


# ---------------------------------------------------------------- built-in starter word lists (for the Lexicon)
STARTER_LISTS = {
    "Profession / occupation": [
        "মাঝি", "জেলে", "চাষি", "চাষী", "কৃষক", "কামার", "কুমোর", "তাঁতি", "মুচি", "নাপিত", "ধোপা", "গোয়ালা", "পুরোহিত", "পুরুত",
        "মাস্টার", "শিক্ষক", "ডাক্তার", "কবিরাজ", "বৈদ্য", "উকিল", "মোক্তার", "দারোগা", "নায়েব", "গোমস্তা", "পেয়াদা", "আমিন", "আমীন",
        "জমিদার", "মহাজন", "দোকানি", "দোকানদার", "ফেরিওয়ালা", "ঘটক", "কেরানি", "দেওয়ান", "কুঠিয়াল", "সর্দার", "মুনশি", "মুন্সী",
        "ফকির", "বাউল", "কীর্তনিয়া", "মজুর", "দিনমজুর", "রাখাল", "পাটনি", "খেয়াঘাটের মাঝি", "গাড়োয়ান", "কাঠুরে", "মৌয়াল", "বাওয়ালি",
        "সাংবাদিক", "লেখক", "কবি", "গবেষক", "অধ্যাপক", "ছাত্র", "পুলিশ", "সেপাই", "চৌকিদার", "মাহুত", "ঘরামি", "ছুতোর", "স্বর্ণকার", "স্যাকরা",
    ],
    "Fruit": ["আম", "জাম", "কাঁঠাল", "কলা", "লিচু", "পেয়ারা", "নারকোল", "নারিকেল", "তাল", "বেল", "আতা", "কুল", "বরই", "জামরুল", "আমলকী",
              "তেঁতুল", "কামরাঙা", "ডালিম", "বেদানা", "বাতাবি", "পেঁপে", "আনারস", "খেজুর", "ফলসা", "করমচা", "গাব", "চালতা", "জলপাই", "লেবু", "শসা", "তরমুজ", "খরমুজ"],
    "Tree": ["বট", "অশ্বত্থ", "শিমুল", "ছাতিম", "নিম", "শাল", "সেগুন", "বাবলা", "শিরীষ", "অর্জুন", "হিজল", "করঞ্জা", "জারুল", "পলাশ", "কদম", "শিউলি",
             "বকুল", "তমাল", "পাকুড়", "যজ্ঞিডুমুর", "ডুমুর", "ঝাউ", "সোঁদালি", "গরান", "সুন্দরী", "কেওড়া", "বাঁশ", "গামার", "মেহগনি", "কৃষ্ণচূড়া", "রাধাচূড়া"],
    "Flower": ["শাপলা", "পদ্ম", "কুমুদ", "জবা", "গাঁদা", "গোলাপ", "বেলি", "জুঁই", "চামেলি", "মালতী", "রজনীগন্ধা", "কাঞ্চন", "চাঁপা", "টগর", "দোপাটি", "কাশফুল", "ঘেঁটু"],
    "Crop / grain": ["ধান", "আউশ", "আমন", "বোরো", "পাট", "নীল", "সর্ষে", "সরিষা", "গম", "যব", "মুগ", "মসুর", "কলাই", "আখ", "তিল", "ছোলা"],
    "Bird": ["দোয়েল", "শালিক", "চড়ুই", "কাক", "বক", "মাছরাঙা", "কোকিল", "বউ কথা কও", "ঘুঘু", "টিয়া", "ময়না", "বুলবুলি", "পানকৌড়ি", "শকুন", "চিল",
             "বাজ", "পেঁচা", "কাঠঠোকরা", "নীলকণ্ঠ", "ফিঙে", "হাঁড়িচাচা", "বাবুই", "শ্যামা", "দাহুক", "ডাহুক", "হাঁস", "বালিহাঁস", "সারস", "চখাচখি"],
    "Fish": ["রুই", "কাতলা", "মৃগেল", "কই", "মাগুর", "শিঙি", "শোল", "বোয়াল", "চিতল", "ইলিশ", "পুঁটি", "মৌরলা", "খয়রা", "চিংড়ি", "ট্যাংরা", "পাবদা", "ভেটকি",
             "পারশে", "বাটা", "খলসে", "চাঁদা", "চ্যাং", "ল্যাটা", "বাইম", "কালবোস", "আড়", "পাঙাস", "তেচোকো", "ফলুই"],
    "Insect": ["জোনাকি", "ঝিঁঝিঁ", "প্রজাপতি", "ফড়িং", "মৌমাছি", "ভিমরুল", "বোলতা", "পিঁপড়ে", "উইপোকা", "মশা", "মাছি", "গুবরে পোকা", "শুঁয়োপোকা", "ঘাসফড়িং"],
    "Mammal": ["শেয়াল", "শিয়াল", "বাঘ", "হরিণ", "বেজি", "খাটাশ", "ভাম", "বনবিড়াল", "কাঠবিড়ালি", "বাদুড়", "চামচিকে", "হনুমান", "বাঁদর", "শুয়োর", "ভোঁদড়", "শুশুক", "ইঁদুর", "ছুঁচো"],
    "Reptile / amphibian": ["গোখরো", "গোখুরা", "কেউটে", "ঢোঁড়া", "চন্দ্রবোড়া", "অজগর", "দাঁড়াশ", "হেলে", "কুমির", "কচ্ছপ", "গিরগিটি", "গোসাপ", "টিকটিকি", "ব্যাঙ", "কোলাব্যাঙ"],
    "Vehicle / boat": ["নৌকা", "নৌকো", "ডিঙি", "ডিঙা", "বজরা", "পানসি", "ভেলা", "লঞ্চ", "স্টিমার", "গরুর গাড়ি", "পালকি", "রিকশা", "টোটো", "সাইকেল", "বাস", "ট্রেন", "রেলগাড়ি"],
    "Festival / ritual": ["দুর্গাপুজো", "দুর্গাপূজা", "কালীপুজো", "লক্ষ্মীপুজো", "সরস্বতীপুজো", "রথযাত্রা", "দোল", "হোলি", "পৌষপার্বণ", "নবান্ন", "চড়ক", "গাজন",
                           "ঈদ", "মহরম", "শবেবরাত", "মেলা", "ব্রত", "ভাইফোঁটা", "জামাইষষ্ঠী", "বিয়ে", "শ্রাদ্ধ", "অন্নপ্রাশন"],
    "Money / measure / unit": ["টাকা", "আনা", "পয়সা", "সিকি", "আধুলি", "মোহর", "মণ", "সের", "ছটাক", "বিঘে", "বিঘা", "কাঠা", "ক্রোশ", "হাত", "গজ"],
    "Kinship term": ["মা", "বাবা", "দাদা", "দিদি", "বৌদি", "কাকা", "কাকিমা", "জেঠু", "জ্যাঠামশাই", "মামা", "মামি", "মাসি", "পিসি", "পিসিমা", "দাদু", "ঠাকুমা",
                     "দিদিমা", "জামাই", "বউমা", "বৌমা", "শ্বশুর", "শাশুড়ি", "ভাই", "বোন", "ছেলে", "মেয়ে", "নাতি", "নাতনি", "ভাইপো", "ভাগ্নে"],
    "Time / season / date": ["বৈশাখ", "জ্যৈষ্ঠ", "আষাঢ়", "শ্রাবণ", "ভাদ্র", "আশ্বিন", "কার্তিক", "অগ্রহায়ণ", "পৌষ", "মাঘ", "ফাল্গুন", "চৈত্র",
                             "গ্রীষ্ম", "বর্ষা", "শরৎ", "হেমন্ত", "শীত", "বসন্ত"],
    "Natural phenomenon / weather": ["বন্যা", "খরা", "ঝড়", "কালবৈশাখী", "জোয়ার", "ভাটা", "বান", "কুয়াশা", "শিলাবৃষ্টি", "মড়ক", "দুর্ভিক্ষ", "মন্বন্তর"],
}
