import { useEffect } from "react";

export function useTitle(title: string): void {
  useEffect(() => {
    const prevTitle = document.title;
    document.title = title ? `${title} | TNS - Surveillance system` : "TNS - Surveillance system";

    return () => {
      document.title = prevTitle;
    };
  }, [title]);
}
