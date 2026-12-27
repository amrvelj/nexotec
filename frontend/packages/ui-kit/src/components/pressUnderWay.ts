import { useEffect, useRef, type RefObject } from "react";

/**
 * Whether a mouse press is under way (`current`), and a call once it is over. A field left by the
 * press on a button may refuse its text only then on screen: the sentence, a new line above that
 * button, would move it from under its press and the browser would send no click
 * (`e2e-layout/bookWorkFirstClick.layout.ts`; KAN-1045). It listens only while `listening`: while
 * the field holds something it may have to refuse.
 */
export function usePressUnderWay(listening: boolean, onOver: () => void): RefObject<boolean> {
  const pressed = useRef(false);
  const over = useRef(onOver);
  useEffect(() => {
    over.current = onOver;
  });
  useEffect(() => {
    if (!listening) return;
    let after: number | undefined;
    const press = (event: MouseEvent) => {
      pressed.current = event.button === 0;
    };
    const release = () => {
      // The click follows the release in the same task, so the sentence comes after it.
      after = window.setTimeout(() => {
        pressed.current = false;
        over.current();
      });
    };
    // A press that becomes a drag ends without a `mouseup`.
    const ends = ["mouseup", "dragend"] as const;
    window.addEventListener("mousedown", press, true);
    for (const end of ends) window.addEventListener(end, release, true);
    return () => {
      window.clearTimeout(after);
      pressed.current = false;
      window.removeEventListener("mousedown", press, true);
      for (const end of ends) window.removeEventListener(end, release, true);
    };
  }, [listening]);
  return pressed;
}
