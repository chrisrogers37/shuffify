import { AuthGuard, useSession } from "../auth/SessionProvider";
import { AppShell } from "../shell/Shell";
import { Workspace } from "../components/tasks/TaskPanel";
import { ActivityPage } from "../pages/activity/ActivityPage";
import { WithdrawalActivity } from "../pages/activity/WithdrawalActivity";

function ActivityRoute() {
  const snapshot = useSession();
  if (snapshot.status !== "ready" || !snapshot.session.signed_in)
    return <AuthGuard>{null}</AuthGuard>;
  const { user, workspace, setup } = snapshot.session;
  const identity = JSON.stringify([user.id, workspace.id]);
  if (!setup.spotify_connected) return <WithdrawalActivity key={identity} />;
  return (
    <Workspace key={identity}>
      <ActivityPage />
    </Workspace>
  );
}

export function activityRoutes() {
  return [
    {
      path: "/activity",
      element: (
        <AppShell>
          <ActivityRoute />
        </AppShell>
      ),
    },
  ];
}
