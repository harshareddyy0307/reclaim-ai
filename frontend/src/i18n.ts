import { useSyncExternalStore } from "react";

export type AppLanguage = "en" | "te" | "hi";

export const languages: {
  id: AppLanguage;
  label: string;
  speechLocale: string;
}[] = [
  { id: "en", label: "English", speechLocale: "en-US" },
  { id: "te", label: "తెలుగు", speechLocale: "te-IN" },
  { id: "hi", label: "हिन्दी", speechLocale: "hi-IN" },
];

function readLang(): AppLanguage {
  try {
    const saved = localStorage.getItem("reclaim-lang");
    if (saved === "te" || saved === "hi" || saved === "en") return saved;
  } catch {
    /* Ignore disabled storage. */
  }
  return "en";
}

try {
  if (typeof document !== "undefined") {
    document.documentElement.lang = readLang();
  }
} catch {
  /* Ignore non-browser environments. */
}

function subscribeLang(listener: () => void) {
  window.addEventListener("reclaim-lang-change", listener);
  return () => window.removeEventListener("reclaim-lang-change", listener);
}

export function setAppLanguage(lang: AppLanguage) {
  try {
    localStorage.setItem("reclaim-lang", lang);
  } catch {
    /* Ignore disabled storage. */
  }
  document.documentElement.lang = lang;
  window.dispatchEvent(new Event("reclaim-lang-change"));
}

export function useLanguage(): AppLanguage {
  return useSyncExternalStore(subscribeLang, readLang);
}

const dict = {
  en: {
    reportLostTitle: "Report lost item",
    reportFoundTitle: "Report found item",
    reportLostSub:
      "Share public description clues together with private verification details.",
    reportFoundSub: "Log a found belonging and optional photo for AI analysis.",
    detectiveTitle: "Conversational AI Detective",
    detectiveHelp:
      "Describe the item in your own words (including 'yesterday' or local landmarks). Details require your confirmation before saving.",
    detectiveInputLabel: "Describe the item naturally",
    detectiveExtract: "Extract draft details",
    detectiveExtracting: "Analysing narrative…",
    detectiveApply: "Apply extracted details to form",
    detectiveSpeak: "Dictate by voice",
    detectiveListening: "Listening… click to stop",
    detectiveTimezone: "Confirm timezone",
    recoveryTitle: "Recovery tracking",
    recoverySub:
      "Follow verified handovers from the initial report to collection.",
    qrHeading: "Authorized QR & handover token",
    manualCode: "Collection code",
    expires: "Expires",
    noRecoveries: "No recoveries to track",
  },
  te: {
    reportLostTitle: "పోయిన వస్తువు నివేదిక",
    reportFoundTitle: "దొరికిన వస్తువు నివేదిక",
    reportLostSub: "పబ్లిక్ వివరాలు మరియు ప్రైవేట్ యాజమాన్య ఆధారాలను నమోదు చేయండి.",
    reportFoundSub: "దొరికిన వస్తువు మరియు ఫోటోను AI విశ్లేషణ కోసం నమోదు చేయండి.",
    detectiveTitle: "AI సంభాషణ సహాయకుడు",
    detectiveHelp:
      "మీ సహజ భాషలో వివరించండి ('నిన్న', ప్రదేశాలు మొదలైనవి). సేవ్ చేయడానికి ముందు మీరు నిర్ధారించాలి.",
    detectiveInputLabel: "వస్తువు గురించి సహజంగా వివరించండి",
    detectiveExtract: "వివరాలు సేకరించండి",
    detectiveExtracting: "విశ్లేషిస్తోంది…",
    detectiveApply: "ఈ వివరాలను ఫారమ్‌కు వర్తింపజేయండి",
    detectiveSpeak: "మాట ద్వారా చెప్పండి",
    detectiveListening: "వింటోంది… ఆపడానికి నొక్కండి",
    detectiveTimezone: "సమయ మండలిని నిర్ధారించండి",
    recoveryTitle: "వస్తువు పునరుద్ధరణ ట్రాకింగ్",
    recoverySub: "నివేదిక నుండి వస్తువు అప్పగింత వరకు స్థితిని చూడండి.",
    qrHeading: "అధీకృత QR & హ్యాండ్‌ఓవర్ కోడ్",
    manualCode: "సేకరణ కోడ్",
    expires: "గడువు",
    noRecoveries: "ట్రాక్ చేయడానికి రికవరీలు లేవు",
  },
  hi: {
    reportLostTitle: "खोई वस्तु की रिपोर्ट",
    reportFoundTitle: "मिली वस्तु की रिपोर्ट",
    reportLostSub: "सार्वजनिक विवरण और निजी सत्यापन साक्ष्य दर्ज करें।",
    reportFoundSub: "AI विश्लेषण के लिए मिली वस्तु और वैकल्पिक फोटो दर्ज करें।",
    detectiveTitle: "संवादात्मक AI सहायक",
    detectiveHelp:
      "अपनी भाषा में घटना बताएं (जैसे 'कल', स्थान आदि)। सहेजने से पहले आपकी पुष्टि आवश्यक है।",
    detectiveInputLabel: "वस्तु का विवरण अपने शब्दों में लिखें",
    detectiveExtract: "विवरण निकालें",
    detectiveExtracting: "विश्लेषण हो रहा है…",
    detectiveApply: "फ़ॉर्म में विवरण भरें",
    detectiveSpeak: "आवाज़ से बोलें",
    detectiveListening: "सुन रहा है… रोकने के लिए क्लिक करें",
    detectiveTimezone: "समय क्षेत्र की पुष्टि करें",
    recoveryTitle: "रिकवरी ट्रैकिंग",
    recoverySub: "रिपोर्ट से लेकर हैंडओवर पूरा होने तक प्रगति देखें।",
    qrHeading: "अधिकृत QR और हैंडओवर टोकन",
    manualCode: "हैंडओवर कोड",
    expires: "समाप्ति समय",
    noRecoveries: "ट्रैक करने के लिए कोई रिकवरी नहीं है",
  },
} as const;

export function t(lang: AppLanguage, key: keyof (typeof dict)["en"]): string {
  return dict[lang]?.[key] || dict.en[key];
}
