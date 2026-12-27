/** Speaking and listening, using what the browser already has. Both are optional. */

import { useEffect, useRef, useState } from "react";

interface Recognition extends EventTarget {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onresult:
    | ((e: {
        results: ArrayLike<
          ArrayLike<{ transcript: string }> & { isFinal: boolean }
        >;
      }) => void)
    | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
}
type Maker = new () => Recognition;

const maker = (): Maker | undefined => {
  const w = window as unknown as {
    SpeechRecognition?: Maker;
    webkitSpeechRecognition?: Maker;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition;
};

const WHY: Record<string, string> = {
  "not-allowed":
    "The browser is not allowed to use your microphone. Change that in its site settings.",
  "audio-capture": "No microphone was found.",
  network: "Speech recognition needs an internet connection in this browser.",
  "no-speech":
    "Nothing was heard. Try again a little closer to the microphone.",
};

/** Dictation into a text box: words are added after whatever is already typed. */
export function useDictation(onText: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const active = useRef<Recognition | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  function start(typed: string) {
    const Maker = maker();
    if (!Maker) return;
    window.speechSynthesis?.cancel();
    const r = new Maker();
    r.lang = navigator.language || "en";
    r.continuous = true;
    r.interimResults = true;
    const before = typed.trim() ? `${typed.trim()} ` : "";
    r.onresult = (e) =>
      onText(
        before +
          joinHeard(Array.from(e.results, (x) => x[0]?.transcript ?? "")),
      );
    r.onerror = (e) => {
      if (e.error !== "aborted")
        setProblem(WHY[e.error] ?? "Listening stopped. Try again.");
    };
    r.onend = () => setListening(false);
    active.current = r;
    setProblem(null);
    try {
      r.start();
      setListening(true);
    } catch {
      setProblem("Listening could not start. Try again.");
    }
  }
  return {
    supported: maker() !== undefined,
    listening,
    problem,
    start,
    stop: () => active.current?.stop(),
  };
}

export const joinHeard = (parts: string[]) =>
  parts
    .map((p) => p.trim())
    .filter(Boolean)
    .join(" ");

const KEY = "microviva.aloud";

/** Read each question aloud while this is on. */
export function useReadAloud(text: string | undefined) {
  const [on, setOn] = useState(() => localStorage.getItem(KEY) === "yes");
  const supported = "speechSynthesis" in window;
  useEffect(() => {
    if (!on || !supported || !text) return;
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "en";
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(u);
    return () => window.speechSynthesis.cancel();
  }, [on, supported, text]);
  return {
    supported,
    on,
    set: (v: boolean) => {
      localStorage.setItem(KEY, v ? "yes" : "no");
      setOn(v);
    },
  };
}
