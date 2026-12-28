import { useSyncExternalStore } from "react";

const QUERY = "(max-width: 900px)";

/** Teléfonos y ventanas angostas usan una disposición pensada para el pulgar. */
export function useNarrow() {
  return useSyncExternalStore(
    (notify) => {
      const media = window.matchMedia(QUERY);
      media.addEventListener("change", notify);
      return () => media.removeEventListener("change", notify);
    },
    () => window.matchMedia(QUERY).matches,
  );
}
