import { AuthGuard, useSession } from "../auth/SessionProvider";
import { AppShell } from "../shell/Shell";
import { RoutinesPage } from "../pages/routines/RoutinesPage";
import { RoutineSetupPage } from "../pages/routines/RoutineSetupPage";
import { StarterRoutinePage } from "../pages/routines/StarterRoutinePage";
import { PlaylistSetupPage } from "../pages/routines/PlaylistSetupPage";
function StarterRoute() {
  const session = useSession();
  if (session.status !== "ready" || !session.session.signed_in) return <AuthGuard>{null}</AuthGuard>;
  const identity = JSON.stringify([session.session.user.id, session.session.workspace.id]);
  return <StarterRoutinePage key={identity} />;
}

export function routinesRoutes() {
  return [
    {
      path: "/routines",
      element: (
        <AppShell>
          <AuthGuard>
            <RoutinesPage />
          </AuthGuard>
        </AppShell>
      ),
    },
    {
      path: "/routines/starter",
      element: (
        <AppShell>
          <StarterRoute />
        </AppShell>
      ),
    },
    {
      path: "/playlist/:playlistId/routines/new",
      element: (
        <AppShell>
          <AuthGuard>
            <RoutineSetupPage />
          </AuthGuard>
        </AppShell>
      ),
    },
    {
      path: "/playlist/:playlistId/setup",
      element: (
        <AppShell>
          <AuthGuard>
            <PlaylistSetupPage />
          </AuthGuard>
        </AppShell>
      ),
    },
  ];
}
