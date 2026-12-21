"""Dictionary tagger terms (AGN-DOC-14 §3 stage 5): crop codes from the profile catalogue (AGN-DOC-08 reference
data) and the 22 disease classes of AGN-DOC-02 §4.2 / AGN-DOC-16."""

GLOSSARY: dict[str, dict[str, list[str]]] = {
    "crops": {
        "tomato": ["tomato", "tomatoes", "Solanum lycopersicum", "टमाटर", "ಟೊಮೆಟೊ", "టమాటా", "தக்காளி"],
        "onion": ["onion", "onions", "Allium cepa", "प्याज", "प्याज़", "ಈರುಳ್ಳಿ", "ఉల్లిపాయ", "வெங்காயம்"],
        "potato": ["potato", "potatoes", "Solanum tuberosum", "आलू", "ಆಲೂಗಡ್ಡೆ", "బంగాళాదుంప", "உருளைக்கிழங்கு"],
        "rice": ["rice", "paddy", "Oryza sativa", "धान", "चावल", "ಭತ್ತ", "వరి", "நெல்"],
        "maize": ["maize", "corn", "Zea mays", "मक्का", "ಮೆಕ್ಕೆಜೋಳ", "మొక్కజొన్న", "மக்காச்சோளம்"],
        "wheat": ["wheat", "Triticum aestivum", "गेहूं", "गेहूँ", "ಗೋಧಿ", "గోధుమ", "கோதுமை"],
    },
    "diseases": {
        "TOMATO__BACTERIAL_SPOT": ["bacterial spot", "Xanthomonas vesicatoria", "Xanthomonas euvesicatoria"],
        "TOMATO__EARLY_BLIGHT": ["early blight of tomato", "tomato early blight", "Alternaria solani", "Alternaria linariae",
                                 "अगेती झुलसा"],
        "TOMATO__LATE_BLIGHT": ["late blight of tomato", "tomato late blight", "पछेती झुलसा"],
        "TOMATO__LEAF_MOLD": ["leaf mold", "leaf mould", "Passalora fulva", "Fulvia fulva", "Cladosporium fulvum"],
        "TOMATO__SEPTORIA_LEAF_SPOT": ["septoria leaf spot", "Septoria lycopersici"],
        "TOMATO__YELLOW_LEAF_CURL_VIRUS": ["yellow leaf curl", "leaf curl virus", "TYLCV", "ToLCV", "पत्ती मरोड़"],
        "TOMATO__MOSAIC_VIRUS": ["tomato mosaic", "mosaic virus", "ToMV", "TMV"],
        "POTATO__EARLY_BLIGHT": ["early blight of potato", "potato early blight"],
        "POTATO__LATE_BLIGHT": ["late blight of potato", "potato late blight", "Phytophthora infestans"],
        "MAIZE__COMMON_RUST": ["common rust", "Puccinia sorghi"],
        "MAIZE__NORTHERN_LEAF_BLIGHT": ["northern leaf blight", "turcicum leaf blight", "Exserohilum turcicum",
                                        "Setosphaeria turcica"],
        "MAIZE__GRAY_LEAF_SPOT": ["gray leaf spot", "grey leaf spot", "Cercospora zeae-maydis"],
        "RICE__BACTERIAL_LEAF_BLIGHT": ["bacterial leaf blight", "bacterial blight of rice", "Xanthomonas oryzae"],
        "RICE__BROWN_SPOT": ["brown spot", "Bipolaris oryzae", "Helminthosporium oryzae", "Cochliobolus miyabeanus"],
        "RICE__LEAF_BLAST": ["leaf blast", "rice blast", "blast disease", "Magnaporthe oryzae", "Pyricularia oryzae",
                             "झोंका"],
        "WHEAT__BROWN_RUST": ["brown rust", "leaf rust of wheat", "wheat leaf rust", "Puccinia triticina",
                              "भूरा रतुआ"],
        "WHEAT__YELLOW_RUST": ["yellow rust", "stripe rust", "Puccinia striiformis", "पीला रतुआ"],
        "TOMATO__HEALTHY": [], "POTATO__HEALTHY": [], "MAIZE__HEALTHY": [], "RICE__HEALTHY": [], "WHEAT__HEALTHY": [],
    },
}
