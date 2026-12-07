"""Words for generating recording scripts: kirana items with their English,
romanised-Hindi and Devanagari names, plus numbers, units and connectors."""

# (english, hindi_roman, hindi_devanagari, units that make sense)
ITEMS = [
    ("sugar", "cheeni", "चीनी", ("kilo",)), ("wheat flour", "atta", "आटा", ("kilo",)),
    ("rice", "chawal", "चावल", ("kilo",)), ("toor dal", "arhar dal", "अरहर दाल", ("kilo",)),
    ("moong dal", "moong dal", "मूंग दाल", ("kilo",)), ("chana dal", "chana dal", "चना दाल", ("kilo",)),
    ("rajma", "rajma", "राजमा", ("kilo",)), ("chickpeas", "kabuli chana", "काबुली चना", ("kilo",)),
    ("salt", "namak", "नमक", ("packet", "kilo")), ("turmeric powder", "haldi", "हल्दी", ("packet",)),
    ("red chilli powder", "lal mirch", "लाल मिर्च", ("packet",)), ("cumin", "jeera", "जीरा", ("packet",)),
    ("gram flour", "besan", "बेसन", ("kilo", "packet")), ("semolina", "sooji", "सूजी", ("kilo", "packet")),
    ("refined flour", "maida", "मैदा", ("kilo", "packet")), ("jaggery", "gud", "गुड़", ("kilo",)),
    ("mustard oil", "sarson ka tel", "सरसों का तेल", ("litre", "packet")), ("ghee", "ghee", "घी", ("kilo", "packet")),
    ("tea", "chai patti", "चायपत्ती", ("packet", "kilo")), ("coffee", "coffee", "कॉफी", ("packet",)),
    ("milk", "doodh", "दूध", ("litre", "packet")), ("curd", "dahi", "दही", ("packet", "kilo")),
    ("butter", "makkhan", "मक्खन", ("packet",)), ("paneer", "paneer", "पनीर", ("packet", "kilo")),
    ("bread", "bread", "ब्रेड", ("packet",)), ("eggs", "ande", "अंडे", ("dozen",)),
    ("potato", "aloo", "आलू", ("kilo",)), ("onion", "pyaaz", "प्याज़", ("kilo",)),
    ("tomato", "tamatar", "टमाटर", ("kilo",)), ("Parle-G biscuits", "Parle-G biscuit", "पारले जी बिस्कुट", ("packet",)),
    ("Maggi noodles", "Maggi", "मैगी", ("packet",)), ("namkeen", "namkeen", "नमकीन", ("packet",)),
    ("chips", "chips", "चिप्स", ("packet",)), ("chocolate", "chocolate", "चॉकलेट", ("piece", "packet")),
    ("toothpaste", "toothpaste", "टूथपेस्ट", ("piece",)), ("shampoo", "shampoo", "शैम्पू", ("packet", "piece")),
    ("bathing soap", "nahane ka sabun", "नहाने का साबुन", ("piece",)), ("detergent powder", "surf", "सर्फ", ("packet", "kilo")),
    ("matchbox", "machis", "माचिस", ("piece", "packet")), ("incense sticks", "agarbatti", "अगरबत्ती", ("packet",)),
    ("oats", "oats", "ओट्स", ("packet",)), ("cornflakes", "cornflakes", "कॉर्नफ्लेक्स", ("packet",)),
    ("cold drink", "cold drink", "कोल्ड ड्रिंक", ("bottle",)), ("mineral water", "paani ki bottle", "पानी की बोतल", ("bottle",)),
]

# number -> (english word, hindi roman, hindi devanagari)
NUMBERS = {
    1: ("one", "ek", "एक"), 2: ("two", "do", "दो"), 3: ("three", "teen", "तीन"), 4: ("four", "chaar", "चार"),
    5: ("five", "paanch", "पाँच"), 6: ("six", "chhe", "छह"), 10: ("ten", "das", "दस"),
    0.5: ("half", "aadha", "आधा"), 1.5: ("one and a half", "dedh", "डेढ़"), 2.5: ("two and a half", "dhai", "ढाई"),
}

# unit -> (english singular, english plural, hindi roman, hindi devanagari)
UNITS = {
    "kilo": ("kilo", "kilos", "kilo", "किलो"), "packet": ("packet", "packets", "packet", "पैकेट"),
    "litre": ("litre", "litres", "litre", "लीटर"), "dozen": ("dozen", "dozen", "darjan", "दर्जन"),
    "piece": ("piece", "pieces", "piece", "पीस"), "bottle": ("bottle", "bottles", "bottle", "बोतल"),
}

# (roman, devanagari)
AND = ("aur", "और")
THEN = ("phir", "फिर")
PREFIX = [("bhaiya", "भैया"), ("", "")]
SUFFIX = [("dena", "देना"), ("chahiye", "चाहिए"), ("", "")]
