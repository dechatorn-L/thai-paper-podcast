import { createContext, useContext, useEffect, useState } from "react";

export type Lang = "th" | "en";

const STORAGE_KEY = "podthai-lang";

interface LangContextValue {
  lang: Lang;
  setLang: (next: Lang) => void;
  /** Inline bilingual selector: keeps copy co-located without a bloated i18n library. */
  tr: (th: string, en: string) => string;
}

const LangContext = createContext<LangContextValue>({
  lang: "th",
  setLang: () => undefined,
  tr: (th) => th,
});

function readInitialLang(): Lang {
  if (typeof window === "undefined") return "th";
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "th") return saved;
  } catch {
    // ignore storage errors
  }
  return "th";
}

export function LangProvider({ children }: { children: React.ReactNode }) {
  const [lang, setLangState] = useState<Lang>(readInitialLang);

  const setLang = (next: Lang) => {
    setLangState(next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // ignore storage errors
    }
  };

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const tr = (th: string, en: string) => (lang === "en" ? en : th);

  return (
    <LangContext.Provider value={{ lang, setLang, tr }}>{children}</LangContext.Provider>
  );
}

export function useLang(): LangContextValue {
  return useContext(LangContext);
}
