import { AuthGuard, useSession } from "../auth/SessionProvider";
import { useProofReadAuthority } from "../auth/useProofReadAuthority";
import { AppShell } from "../shell/Shell";
import { Workspace } from "../components/tasks/TaskPanel";
import { ActivityPage } from "../pages/activity/ActivityPage";
import { WithdrawalActivity } from "../pages/activity/WithdrawalActivity";

function ActivityRoute() {
  const snapshot = useSession();
  const authority = useProofReadAuthority();
  if (snapshot.status !== "ready" || !snapshot.session.signed_in)
    return <AuthGuard>{null}</AuthGuard>;
  const { user, workspace, setup } = snapshot.session;
  const identity = JSON.stringify([user.id, workspace.id]);
  if (!setup.spotify_connected) return <WithdrawalActivity key={identity} />;
  return (
    <Workspace key={identity} hideTasks={!authority.signal}>
      <ActivityPage authority={authority} />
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
