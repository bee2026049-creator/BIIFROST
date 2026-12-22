"""
BIFROST - i18n.py
=================

Tiny bilingual dictionary (English + Hindi) for the public interface,
navigation and shared labels.

How it works:
  - The chosen language lives in the visitor's session ("hi" or "en").
  - app.py exposes a template helper t("key") that looks the key up in
    STRINGS[language], falling back to English, then to the key itself,
    so a missing translation can never blank out a label.
  - Adding a language later = add a new dictionary here; templates keep
    calling t() unchanged.

IMPORTANT: the Hindi text below is demonstration-quality wording for
development. Critical emergency instructions must be human-reviewed
before any operational use (see docs/SECURITY_NOTES.md).
"""

LANGUAGES = {"en": "English", "hi": "हिन्दी"}

STRINGS = {
    "en": {
        "nav.home": "Home",
        "nav.find": "Find a Shelter",
        "nav.map": "Map",
        "nav.announcements": "Announcements",
        "nav.report": "Report a Shortage",
        "nav.emergency": "Emergency Info",
        "nav.login": "Staff login",
        "nav.logout": "Sign out",
        "nav.notifications": "Notifications",
        "pub.directory.title": "Find a shelter",
        "pub.directory.intro": "Search active shelters by name, city or area, and filter by availability, facilities and accessibility. All information is fictional demonstration data.",
        "pub.search.placeholder": "Search by name, city or area…",
        "pub.filter.any_avail": "Any availability",
        "pub.filter.available": "Available",
        "pub.filter.limited": "Limited capacity",
        "pub.filter.full": "Full",
        "pub.filter.unknown": "Unknown / outdated",
        "pub.filter.closed": "Temporarily closed",
        "pub.filter.any_facility": "Any facility",
        "pub.filter.accessible": "Accessible only",
        "pub.filter.apply": "Apply",
        "pub.filter.reset": "Reset",
        "pub.badge.full": "FULL",
        "pub.badge.limited": "LIMITED",
        "pub.badge.unknown": "UNKNOWN",
        "pub.badge.open": "OPEN",
        "pub.badge.closed": "CLOSED",
        "pub.details.address": "Address",
        "pub.details.availability": "Availability",
        "pub.details.facilities": "Facilities",
        "pub.details.accessibility": "Accessibility",
        "pub.details.updated": "Last updated",
        "pub.details.id": "Shelter ID",
        "pub.details.contact": "Public contact",
        "pub.details.occupancy": "Current occupancy",
        "pub.details.coordinates": "Coordinates",
        "pub.details.resources": "General resource availability",
        "pub.details.sufficient": "Sufficient",
        "pub.details.low": "Low",
        "pub.details.critical": "Critical",
        "pub.details.unavailable": "Unavailable",
        "pub.details.stale": "This shelter's data has not been updated recently; treat it as possibly outdated.",
        "pub.report.title": "Report a shortage",
        "pub.report.intro": "Use this form to report a shortage you observed at a shelter. Reports are reviewed by authorized responders before any action is taken.",
        "pub.report.shelter": "Shelter",
        "pub.report.category": "Resource category",
        "pub.report.description": "What is missing or running low?",
        "pub.report.urgency": "Urgency",
        "pub.report.name": "Your name (optional)",
        "pub.report.contact": "Contact details (optional)",
        "pub.report.photo": "Supporting photo (optional)",
        "pub.report.submit": "Submit report",
        "pub.report.cancel": "Cancel",
        "pub.msg.report_ok": "Thank you - your report was submitted for review.",
        "pub.msg.pick_shelter": "Please choose a shelter.",
        "pub.msg.short_desc": "Please describe the shortage in at least 10 characters.",
        "pub.msg.urgency": "Please choose an urgency level.",
        "pub.msg.category": "Please choose a resource category.",
        "pub.msg.slow_down": "Please wait a moment before submitting another report.",
        "pub.msg.bad_photo": "Photos must be PNG, JPG or WEBP files smaller than 2 MB.",
        "pub.ann.title": "Announcements",
        "pub.ann.intro": "Notices published here are created and verified by authorized system administrators.",
        "pub.ann.none": "There are no active announcements right now.",
        "pub.emergency.title": "Emergency information",
        "pub.emergency.intro": "General, fictional guidance shown for demonstration purposes. In a real deployment this section carries verified, human-reviewed emergency instructions.",
        "pub.footer.demo": "Demonstration project — fictional shelter data.",
    },
    "hi": {
        "nav.home": "होम",
        "nav.find": "आश्रय खोजें",
        "nav.map": "नक्शा",
        "nav.announcements": "घोषणाएँ",
        "nav.report": "कमी की सूचना दें",
        "nav.emergency": "आपातकालीन जानकारी",
        "nav.login": "स्टाफ लॉगिन",
        "nav.logout": "साइन आउट",
        "nav.notifications": "सूचनाएँ (स्टाफ)",
        "pub.directory.title": "आश्रय खोजें",
        "pub.directory.intro": "नाम, शहर या क्षेत्र से सक्रिय आश्रय खोजें, और उपलब्धता, सुविधाओं तथा पहुँच के आधार पर छाँटें। सारी जानकारी काल्पनिक प्रदर्शन डेटा है।",
        "pub.search.placeholder": "नाम, शहर या क्षेत्र से खोजें…",
        "pub.filter.any_avail": "कोई भी उपलब्धता",
        "pub.filter.available": "उपलब्ध",
        "pub.filter.limited": "सीमित क्षमता",
        "pub.filter.full": "पूर्ण",
        "pub.filter.unknown": "अज्ञात / पुराना",
        "pub.filter.closed": "अस्थायी बंद",
        "pub.filter.any_facility": "कोई भी सुविधा",
        "pub.filter.accessible": "केवल सुलभ आश्रय",
        "pub.filter.apply": "लागू करें",
        "pub.filter.reset": "रीसेट",
        "pub.badge.full": "पूर्ण",
        "pub.badge.limited": "सीमित",
        "pub.badge.unknown": "अज्ञात",
        "pub.badge.open": "खुला",
        "pub.badge.closed": "बंद",
        "pub.details.address": "पता",
        "pub.details.availability": "उपलब्धता",
        "pub.details.facilities": "सुविधाएँ",
        "pub.details.accessibility": "पहुँच संबंधी जानकारी",
        "pub.details.updated": "अंतिम अद्यतन",
        "pub.details.id": "आश्रय आईडी",
        "pub.details.contact": "सार्वजनिक संपर्क",
        "pub.details.occupancy": "वर्तमान अधिभोग",
        "pub.details.coordinates": "निर्देशांक",
        "pub.details.resources": "संसाधनों की सामान्य उपलब्धता",
        "pub.details.sufficient": "पर्याप्त",
        "pub.details.low": "कम",
        "pub.details.critical": "गंभीर",
        "pub.details.unavailable": "अनुपलब्ध",
        "pub.details.stale": "इस आश्रय का डेटा हाल में अद्यतन नहीं हुआ है; इसे संभावित रूप से पुराना मानें।",
        "pub.report.title": "कमी की सूचना दें",
        "pub.report.intro": "आश्रय में देखी गई कमी की सूचना इस फ़ॉर्म से दें। कोई भी कार्यवाही से पहले अधिकृत उत्तरदायी कर्मी सूचना की समीक्षा करते हैं।",
        "pub.report.shelter": "आश्रय",
        "pub.report.category": "संसाधन श्रेणी",
        "pub.report.description": "क्या कम है या समाप्त हो रहा है?",
        "pub.report.urgency": "तात्कालिकता",
        "pub.report.name": "आपका नाम (वैकल्पिक)",
        "pub.report.contact": "संपर्क विवरण (वैकल्पिक)",
        "pub.report.photo": "सहायक फ़ोटो (वैकल्पिक)",
        "pub.report.submit": "सूचना भेजें",
        "pub.report.cancel": "रद्द करें",
        "pub.msg.report_ok": "धन्यवाद — आपकी सूचना समीक्षा के लिए जमा कर दी गई है।",
        "pub.msg.pick_shelter": "कृपया एक आश्रय चुनें।",
        "pub.msg.short_desc": "कृपया कमी का विवरण कम से कम 10 अक्षरों में लिखें।",
        "pub.msg.urgency": "कृपया तात्कालिकता स्तर चुनें।",
        "pub.msg.category": "कृपया संसाधन श्रेणी चुनें।",
        "pub.msg.slow_down": "कृपया अगली सूचना भेजने से पहले थोड़ी प्रतीक्षा करें।",
        "pub.msg.bad_photo": "फ़ोटो PNG, JPG या WEBP और 2 MB से छोटी होनी चाहिए।",
        "pub.ann.title": "घोषणाएँ",
        "pub.ann.intro": "यहाँ प्रकाशित सूचनाएँ अधिकृत प्रशासकों द्वारा सत्यापित होती हैं।",
        "pub.ann.none": "इस समय कोई सक्रिय घोषणा नहीं है।",
        "pub.emergency.title": "आपातकालीन जानकारी",
        "pub.emergency.intro": "सामान्य, काल्पनिक मार्गदर्शन केवल प्रदर्शन हेतु। वास्तविक तैनाती में यह अनुभाग मानव-समीक्षित, सत्यापित निर्देश रखता है।",
        "pub.footer.demo": "प्रदर्शन परियोजना — काल्पनिक आश्रय डेटा।",
    },
}


def translate(key, language="en"):
    """Return the translated text, falling back to English, then the key."""
    language = language if language in STRINGS else "en"
    table = STRINGS[language]
    if key in table:
        return table[key]
    return STRINGS["en"].get(key, key)
