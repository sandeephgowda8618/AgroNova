-- Reference data for profile-service (RC-003). Crop scope: PRD §4.4 (market) and AGN-DOC-16 classes (disease).
-- agmarknet_commodity_id: AGMARKNET commodity codes for the six market commodities.
INSERT INTO crops (code, names, in_disease_scope, in_market_scope, agmarknet_commodity_id) VALUES
 ('tomato',    '{"en":"Tomato","hi":"टमाटर","kn":"ಟೊಮೆಟೊ","te":"టమాటా","ta":"தக்காளி"}', true,  true,  78),
 ('onion',     '{"en":"Onion","hi":"प्याज","kn":"ಈರುಳ್ಳಿ","te":"ఉల్లిపాయ","ta":"வெங்காயம்"}', false, true,  23),
 ('potato',    '{"en":"Potato","hi":"आलू","kn":"ಆಲೂಗಡ್ಡೆ","te":"బంగాళాదుంప","ta":"உருளைக்கிழங்கு"}', true,  true,  24),
 ('rice',      '{"en":"Paddy (rice)","hi":"धान","kn":"ಭತ್ತ","te":"వరి","ta":"நெல்"}', true,  true,  2),
 ('maize',     '{"en":"Maize","hi":"मक्का","kn":"ಮೆಕ್ಕೆಜೋಳ","te":"మొక్కజొన్న","ta":"மக்காச்சோளம்"}', true,  true,  4),
 ('wheat',     '{"en":"Wheat","hi":"गेहूं","kn":"ಗೋಧಿ","te":"గోధుమ","ta":"கோதுமை"}', true,  true,  1),
 ('ragi',      '{"en":"Ragi (finger millet)","hi":"रागी","kn":"ರಾಗಿ","te":"రాగి","ta":"கேழ்வரகு"}', false, false, NULL),
 ('sugarcane', '{"en":"Sugarcane","hi":"गन्ना","kn":"ಕಬ್ಬು","te":"చెరకు","ta":"கரும்பு"}', false, false, NULL),
 ('cotton',    '{"en":"Cotton","hi":"कपास","kn":"ಹತ್ತಿ","te":"పత్తి","ta":"பருத்தி"}', false, false, NULL),
 ('groundnut', '{"en":"Groundnut","hi":"मूंगफली","kn":"ಕಡಲೆಕಾಯಿ","te":"వేరుశనగ","ta":"நிலக்கடலை"}', false, false, NULL),
 ('chilli',    '{"en":"Chilli","hi":"मिर्च","kn":"ಮೆಣಸಿನಕಾಯಿ","te":"మిరప","ta":"மிளகாய்"}', false, false, NULL);

-- Karnataka districts; centroid = district headquarters (approximate, sufficient for distance ordering).
INSERT INTO districts (code, state_code, names, centroid)
SELECT code, 'KA', jsonb_build_object('en', en, 'kn', kn), ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography
FROM (VALUES
 ('KA-BGK', 'Bagalkot', 'ಬಾಗಲಕೋಟೆ', 16.18, 75.70), ('KA-BLR', 'Ballari', 'ಬಳ್ಳಾರಿ', 15.14, 76.92),
 ('KA-BGM', 'Belagavi', 'ಬೆಳಗಾವಿ', 15.85, 74.50), ('KA-BLU', 'Bengaluru Urban', 'ಬೆಂಗಳೂರು ನಗರ', 12.97, 77.59),
 ('KA-BLRR', 'Bengaluru Rural', 'ಬೆಂಗಳೂರು ಗ್ರಾಮಾಂತರ', 13.29, 77.54), ('KA-BDR', 'Bidar', 'ಬೀದರ್', 17.91, 77.52),
 ('KA-CMN', 'Chamarajanagar', 'ಚಾಮರಾಜನಗರ', 11.93, 76.94), ('KA-CKB', 'Chikkaballapur', 'ಚಿಕ್ಕಬಳ್ಳಾಪುರ', 13.43, 77.73),
 ('KA-CKM', 'Chikkamagaluru', 'ಚಿಕ್ಕಮಗಳೂರು', 13.32, 75.77), ('KA-CTA', 'Chitradurga', 'ಚಿತ್ರದುರ್ಗ', 14.23, 76.40),
 ('KA-DKA', 'Dakshina Kannada', 'ದಕ್ಷಿಣ ಕನ್ನಡ', 12.87, 74.84), ('KA-DVG', 'Davanagere', 'ದಾವಣಗೆರೆ', 14.46, 75.92),
 ('KA-DWD', 'Dharwad', 'ಧಾರವಾಡ', 15.46, 75.01), ('KA-GDG', 'Gadag', 'ಗದಗ', 15.43, 75.63),
 ('KA-HSN', 'Hassan', 'ಹಾಸನ', 13.00, 76.10), ('KA-HVR', 'Haveri', 'ಹಾವೇರಿ', 14.79, 75.40),
 ('KA-KLB', 'Kalaburagi', 'ಕಲಬುರಗಿ', 17.33, 76.83), ('KA-KDG', 'Kodagu', 'ಕೊಡಗು', 12.42, 75.74),
 ('KA-KLR', 'Kolar', 'ಕೋಲಾರ', 13.14, 78.13), ('KA-KPL', 'Koppal', 'ಕೊಪ್ಪಳ', 15.35, 76.15),
 ('KA-MDY', 'Mandya', 'ಮಂಡ್ಯ', 12.52, 76.90), ('KA-MYS', 'Mysuru', 'ಮೈಸೂರು', 12.30, 76.64),
 ('KA-RCR', 'Raichur', 'ರಾಯಚೂರು', 16.20, 77.36), ('KA-RMN', 'Ramanagara', 'ರಾಮನಗರ', 12.72, 77.28),
 ('KA-SMG', 'Shivamogga', 'ಶಿವಮೊಗ್ಗ', 13.93, 75.57), ('KA-TMK', 'Tumakuru', 'ತುಮಕೂರು', 13.34, 77.10),
 ('KA-UDP', 'Udupi', 'ಉಡುಪಿ', 13.34, 74.75), ('KA-UKA', 'Uttara Kannada', 'ಉತ್ತರ ಕನ್ನಡ', 14.80, 74.13),
 ('KA-VJP', 'Vijayapura', 'ವಿಜಯಪುರ', 16.83, 75.71), ('KA-YDG', 'Yadgir', 'ಯಾದಗಿರಿ', 16.77, 77.14),
 ('KA-VJN', 'Vijayanagara', 'ವಿಜಯನಗರ', 15.27, 76.39)
) AS d(code, en, kn, lat, lon);
