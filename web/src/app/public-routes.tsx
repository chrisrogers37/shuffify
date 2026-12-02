import { PublicShell } from "../shell/Shell";
import { LandingPage } from "../pages/public/LandingPage";
import { LegalPage } from "../pages/public/LegalPage";
import { SpotifyAppSetup } from "../pages/public/SpotifyAppSetup";
export function publicRoutes() {
  return [
    ...["/setup/3", "/setup/4", "/setup/problem"].map((path) => ({
      path, element: <PublicShell><SpotifyAppSetup /></PublicShell>,
    })),
    {
      path: "/",
      element: (
        <PublicShell>
          <LandingPage />
        </PublicShell>
      ),
    },
    {
      path: "/terms",
      element: (
        <PublicShell>
          <LegalPage document="terms" />
        </PublicShell>
      ),
    },
    {
      path: "/privacy",
      element: (
        <PublicShell>
          <LegalPage document="privacy" />
        </PublicShell>
      ),
    },
  ];
}
