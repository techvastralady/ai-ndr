"""Synthetic, labelled customer replies for NDR calls (text). Used to build and test intent detection (Phase 6).

IMPORTANT: written by an AI from templates. It is a starting point, not ground truth: native Hindi speakers
should review it, and real (consented) call transcripts will be needed to measure real accuracy.

Scope (owner decision 2026-12-22): Hindi, English and Hinglish only. Active styles: hi (Devanagari), hi_latn
(romanised Hinglish), en, mix_hi_en (Devanagari + English words). The Gujarati templates (gu, gu_latn, mix_gu_en)
are kept below but are NOT generated; re-enable them only if Gujarati comes back into scope and a native speaker
has reviewed them. Every record carries intent + slots + difficulty + a stable split.
"""

import hashlib
from typing import Any

STYLE_META: dict[str, tuple[str, str, bool]] = {  # style -> (language, script, code_switched)
    "hi": ("hi", "devanagari", False),
    "hi_latn": ("hi", "latin", False),
    "gu": ("gu", "gujarati", False),
    "gu_latn": ("gu", "latin", False),
    "en": ("en", "latin", False),
    "mix_hi_en": ("hi", "mixed", True),
    "mix_gu_en": ("gu", "mixed", True),
}

# (expression, slots). "kal" means tomorrow in this context (it can also mean yesterday).
DATES: dict[str, list[tuple[str, dict[str, Any]]]] = {
    "hi": [
        ("कल", {"day_offset": 1}),
        ("परसों", {"day_offset": 2}),
        ("सोमवार को", {"weekday": "monday"}),
        ("शनिवार को", {"weekday": "saturday"}),
        ("25 तारीख को", {"day_of_month": 25}),
        ("अगले हफ्ते", {"relative": "next_week"}),
    ],
    "hi_latn": [
        ("kal", {"day_offset": 1}),
        ("parso", {"day_offset": 2}),
        ("Monday ko", {"weekday": "monday"}),
        ("shanivaar ko", {"weekday": "saturday"}),
        ("25 tarikh ko", {"day_of_month": 25}),
        ("agle hafte", {"relative": "next_week"}),
    ],
    "gu": [
        ("કાલે", {"day_offset": 1}),
        ("પરમ દિવસે", {"day_offset": 2}),
        ("સોમવારે", {"weekday": "monday"}),
        ("શનિવારે", {"weekday": "saturday"}),
        ("25 તારીખે", {"day_of_month": 25}),
        ("આવતા અઠવાડિયે", {"relative": "next_week"}),
    ],
    "gu_latn": [
        ("kale", {"day_offset": 1}),
        ("param divase", {"day_offset": 2}),
        ("somvare", {"weekday": "monday"}),
        ("shanivare", {"weekday": "saturday"}),
        ("25 tarikhe", {"day_of_month": 25}),
    ],
    "en": [
        ("tomorrow", {"day_offset": 1}),
        ("the day after tomorrow", {"day_offset": 2}),
        ("on Monday", {"weekday": "monday"}),
        ("on Saturday", {"weekday": "saturday"}),
        ("on the 25th", {"day_of_month": 25}),
        ("next week", {"relative": "next_week"}),
    ],
    "mix_hi_en": [
        ("tomorrow", {"day_offset": 1}),
        ("कल", {"day_offset": 1}),
        ("Monday को", {"weekday": "monday"}),
        ("weekend पे", {"relative": "weekend"}),
    ],
    "mix_gu_en": [
        ("tomorrow", {"day_offset": 1}),
        ("કાલે", {"day_offset": 1}),
        ("Monday એ", {"weekday": "monday"}),
        ("weekend માં", {"relative": "weekend"}),
    ],
}

T: dict[str, dict[str, list[str]]] = {
    "CUSTOMER_CONFIRMED_DELIVERY": {
        "hi": ["हाँ, दोबारा भेज दीजिए, मैं घर पर रहूँगा।", "हाँ जी, फिर से डिलीवरी कर दो।", "ठीक है, भेज दो।"],
        "hi_latn": [
            "Haan, phir se bhej do, main ghar pe hoon.",
            "Haan ji, dobara delivery kar dijiye.",
            "Theek hai bhej do.",
        ],
        "gu": ["હા, ફરીથી મોકલી દો, હું ઘરે જ છું.", "હા, ડિલિવરી ફરી કરી દો.", "બરાબર, મોકલી આપો."],
        "gu_latn": ["Ha, farithi mokli do, hu ghare j chu.", "Haa, delivery fari kari do.", "Barabar, mokli aapo."],
        "en": [
            "Yes, please deliver it again, I'll be home.",
            "Sure, send it again.",
            "Okay, please re-attempt the delivery.",
        ],
        "mix_hi_en": ["हाँ, please दोबारा deliver कर दो।", "Yes yes, भेज दो, मैं available हूँ।"],
        "mix_gu_en": ["હા, please ફરીથી deliver કરી દો.", "Yes, મોકલી દો, હું available છું."],
    },
    "RESCHEDULE_DELIVERY": {
        "hi": ["{date} भेज दीजिए।", "{date} डिलीवरी कर देना, आज मैं बाहर हूँ।", "आज नहीं, {date} आना।"],
        "hi_latn": ["{date} bhej dena.", "{date} delivery kar dena, aaj main bahar hoon.", "Aaj nahi, {date} aana."],
        "gu": ["{date} મોકલજો.", "આજે નહીં, {date} ડિલિવરી કરજો.", "{date} આવજો, આજે હું બહાર છું."],
        "gu_latn": ["{date} moklajo.", "Aaje nahi, {date} delivery karjo."],
        "en": ["Please deliver it {date}.", "Not today, can you come {date}?", "{date} works better for me."],
        "mix_hi_en": ["{date} deliver कर देना please।", "आज नहीं, {date} try करो।"],
        "mix_gu_en": ["{date} deliver કરી દેજો.", "આજે નહીં, {date} try કરજો."],
    },
    "DELIVERY_REFUSED": {
        "hi": ["मुझे नहीं चाहिए, वापस ले जाओ।", "यह ऑर्डर नहीं लेना है।"],
        "hi_latn": ["Mujhe nahi chahiye, wapas le jao.", "Ye order nahi lena hai."],
        "gu": ["મારે નથી જોઈતું, પાછું લઈ જાઓ.", "આ ઓર્ડર નથી લેવો."],
        "gu_latn": ["Mare nathi joitu, pachhu lai jao.", "Aa order nathi levo."],
        "en": ["I don't want it anymore, please take it back.", "I'm not accepting this parcel."],
        "mix_hi_en": ["मुझे ये product नहीं चाहिए।", "Parcel return कर दो, नहीं लेना।"],
        "mix_gu_en": ["મારે આ parcel નથી જોઈતું.", "Parcel return કરી દો, નથી લેવું."],
    },
    "CUSTOMER_CANCEL_REQUEST": {
        "hi": ["ऑर्डर कैंसल कर दो, पैसे वापस चाहिए।", "मुझे यह ऑर्डर रद्द करना है।"],
        "hi_latn": ["Order cancel kar do, refund chahiye.", "Mujhe ye order cancel karna hai."],
        "gu": ["ઓર્ડર કેન્સલ કરી દો, પૈસા પાછા જોઈએ.", "મારે આ ઓર્ડર રદ કરવો છે."],
        "gu_latn": ["Order cancel kari do, refund joie.", "Mare aa order cancel karvo che."],
        "en": ["Please cancel my order and refund me.", "I want to cancel this order."],
        "mix_hi_en": ["Order cancel करना है, refund process कर दो।"],
        "mix_gu_en": ["Order cancel કરવો છે, refund process કરી દો."],
    },
    "ADDRESS_ISSUE": {
        "hi": ["मेरा पता गलत लिखा है, फ्लैट नंबर 302 है।", "लैंडमार्क जोड़ दो, हनुमान मंदिर के पास।"],
        "hi_latn": [
            "Address galat hai, flat number 302, Shanti Apartment.",
            "Landmark daal do, Hanuman mandir ke paas.",
        ],
        "gu": ["સરનામું ખોટું છે, ફ્લેટ નંબર 302 છે.", "લેન્ડમાર્ક ઉમેરો, રામજી મંદિર પાસે."],
        "gu_latn": ["Sarnamu khotu che, flat number 302 che.", "Landmark umero, Ramji mandir pase."],
        "en": ["The address is wrong, it's flat 302, Shanti Apartments.", "Please add the landmark, near the temple."],
        "mix_hi_en": [
            "Address update करना है, नया pincode 380015 है।",
            "Delivery boy को location नहीं मिली, landmark add करो।",
        ],
        "mix_gu_en": ["નવું address છે, pincode 395007.", "Delivery boy ને location ના મળ્યું, landmark add કરો."],
    },
    "ALREADY_DELIVERED": {
        "hi": ["पार्सल तो मुझे मिल गया है।", "ये तो कल ही आ गया था।"],
        "hi_latn": ["Parcel to mil gaya hai.", "Ye to kal hi aa gaya tha."],
        "gu": ["પાર્સલ તો મળી ગયું છે.", "એ તો કાલે જ આવી ગયું હતું."],
        "gu_latn": ["Parcel to mali gayu che.", "E to kale j aavi gayu hatu."],
        "en": ["I already received the parcel.", "It was delivered yesterday, I have it."],
        "mix_hi_en": ["Already deliver हो गया है, मिल गया।"],
        "mix_gu_en": ["Already deliver થઈ ગયું છે, મળી ગયું."],
    },
    "REQUEST_CALLBACK": {
        "hi": ["अभी व्यस्त हूँ, शाम को फोन करना।", "एक घंटे बाद कॉल कीजिए।"],
        "hi_latn": ["Abhi busy hoon, shaam ko call karna.", "Ek ghante baad call karo."],
        "gu": ["અત્યારે વ્યસ્ત છું, સાંજે ફોન કરજો.", "એક કલાક પછી ફોન કરો."],
        "gu_latn": ["Atyare busy chu, sanje phone karjo.", "Ek kalak pachhi phone karo."],
        "en": ["I'm busy right now, call me back in the evening.", "Can you call me after an hour?"],
        "mix_hi_en": ["अभी meeting में हूँ, बाद में call करो।"],
        "mix_gu_en": ["અત્યારે meeting માં છું, પછી call કરજો."],
    },
    "CUSTOMER_UNAVAILABLE": {
        "hi": ["वो घर पर नहीं हैं, बाहर गए हैं।", "मैं शहर से बाहर हूँ।"],
        "hi_latn": ["Wo ghar pe nahi hain, bahar gaye hain.", "Main shehar se bahar hoon."],
        "gu": ["એ ઘરે નથી, બહાર ગયા છે.", "હું શહેરની બહાર છું."],
        "gu_latn": ["E ghare nathi, bahar gaya che.", "Hu shaher ni bahar chu."],
        "en": ["He's not at home right now.", "I'm out of town."],
        "mix_hi_en": ["मैं out of station हूँ।"],
        "mix_gu_en": ["હું out of station છું."],
    },
    "HUMAN_AGENT_REQUIRED": {
        "hi": ["किसी इंसान से बात कराओ।", "कस्टमर केयर से बात करनी है।"],
        "hi_latn": ["Kisi insaan se baat karao.", "Customer care se baat karni hai."],
        "gu": ["કોઈ માણસ સાથે વાત કરાવો.", "કસ્ટમર કેર સાથે વાત કરવી છે."],
        "gu_latn": ["Koi manas sathe vaat karavo.", "Customer care sathe vaat karvi che."],
        "en": ["Can I talk to a real person?", "Connect me to customer care."],
        "mix_hi_en": ["Agent से बात करवाओ please।"],
        "mix_gu_en": ["Agent સાથે વાત કરાવો please."],
    },
    "UNKNOWN_INTENT": {
        "hi": ["क्या? कौन बोल रहा है?", "हम्म..."],
        "hi_latn": ["Kya? Kaun bol raha hai?", "Hmm..."],
        "gu": ["શું? કોણ બોલે છે?", "હમ્મ..."],
        "gu_latn": ["Shu? Kon bole che?"],
        "en": ["Sorry, what is this about?", "Hello? Hello?"],
        "mix_hi_en": ["Sorry, कौन?"],
        "mix_gu_en": ["Sorry, કોણ?"],
    },
}

# Hand-written hard cases: negation, self-correction, several cues at once, numbers, hedging.
HARD: list[tuple[str, str, str, dict[str, Any]]] = [
    # Hindi/Hinglish replacements for the Gujarati hard cases (scope change 2026-12-22)
    (
        "hi_latn",
        "RESCHEDULE_DELIVERY",
        "Shanivaar nahi, Somvaar ko bhejna, weekend pe koi nahi hoga.",
        {"weekday": "monday"},
    ),
    ("hi", "REQUEST_CALLBACK", "अभी नहीं, बाद में फोन करना।", {}),
    (
        "mix_hi_en",
        "ADDRESS_ISSUE",
        "Flat number 302 hai, Shanti Apartment, pincode 302017 update करो।",
        {"pincode": "302017"},
    ),
    ("hi_latn", "CUSTOMER_CONFIRMED_DELIVERY", "Haan haan, aaj hi bhej do, main ghar pe hoon.", {"day_offset": 0}),
    ("hi_latn", "RESCHEDULE_DELIVERY", "Kal nahi, parso bhejna.", {"day_offset": 2}),
    ("hi", "RESCHEDULE_DELIVERY", "कल नहीं, परसों भेजना।", {"day_offset": 2}),
    ("gu", "RESCHEDULE_DELIVERY", "હા... ના ના, કાલે નહીં, શનિવારે મોકલજો.", {"weekday": "saturday"}),
    ("hi_latn", "CUSTOMER_CANCEL_REQUEST", "Haan... nahi nahi, cancel kar do.", {}),
    ("hi_latn", "UNKNOWN_INTENT", "Dekhta hoon, pata nahi.", {}),
    ("hi_latn", "UNKNOWN_INTENT", "Order number 4521 hai mera, kab aayega?", {"order_number": "4521"}),
    ("hi_latn", "RESCHEDULE_DELIVERY", "Main ghar pe nahi hoon, kal bhejo.", {"day_offset": 1}),
    ("en", "RESCHEDULE_DELIVERY", "Yes, but not today. Tomorrow.", {"day_offset": 1}),
    ("en", "CUSTOMER_CONFIRMED_DELIVERY", "No no, I want it, please send it.", {}),
    ("hi_latn", "RESCHEDULE_DELIVERY", "Paise ready nahi hai, Monday ko bhejna.", {"weekday": "monday"}),
    ("gu", "REQUEST_CALLBACK", "હમણાં નહીં, પછી ફોન કરજો.", {}),
    ("mix_hi_en", "RESCHEDULE_DELIVERY", "999 rupaye ready रखूँगा, कल भेज दो।", {"day_offset": 1, "amount": 999}),
    ("gu_latn", "ADDRESS_ISSUE", "Ghar nu number 14 che, Sample Park, pincode 380015.", {"pincode": "380015"}),
    ("en", "DELIVERY_REFUSED", "I never ordered this.", {}),
    ("hi_latn", "HUMAN_AGENT_REQUIRED", "Robot se baat nahi karni, kisi aadmi ko do.", {}),
    ("gu_latn", "CUSTOMER_CONFIRMED_DELIVERY", "Ha ha, aaje j mokli do, hu ghare chu.", {"day_offset": 0}),
    ("hi", "UNKNOWN_INTENT", "बाद में देखेंगे।", {}),
    ("en", "ALREADY_DELIVERED", "My neighbour collected it for me already.", {}),
]


def _split(text: str) -> str:
    """Stable 80/20 split by text hash, so the test set never changes between runs."""
    return "test" if int(hashlib.sha256(text.encode()).hexdigest()[:4], 16) % 5 == 0 else "train"


def _record(style: str, intent: str, text: str, slots: dict[str, Any], difficulty: str) -> dict[str, Any]:
    language, script, cs = STYLE_META[style]
    return {
        "text": text,
        "language": language,
        "style": style,
        "script": script,
        "code_switched": cs,
        "intent": intent,
        "slots": slots,
        "difficulty": difficulty,
        "split": _split(text),
        "synthetic": True,
    }


ACTIVE_STYLES = frozenset({"hi", "hi_latn", "en", "mix_hi_en"})


def generate(styles: frozenset[str] = ACTIVE_STYLES) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for intent, by_style in T.items():
        for style, templates in by_style.items():
            if style not in styles:
                continue
            for tpl in templates:
                variants = (
                    [(tpl.format(date=e), {"date_expression": e, **s}) for e, s in DATES[style]]
                    if "{date}" in tpl
                    else [(tpl, {})]
                )
                for text, slots in variants:
                    if text not in seen:
                        seen.add(text)
                        out.append(_record(style, intent, text, slots, "easy"))
    for style, intent, text, slots in HARD:
        if style in styles and text not in seen:
            seen.add(text)
            out.append(_record(style, intent, text, slots, "hard"))
    return out
