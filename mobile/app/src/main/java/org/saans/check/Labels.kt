package org.saans.check

// Bilingual display copy from frontend/src/labels.ts.
val facts = mapOf(
    "weight_kg" to ("वज़न (किलो)" to "Weight (kg)"),
    "temp_c" to ("तापमान (°C)" to "Temperature (°C)"),
    "spo2" to ("ऑक्सीजन (SpO2 %)" to "Oxygen (SpO2 %)"),
    "breath_rate" to ("साँस प्रति मिनट" to "Breaths per minute"),
    "cough_days" to ("खांसी कितने दिन से" to "Days of cough"),
    "chest_indrawing" to ("छाती का अंदर धँसना" to "Chest indrawing"),
    "danger_signs.cannot_drink_or_feed" to ("दूध/पानी नहीं पी पा रहा" to "Cannot drink or breastfeed"),
    "danger_signs.vomits_everything" to ("सब कुछ उल्टी कर देता है" to "Vomits everything"),
    "danger_signs.convulsions" to ("झटके / दौरे" to "Convulsions (fits)"),
    "danger_signs.lethargic_or_unconscious" to ("बहुत सुस्त या बेहोश" to "Lethargic or unconscious"),
    "danger_signs.stridor_when_calm" to ("शांत होने पर साँस अंदर लेते समय कर्कश आवाज़" to "Stridor when calm"),
    "danger_signs.severe_malnutrition" to ("गंभीर कुपोषण" to "Severe malnutrition"),
    "red_flags.gasping_or_irregular_breathing" to ("हाँफना या रुक-रुक कर साँस" to "Gasping or irregular breathing"),
    "red_flags.cold_hands_and_feet" to ("ठंडे हाथ-पैर" to "Cold hands and feet"),
    "red_flags.altered_sensorium" to ("होश में बदलाव" to "Altered consciousness"),
    "red_flags.cyanosis" to ("होंठ/जीभ नीले" to "Blue lips or tongue"),
    "infant_signs.abnormal_temperature" to ("बुखार या शरीर ठंडा (2 महीने से छोटा)" to "Fever or low temperature (under 2 months)"),
    "infant_signs.reduced_movement" to ("कम हिलता-डुलता है (2 महीने से छोटा)" to "Reduced movement (under 2 months)")
)
val classes = mapOf(
    "REFER_URGENT" to ("तुरंत बड़े अस्पताल भेजें" to "Refer urgently"),
    "REFER_NOW" to ("अभी अस्पताल भेजें" to "Refer now"),
    "TREAT" to ("इलाज करें और फ़ॉलो-अप" to "Treat and follow up"),
    "HOME_CARE" to ("घर पर देखभाल" to "Home care"),
    "REFER_EVAL" to ("जाँच के लिए भेजें" to "Refer for evaluation"),
    "OUT_OF_SCOPE" to ("इस जाँच के दायरे से बाहर" to "Out of scope")
)
val caregiverFields = setOf("cough_days", "danger_signs.cannot_drink_or_feed", "danger_signs.vomits_everything", "danger_signs.convulsions")
