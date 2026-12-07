import { useEffect, useState } from "react";

import { getProfiles, type ScanProfile } from "../../api/scans";

/** The scan profiles (fetched once per page load), or null until they arrive or if they fail. */
export function useProfiles(): readonly ScanProfile[] | null {
  const [profiles, setProfiles] = useState<readonly ScanProfile[] | null>(null);
  useEffect(() => {
    let current = true;
    getProfiles().then(
      (loaded) => {
        if (current) setProfiles(loaded);
      },
      () => {
        // Without profiles there is simply no "look it up" shortcut; the panels below still work.
      },
    );
    return () => {
      current = false;
    };
  }, []);
  return profiles;
}
