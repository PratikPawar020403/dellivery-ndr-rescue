"""Fixed reply templates across English, Hinglish, Hindi (Devanagari), and Tamil.
The LLM never writes customer-facing reply text (AC-22)."""

from __future__ import annotations

_SLOT_LABELS = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}


def _norm_lang(lang: str | None) -> str:
    if lang in ("en", "hinglish", "hi", "ta", "bilingual"):
        return lang
    return "en"


def _slot_word(slot: str, lang: str) -> str:
    ln = _norm_lang(lang)
    if ln == "bilingual":
        ln = "en"
    return _SLOT_LABELS.get(ln, _SLOT_LABELS["en"]).get(slot, slot)


_OPENERS = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "Hi, we tried delivering your COD order from {brand} but couldn't reach you. Which day and slot (morning, afternoon, or evening) works for re-delivery?",
        "hinglish": "Namaste! {brand} ka aapka COD order deliver karne ki koshish ki thi, par sampark nahi ho paya. Re-delivery ke liye kaunsa din aur slot (subah, dopahar ya shaam) theek rahega?",
        "hi": "नमस्ते! हम {brand} का आपका COD ऑर्डर डिलीवर करने आए थे, लेकिन संपर्क नहीं हो सका। दोबारा डिलीवरी के लिए कौन सा दिन और समय (सुबह, दोपहर या शाम) सही रहेगा?",
        "ta": "வணக்கம்! உங்கள் {brand} COD ஆர்டரை டெலிவரி செய்ய முயற்சித்தோம், ஆனால் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் டெலிவரி செய்ய எந்த நாள் மற்றும் நேரம் (காலை, மதியம் அல்லது மாலை) வசதியாக இருக்கும்?",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi, as requested we held your {brand} COD order for a later attempt. Please tell us the preferred day and slot (morning, afternoon, or evening) for delivery.",
        "hinglish": "Namaste! Aapke kehne par {brand} ka COD order aage ke liye roka hai. Kripya pasandeeda din aur slot (subah, dopahar ya shaam) bata dein.",
        "hi": "नमस्ते! आपके अनुरोध पर {brand} का COD ऑर्डर बाद की डिलीवरी के लिए रखा गया है। कृपया अपना पसंदीदा दिन और समय (सुबह, दोपहर या शाम) बताएं।",
        "ta": "வணக்கம்! உங்கள் வேண்டுகோளின்படி {brand} COD ஆர்டர் பின்னர் டெலிவரி செய்ய நிறுத்தி வைக்கப்பட்டுள்ளது. தயவுசெய்து விருப்பமான நாள் மற்றும் நேரத்தை (காலை, மதியம் அல்லது மாலை) தெரிவிக்கவும்.",
    },
    "ADDRESS_ISSUE": {
        "en": "Hi, we couldn't complete delivery of your {brand} order due to an address issue. Please share your house/flat number, area, landmark, and 6-digit pincode.",
        "hinglish": "Namaste! Address mein dikkat ki wajah se {brand} ka order deliver nahi ho paya. Kripya house/flat number, area, landmark aur 6-digit pincode bhej dein.",
        "hi": "नमस्ते! पते में समस्या के कारण आपका {brand} ऑर्डर डिलीवर नहीं हो सका। कृपया मकान/फ्लैट नंबर, इलाका, नज़दीकी पहचान (landmark) और 6 अंकों का पिनकोड भेजें।",
        "ta": "வணக்கம்! முகவரி சிக்கல் காரணமாக உங்கள் {brand} ஆர்டரை டெலிவரி செய்ய முடியவில்லை. தயவுசெய்து வீடு/பிளாட் எண், பகுதி, அடையாளம் மற்றும் 6 இலக்க பின்கோடை பகிரவும்.",
    },
    "COD_NOT_READY": {
        "en": "Hi, cash wasn't ready for your {brand} COD order. Would you like to switch to online prepaid payment instead, or schedule another slot?",
        "hinglish": "Namaste! {brand} ke COD order ke liye cash tayar nahi tha. Kya aap online prepaid payment karna chahenge ya koi aur delivery slot chahiye?",
        "hi": "नमस्ते! आपके {brand} COD ऑर्डर के लिए नकद तैयार नहीं था। क्या आप इसके बजाय ऑनलाइन प्रीपेड भुगतान करना चाहेंगे या कोई अन्य समय चुनना चाहेंगे?",
        "ta": "வணக்கம்! உங்கள் {brand} COD ஆர்டருக்கு ரொக்கம் தயாராக இல்லை. ஆன்லைனில் முன்பணம் செலுத்த விரும்புகிறீர்களா அல்லது வேறு நேரத்தில் டெலிவரி வேண்டுமா?",
    },
    "CUSTOMER_REFUSED": {
        "en": "Hi, our courier noted that your {brand} COD order was refused. Would you still like to receive this order, or should we cancel and return it?",
        "hinglish": "Namaste! Hamare courier ne note kiya ki {brand} ka order aapne lene se mana kiya hai. Kya aap yeh order lena chahte hain ya cancel karke wapas bhej dein?",
        "hi": "नमस्ते! हमारे डिलीवरी पार्टनर ने नोट किया कि {brand} का ऑर्डर लेने से मना कर दिया गया। क्या आप यह ऑर्डर लेना चाहते हैं या इसे रद्द करके वापस भेज दें?",
        "ta": "வணக்கம்! உங்கள் {brand} COD ஆர்டர் மறுக்கப்பட்டதாக குறிக்கப்பட்டுள்ளது. இந்த ஆர்டரை நீங்கள் இன்னும் பெற விரும்புகிறீர்களா அல்லது ரத்து செய்து திருப்பி அனுப்ப வேண்டுமா?",
    },
}


_FORMAL_OPENERS = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "Dear customer, delivery of your COD order from {brand} could not be completed as you were unreachable. Kindly specify your preferred date and slot (morning, afternoon, or evening).",
        "hinglish": "Priya grahak, {brand} ka aapka COD order sampark na ho pane ke karan deliver nahi ho saka. Kripya apna suvidhajanak din aur samay (subah, dopahar ya shaam) batayein.",
        "hi": "प्रिय ग्राहक, संपर्क न हो पाने के कारण आपके {brand} COD ऑर्डर की डिलीवरी पूरी नहीं हो सकी। कृपया अपना सुविधाजनक दिन और समय (सुबह, दोपहर या शाम) सूचित करें।",
        "ta": "அன்புள்ள வாடிக்கையாளரே, தொடர்பு கொள்ள முடியாததால் உங்கள் {brand} COD ஆர்டர் டெலிவரி செய்யப்படவில்லை. தயவுசெய்து விருப்பமான நாள் மற்றும் நேரத்தை (காலை, மதியம் அல்லது மாலை) தெரிவிக்கவும்.",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "Dear customer, your {brand} COD order has been placed on hold per your request. Kindly provide the date and slot (morning, afternoon, or evening) for re-delivery.",
        "hinglish": "Priya grahak, aapke anurodh par {brand} ka COD order rok diya gaya hai. Kripya punah delivery ke liye din aur samay (subah, dopahar ya shaam) pradan karein.",
        "hi": "प्रिय ग्राहक, आपके अनुरोध पर {brand} का COD ऑर्डर स्थगित रखा गया है। कृपया पुनः डिलीवरी हेतु दिन और समय (सुबह, दोपहर या शाम) प्रदान करें।",
        "ta": "அன்புள்ள வாடிக்கையாளரே, உங்கள் வேண்டுகோளின்படி {brand} COD ஆர்டர் நிறுத்தி வைக்கப்பட்டுள்ளது. மறு டெலிவரிக்கு நாள் மற்றும் நேரத்தை (காலை, மதியம் அல்லது மாலை) வழங்கவும்.",
    },
    "ADDRESS_ISSUE": {
        "en": "Dear customer, delivery of your {brand} order could not be completed due to an incomplete or incorrect address. Kindly share the house/flat number, area, landmark, and 6-digit pincode.",
        "hinglish": "Priya grahak, galat ya adhure pate ke karan {brand} ka order deliver nahi ho saka. Kripya makan/flat number, area, landmark aur 6-digit pincode pradan karein.",
        "hi": "प्रिय ग्राहक, अपूर्ण या गलत पते के कारण आपके {brand} ऑर्डर की डिलीवरी नहीं हो सकी। कृपया मकान/फ्लैट संख्या, क्षेत्र, पहचान चिह्न और 6 अंकों का पिनकोड साझा करें।",
        "ta": "அன்புள்ள வாடிக்கையாளரே, முழுமையற்ற அல்லது தவறான முகவரியால் உங்கள் {brand} ஆர்டர் டெலிவரி செய்யப்படவில்லை. தயவுசெய்து வீடு/பிளாட் எண், பகுதி, அடையாளம் மற்றும் 6 இலக்க பின்கோடை வழங்கவும்.",
    },
    "COD_NOT_READY": {
        "en": "Dear customer, payment was not ready upon delivery of your {brand} COD order. Kindly confirm whether you prefer to switch to online prepaid payment or schedule another delivery slot.",
        "hinglish": "Priya grahak, {brand} COD order ke samay bhugtan uplabdh nahi tha. Kripya batayein ki kya aap online prepaid bhugtan karna chahenge ya punah delivery ka samay chunein.",
        "hi": "प्रिय ग्राहक, आपके {brand} COD ऑर्डर की डिलीवरी के समय नकद भुगतान उपलब्ध नहीं था। कृपया पुष्टि करें कि आप ऑनलाइन प्रीपेड भुगतान करना चाहते हैं या अन्य डिलीवरी समय चुनना चाहते हैं।",
        "ta": "அன்புள்ள வாடிக்கையாளரே, உங்கள் {brand} COD ஆர்டருக்கு டெலிவரி நேரத்தில் பணம் தயாராக இல்லை. ஆன்லைன் முன்பண முறைக்கு மாற்ற விரும்புகிறீர்களா அல்லது வேறு நேரத்தைப் பதிவு செய்ய விரும்புகிறீர்களா என்பதைத் தெரிவிக்கவும்.",
    },
    "CUSTOMER_REFUSED": {
        "en": "Dear customer, our delivery partner recorded that your {brand} COD order was refused. Kindly confirm whether you wish to accept this order or proceed with cancellation and return.",
        "hinglish": "Priya grahak, hamare delivery partner ke anusaar {brand} COD order asweekar kar diya gaya tha. Kripya pushti karein ki kya aap order lena chahte hain ya radd karke wapas bhejna hai.",
        "hi": "प्रिय ग्राहक, हमारे डिलीवरी पार्टनर ने दर्ज किया कि {brand} COD ऑर्डर अस्वीकार कर दिया गया। कृपया पुष्टि करें कि आप यह ऑर्डर प्राप्त करना चाहते हैं या इसे रद्द कर वापस भेज दें।",
        "ta": "அன்புள்ள வாடிக்கையாளரே, உங்கள் {brand} COD ஆர்டர் மறுக்கப்பட்டதாகப் பதிவு செய்யப்பட்டுள்ளது. இந்த ஆர்டரைப் பெற விரும்புகிறீர்களா அல்லது ரத்து செய்து திருப்பி அனுப்ப வேண்டுமா என்பதை உறுதிப்படுத்தவும்.",
    },
}


def opener(reason_code: str, lang: str | None, brand: str = "Dellivery", tone: str = "friendly") -> str:
    ln = _norm_lang(lang)
    table = _FORMAL_OPENERS if tone == "formal" else _OPENERS
    bucket = table.get(reason_code, table["CUSTOMER_NOT_REACHABLE"])
    if ln == "bilingual":
        en_txt = bucket["en"].format(brand=brand)
        hi_txt = bucket["hi"].format(brand=brand)
        return f"{en_txt}\n{hi_txt}"
    return bucket.get(ln, bucket["en"]).format(brand=brand)


def confirm_reattempt(date_str: str, slot: str, lang: str) -> str:
    ln = _norm_lang(lang)
    sw = _slot_word(slot, ln)
    return {
        "en": f"Please confirm: should I book a re-attempt on {date_str} ({sw})? Reply Yes or No.",
        "hinglish": f"Kripya confirm karein: kya main {date_str} ko {sw} ka slot book kar doon? Haan ya Nahi likhein.",
        "hi": f"कृपया पुष्टि करें: क्या मैं {date_str} को {sw} के लिए दोबारा डिलीवरी बुक कर दूँ? हाँ या नहीं लिखें।",
        "ta": f"தயவுசெய்து உறுதிப்படுத்தவும்: {date_str} அன்று {sw} நேரத்தில் மீண்டும் டெலிவரி பதிவு செய்யட்டுமா? ஆம் அல்லது இல்லை என்று பதில் அளிக்கவும்.",
    }.get(ln, f"Please confirm: re-attempt on {date_str} ({sw})? Reply Yes or No.")


def confirm_address(line1: str, landmark: str, pincode: str, lang: str) -> str:
    ln = _norm_lang(lang)
    lm_part = f", {landmark}" if landmark else ""
    return {
        "en": f"Please confirm this updated address: {line1}{lm_part}, pincode {pincode}. Reply Yes or No.",
        "hinglish": f"Kripya yeh naya address confirm karein: {line1}{lm_part}, pincode {pincode}. Haan ya Nahi likhein.",
        "hi": f"कृपया इस नए पते की पुष्टि करें: {line1}{lm_part}, पिनकोड {pincode}। हाँ या नहीं लिखें।",
        "ta": f"தயவுசெய்து இந்த புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}{lm_part}, பின்கோடு {pincode}. ஆம் அல்லது இல்லை என்று பதில் அளிக்கவும்.",
    }.get(ln, f"Please confirm address: {line1}{lm_part}, pincode {pincode}. Reply Yes or No.")


def confirm_prepaid(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Please confirm: should I switch your order to online prepaid payment? Our system will send you the payment link. Reply Yes or No.",
        "hinglish": "Kripya confirm karein: kya main aapka order online prepaid mein badal doon? Hamara system aapko payment link bhej dega. Haan ya Nahi likhein.",
        "hi": "कृपया पुष्टि करें: क्या मैं आपके ऑर्डर को ऑनलाइन प्रीपेड भुगतान में बदल दूँ? हमारा सिस्टम आपको भुगतान लिंक भेजेगा। हाँ या नहीं लिखें।",
        "ta": "தயவுசெய்து உறுதிப்படுத்தவும்: உங்கள் ஆர்டரை ஆன்லைன் முன்பணம் செலுத்தும் முறைக்கு மாற்றட்டுமா? எங்கள் அமைப்பு கட்டண இணைப்பை அனுப்பும். ஆம் அல்லது இல்லை என்று பதில் அளிக்கவும்.",
    }.get(ln, "Please confirm switching to online prepaid payment. Reply Yes or No.")


def confirm_rto(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Please confirm: should I cancel this order and return it to the brand? Reply Yes or No.",
        "hinglish": "Kripya confirm karein: kya main yeh order cancel karke brand ko wapas bhej doon? Haan ya Nahi likhein.",
        "hi": "कृपया पुष्टि करें: क्या मैं इस ऑर्डर को रद्द करके वापस भेज दूँ? हाँ या नहीं लिखें।",
        "ta": "தயவுசெய்து உறுதிப்படுத்தவும்: இந்த ஆர்டரை ரத்து செய்து திருப்பி அனுப்பட்டுமா? ஆம் அல்லது இல்லை என்று பதில் அளிக்கவும்.",
    }.get(ln, "Please confirm cancelling and returning this order. Reply Yes or No.")


def done_reattempt(date_str: str, slot: str, lang: str) -> str:
    ln = _norm_lang(lang)
    sw = _slot_word(slot, ln)
    return {
        "en": f"Done! Your re-delivery is scheduled for {date_str} ({sw}). Thank you.",
        "hinglish": f"Ho gaya! Aapki re-delivery {date_str} ko {sw} ke liye book ho gayi hai. Dhanyavaad.",
        "hi": f"हो गया! आपकी दोबारा डिलीवरी {date_str} को {sw} के लिए बुक कर दी गई है। धन्यवाद।",
        "ta": f"முடிந்தது! உங்கள் மறு டெலிவரி {date_str} அன்று {sw} நேரத்தில் பதிவு செய்யப்பட்டது. நன்றி.",
    }.get(ln, f"Done! Re-delivery scheduled for {date_str} ({sw}).")


def done_address(line1: str, landmark: str, pincode: str, lang: str) -> str:
    ln = _norm_lang(lang)
    lm_part = f", {landmark}" if landmark else ""
    return {
        "en": f"Done! Your delivery address has been updated to {line1}{lm_part}, pincode {pincode}.",
        "hinglish": f"Ho gaya! Aapka address update ho gaya hai: {line1}{lm_part}, pincode {pincode}.",
        "hi": f"हो गया! आपका पता अपडेट हो गया है: {line1}{lm_part}, पिनकोड {pincode}।",
        "ta": f"முடிந்தது! உங்கள் முகவரி புதுப்பிக்கப்பட்டது: {line1}{lm_part}, பின்கோடு {pincode}.",
    }.get(ln, f"Done! Address updated to {line1}{lm_part}, pincode {pincode}.")


def done_prepaid(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Done! Your order has been switched to prepaid. Our system will send the payment link shortly.",
        "hinglish": "Ho gaya! Aapka order prepaid mein badal diya gaya hai. Hamara system jald hi payment link bhej dega.",
        "hi": "हो गया! आपका ऑर्डर प्रीपेड में बदल दिया गया है। हमारा सिस्टम जल्द ही भुगतान लिंक भेज देगा।",
        "ta": "முடிந்தது! உங்கள் ஆர்டர் முன்பணம் செலுத்தும் முறைக்கு மாற்றப்பட்டது. எங்கள் அமைப்பு விரைவில் கட்டண இணைப்பை அனுப்பும்.",
    }.get(ln, "Done! Your order is switched to prepaid. A payment link will be sent shortly.")


def done_rto(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Done. We have confirmed the return of this order. Thank you for letting us know.",
        "hinglish": "Ho gaya. Humne is order ki wapsi confirm kar di hai. Batane ke liye dhanyavaad.",
        "hi": "हो गया। हमने इस ऑर्डर की वापसी की पुष्टि कर दी है। जानकारी देने के लिए धन्यवाद।",
        "ta": "முடிந்தது. இந்த ஆர்டரை திருப்பி அனுப்புவது உறுதி செய்யப்பட்டது. தெரிவித்ததற்கு நன்றி.",
    }.get(ln, "Done. Return of this order has been confirmed.")


def ask_slot(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Please share a delivery day (within the next 3 days, excluding Sunday) and a slot: morning, afternoon, or evening.",
        "hinglish": "Kripya agle 3 din (Sunday chhodkar) mein se koi din aur slot batayein: subah, dopahar ya shaam.",
        "hi": "कृपया अगले 3 दिनों में से (रविवार छोड़कर) कोई दिन और समय बताएं: सुबह, दोपहर या शाम।",
        "ta": "தயவுசெய்து அடுத்த 3 நாட்களில் (ஞாயிற்றுக்கிழமை தவிர) ஒரு நாளையும் நேரத்தையும் (காலை, மதியம் அல்லது மாலை) பகிரவும்.",
    }.get(ln, "Please share a delivery day and slot (morning, afternoon, or evening).")


def invalid_date(reason: str, suggested_date: str, lang: str) -> str:
    ln = _norm_lang(lang)
    if reason == "sunday":
        return {
            "en": f"Sorry, we don't deliver on Sundays. The nearest available day is {suggested_date}. Which slot works (morning, afternoon, or evening)?",
            "hinglish": f"Maaf kijiye, Sunday ko delivery nahi hoti. Sabse paas wala din {suggested_date} hai. Kaunsa slot theek rahega (subah, dopahar ya shaam)?",
            "hi": f"क्षमा करें, रविवार को डिलीवरी नहीं होती। सबसे नज़दीकी उपलब्ध दिन {suggested_date} है। कौन सा समय सही रहेगा (सुबह, दोपहर या शाम)?",
            "ta": f"மன்னிக்கவும், ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. அருகிலுள்ள கிடைக்கும் நாள் {suggested_date}. எந்த நேரம் வசதி (காலை, மதியம் அல்லது மாலை)?",
        }.get(ln, f"Sorry, Sundays are unavailable. Nearest valid day is {suggested_date}.")
    return {
        "en": f"Sorry, that date is outside our delivery window (today to 3 days ahead, no Sundays). The nearest available day is {suggested_date}. Please pick morning, afternoon, or evening.",
        "hinglish": f"Maaf kijiye, yeh date delivery window se bahar hai. Sabse paas wala din {suggested_date} hai. Kripya subah, dopahar ya shaam chunein.",
        "hi": f"क्षमा करें, यह तारीख हमारी डिलीवरी अवधि के बाहर है। सबसे नज़दीकी उपलब्ध दिन {suggested_date} है। कृपया सुबह, दोपहर या शाम चुनें।",
        "ta": f"மன்னிக்கவும், அந்த தேதி டெலிவரி கால வரம்பிற்கு வெளியே உள்ளது. அருகிலுள்ள நாள் {suggested_date}. காலை, மதியம் அல்லது மாலையைத் தேர்ந்தெடுக்கவும்.",
    }.get(ln, f"Sorry, that date is unavailable. Nearest valid day is {suggested_date}.")


def ask_address(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Please send your full address in this format: house or flat number, area, near <landmark>, 6-digit pincode.",
        "hinglish": "Kripya apna poora address is format mein bhejein: house/flat number, area, <landmark> ke paas, 6-digit pincode.",
        "hi": "कृपया अपना पूरा पता इस रूप में भेजें: मकान/फ्लैट नंबर, इलाका, <landmark> के पास, 6 अंकों का पिनकोड।",
        "ta": "தயவுசெய்து உங்கள் முழு முகவரியை இந்த வடிவத்தில் அனுப்பவும்: வீடு/பிளாட் எண், பகுதி, <அடையாளம்> அருகில், 6 இலக்க பின்கோடு.",
    }.get(ln, "Please share house/flat number, area, near landmark, and 6-digit pincode.")


def invalid_pincode(pincode: str | None, lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "That pincode doesn't look valid. Please recheck and share a 6-digit pincode.",
        "hinglish": "Yeh pincode sahi nahi lag raha hai. Kripya dobara check karke 6-digit pincode bhejein.",
        "hi": "यह पिनकोड सही नहीं लग रहा है। कृपया जांचकर 6 अंकों का सही पिनकोड भेजें।",
        "ta": "அந்த பின்கோடு சரியாக தெரியவில்லை. தயவுசெய்து சரிபார்த்து 6 இலக்க பின்கோடை அனுப்பவும்.",
    }.get(ln, "Please recheck and share a valid 6-digit pincode.")


def unserviceable_pincode(pincode: str, lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Sorry, we do not deliver to that pincode. Please share another serviceable 6-digit pincode, or I can hand this over to our support team.",
        "hinglish": "Maaf kijiye, is pincode par hamari delivery service nahi hai. Kripya koi doosra 6-digit pincode bhejein, ya main ise support team ko de sakta hoon.",
        "hi": "क्षमा करें, इस पिनकोड पर हमारी सेवा उपलब्ध नहीं है। कृपया दूसरा सही 6 अंकों का पिनकोड भेजें, या मैं इसे सपोर्ट टीम को भेज सकता हूँ।",
        "ta": "மன்னிக்கவும், இந்த பின்கோடுக்கு எங்கள் சேவை இல்லை. தயவுசெய்து வேறு 6 இலக்க பின்கோடை பகிரவும், அல்லது இதை ஆதரவு குழுவிடம் ஒப்படைக்கலாம்.",
    }.get(ln, "Sorry, we do not deliver to that pincode. Please share another pincode.")


def action_not_allowed(action: str, lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "Sorry, that option is not available for this brand. Would you like to book a new delivery slot or speak to our support team?",
        "hinglish": "Maaf kijiye, yeh option is brand ke liye uplabdh nahi hai. Kya aap naya delivery slot book karna chahenge ya support team se baat karein?",
        "hi": "क्षमा करें, यह विकल्प इस ब्रांड के लिए उपलब्ध नहीं है। क्या आप नया डिलीवरी समय चुनना चाहेंगे या सपोर्ट टीम से बात करना चाहेंगे?",
        "ta": "மன்னிக்கவும், இந்த பிராண்டிற்கு அந்த விருப்பம் இல்லை. புதிய டெலிவரி நேரத்தை பதிவு செய்யவா அல்லது ஆதரவு குழுவைத் தொடர்பு கொள்ளவா?",
    }.get(ln, "Sorry, that option is not available for this brand.")


def rto_already_confirmed(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "This order's return has already been confirmed and cannot be changed here. Please reach out to our support team if you need further help.",
        "hinglish": "Is order ki wapsi pehle hi confirm ho chuki hai aur ab yahan badli nahi ja sakti. Zyada madad ke liye support team se sampark karein.",
        "hi": "इस ऑर्डर की वापसी पहले ही पक्की हो चुकी है और अब यहाँ बदली नहीं जा सकती। अधिक मदद के लिए कृपया सपोर्ट टीम से संपर्क करें।",
        "ta": "இந்த ஆர்டரின் திருப்பி அனுப்பும் செயல் ஏற்கனவே உறுதி செய்யப்பட்டுள்ளது. மேலும் உதவிக்கு ஆதரவு குழுவைத் தொடர்பு கொள்ளவும்.",
    }.get(ln, "This order's return is already confirmed and cannot be changed here.")


def reminder(reason_code: str, lang: str) -> str:
    ln = _norm_lang(lang)
    if ln == "bilingual":
        return "Gentle reminder: please reply to reschedule or update your order delivery.\nअनुस्मारक: कृपया अपने ऑर्डर की डिलीवरी के लिए उत्तर दें।"
    return {
        "en": "Gentle reminder: please reply so we can reschedule or update your delivery before it is returned.",
        "hinglish": "Chhota reminder: kripya reply karein taaki hum aapka order wapas jane se pehle sahi kar sakein.",
        "hi": "अनुस्मारक: कृपया उत्तर दें ताकि हम आपका ऑर्डर वापस जाने से पहले डिलीवरी ठीक कर सकें।",
        "ta": "நினைவூட்டல்: உங்கள் ஆர்டர் திருப்பி அனுப்பப்படுவதற்கு முன்பு டெலிவரியை சரிசெய்ய தயவுசெய்து பதில் அளிக்கவும்.",
    }.get(ln, "Gentle reminder: please reply to update your delivery.")


def abuse_close(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "I'm sorry for the frustration. I'll close this chat now. If you need help with your order, please contact our support team.",
        "hinglish": "Aapko hui pareshani ke liye maafi chahte hain. Main yeh chat ab band kar raha hoon. Madad ke liye kripya hamari support team se sampark karein.",
        "hi": "आपको हुई असुविधा के लिए क्षमा चाहते हैं। मैं यह चैट अभी बंद कर रहा हूँ। अधिक सहायता के लिए कृपया हमारी सपोर्ट टीम से संपर्क करें।",
        "ta": "உங்களுக்கு ஏற்பட்ட சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை இப்போது முடிக்கிறேன். மேலும் உதவிக்கு எங்கள் ஆதரவு குழுவைத் தொடர்பு கொள்ளவும்.",
    }.get(ln, "Sorry for the inconvenience. Closing this chat; please contact our support team for help.")


def off_topic(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "I can only help with your delivery. Please share a preferred slot, updated address, or whether you want the order.",
        "hinglish": "Main sirf aapki delivery mein madad kar sakta hoon. Kripya pasandeeda slot, naya address, ya order lena hai ya nahi yeh batayein.",
        "hi": "मैं केवल आपकी डिलीवरी में मदद कर सकता हूँ। कृपया पसंदीदा समय, सही पता, या ऑर्डर के बारे में बताएं।",
        "ta": "உங்கள் டெலிவரி தொடர்பாக மட்டுமே என்னால் உதவ முடியும். தயவுசெய்து விருப்பமான நேரம், புதிய முகவரி அல்லது ஆர்டர் வேண்டுமா என்பதைக் கூறவும்.",
    }.get(ln, "I can only help with your delivery. Please share a slot or updated address.")


def no_promise(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "I can't help with that request, but I can arrange a new delivery slot or confirm a return for your order.",
        "hinglish": "Main is maang mein madad nahi kar sakta, par aapke order ke liye naya delivery slot book ya return confirm kar sakta hoon.",
        "hi": "मैं इस अनुरोध में मदद नहीं कर सकता, लेकिन आपके ऑर्डर के लिए नई डिलीवरी का समय तय या वापसी पक्की कर सकता हूँ।",
        "ta": "இந்த கோரிக்கையில் என்னால் உதவ முடியாது, ஆனால் உங்கள் ஆர்டருக்கு புதிய டெலிவரி நேரத்தை பதிவு செய்ய அல்லது திருப்பி அனுப்ப உதவ முடியும்.",
    }.get(ln, "I can't help with that request, but I can arrange a new delivery slot or return.")


def opt_out_confirm(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "You have been opted out. We will not send you any more messages.",
        "hinglish": "Aapko opt-out kar diya gaya hai. Ab aapko koi aur message nahi aayega.",
        "hi": "आपको ऑप्ट-आउट कर दिया गया है। अब आपको कोई और संदेश नहीं भेजा जाएगा।",
        "ta": "நீங்கள் விலக்கப்பட்டுள்ளீர்கள். இனி உங்களுக்கு எந்த செய்தியும் அனுப்பப்படாது.",
    }.get(ln, "You have been opted out. You will not receive further messages.")


def write_problem(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "I received your confirmation, but our system could not verify the update right now. I've flagged this for our ops team to handle shortly.",
        "hinglish": "Aapka confirmation mil gaya, par hamara system abhi update verify nahi kar paya. Maine yeh ops team ko bhej diya hai.",
        "hi": "आपकी पुष्टि मिल गई है, लेकिन हमारा सिस्टम अभी अपडेट की पुष्टि नहीं कर सका। मैंने इसे हमारी ऑप्स टीम को भेज दिया है।",
        "ta": "உங்கள் உறுதிப்படுத்தல் கிடைத்தது, ஆனால் இப்போது புதுப்பிப்பை சரிபார்க்க முடியவில்லை. இதை எங்கள் குழுவினரிடம் ஒப்படைத்துள்ளேன்.",
    }.get(ln, "I received your confirmation, but could not verify the update yet. Flagged for our ops team.")


def guard_fallback(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "I can help reschedule your delivery, update your address, or confirm a return. How would you like to proceed?",
        "hinglish": "Main delivery reschedule, address update ya return confirm karne mein madad kar sakta hoon. Aap kaise aage badhna chahenge?",
        "hi": "मैं डिलीवरी समय बदलने, पता अपडेट करने या वापसी की पुष्टि करने में मदद कर सकता हूँ। आप कैसे आगे बढ़ना चाहेंगे?",
        "ta": "டெலிவரி நேரம் மாற்ற, முகவரியைப் புதுப்பிக்க அல்லது ஆர்டரை திருப்பி அனுப்ப உதவ முடியும். எப்படி தொடர விரும்புகிறீர்கள்?",
    }.get(ln, "I can help reschedule your delivery, update your address, or confirm a return.")


def who_are_you(brand: str, lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": f"Hi, this is Dellivery's automated delivery assistant reaching out about your COD order from {brand}. We can help reschedule delivery, update your address, or confirm a return.",
        "hinglish": f"Namaste! Main Dellivery ka automated delivery assistant hoon, aapke {brand} ke COD order ke baare mein message kar raha hoon. Hum delivery reschedule, address update ya return mein madad kar sakte hain.",
        "hi": f"नमस्ते! मैं Dellivery का डिलीवरी सहायक हूँ और आपके {brand} के COD ऑर्डर के संबंध में संपर्क कर रहा हूँ। हम डिलीवरी समय बदलने, पता अपडेट करने या वापसी में मदद कर सकते हैं।",
        "ta": f"வணக்கம்! நான் Dellivery டெலிவரி உதவியாளர். உங்கள் {brand} COD ஆர்டர் தொடர்பாகத் தொடர்பு கொள்கிறேன். டெலிவரி நேரம் மாற்ற, முகவரி புதுப்பிக்க அல்லது திருப்பி அனுப்ப உதவ முடியும்.",
    }.get(ln, f"Hi, this is Dellivery's delivery assistant for your {brand} COD order.")


def handoff_to_ops(lang: str) -> str:
    ln = _norm_lang(lang)
    return {
        "en": "I'm having trouble understanding your request, so I'm handing this over to our ops team. Someone will reach out to help you shortly.",
        "hinglish": "Main aapka request sahi se samajh nahi pa raha hoon, isliye ise hamari ops team ko de raha hoon. Woh jald hi aapse sampark karenge.",
        "hi": "मैं आपका अनुरोध ठीक से समझ नहीं पा रहा हूँ, इसलिए इसे हमारी ऑप्स टीम को भेज रहा हूँ। वे जल्द ही आपसे संपर्क करेंगे।",
        "ta": "உங்கள் கோரிக்கையைச் சரியாகப் புரிந்து கொள்ள முடியவில்லை, எனவே இதை எங்கள் குழுவினரிடம் ஒப்படைக்கிறேன். அவர்கள் விரைவில் தொடர்பு கொள்வார்கள்.",
    }.get(ln, "I'm handing this conversation over to our ops team to help you shortly.")


def unclear(reason_code: str, lang: str) -> str:
    ln = _norm_lang(lang)
    if reason_code == "ADDRESS_ISSUE":
        return ask_address(ln)
    if reason_code == "COD_NOT_READY":
        return {
            "en": "Would you like to pay online (prepaid) or schedule a new delivery slot?",
            "hinglish": "Kya aap online (prepaid) payment karna chahenge ya naya delivery slot chahiye?",
            "hi": "क्या आप ऑनलाइन (प्रीपेड) भुगतान करना चाहेंगे या नया डिलीवरी समय चुनना चाहेंगे?",
            "ta": "ஆன்லைனில் (முன்பணம்) செலுத்த விரும்புகிறீர்களா அல்லது புதிய டெலிவரி நேரம் வேண்டுமா?",
        }.get(ln, "Would you like to pay online or schedule a new slot?")
    if reason_code == "CUSTOMER_REFUSED":
        return {
            "en": "Please let me know if you want a new delivery slot or want to cancel and return this order.",
            "hinglish": "Kripya batayein kya aapko naya delivery slot chahiye ya order cancel karke wapas bhejna hai.",
            "hi": "कृपया बताएं कि क्या आप नया डिलीवरी समय चाहते हैं या ऑर्डर रद्द करके वापस भेजना चाहते हैं।",
            "ta": "புதிய டெலிவரி நேரம் வேண்டுமா அல்லது ஆர்டரை ரத்து செய்து திருப்பி அனுப்ப வேண்டுமா என்பதைத் தெரிவிக்கவும்.",
        }.get(ln, "Please tell me if you want a new slot or want to cancel and return.")
    return ask_slot(ln)
