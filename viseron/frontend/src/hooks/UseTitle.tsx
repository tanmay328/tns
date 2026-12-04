import { useEffect } from "react";

export function useTitle(title: string): void {
  useEffect(() => {
    const prevTitle = document.title;
    document.title = `${title} | TNS Surveillance`;

    return () => {
      document.title = prevTitle;
    };
  }, [title]);
}
