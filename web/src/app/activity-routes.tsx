import { AuthGuard } from "../auth/SessionProvider";
import { ProofScopeContext, useProofReadAuthority } from "../auth/useProofReadAuthority";
import { AppShell } from "../shell/Shell";
import { TaskProvider, Workspace } from "../components/tasks/TaskPanel";
import { State } from "../components/ui/States";
import { Button } from "../components/ui/controls";
import { ActivityPage } from "../pages/activity/ActivityPage";
import { WithdrawalActivity } from "../pages/activity/WithdrawalActivity";

function ActivityRoute() {
  const authority = useProofReadAuthority();
  const { session, signal, owner } = authority;
  if (session && !session.signed_in) return <AuthGuard>{null}</AuthGuard>;
  if (session?.signed_in && !session.setup.spotify_connected) return <WithdrawalActivity />;
  if (!owner) return (
    <div className="sh-container">
      <h1 className="sh-heading" tabIndex={-1}>Activity</h1>
      {authority.failed ? (
        <State kind="error" title="Activity access could not be checked"
          action={<Button onClick={authority.recheck}>Try again</Button>} />
      ) : <State kind="loading" title="Checking Activity access…" />}
    </div>
  );
  return (
    <ProofScopeContext value={owner.grant ?? owner.key}>
      <TaskProvider key={owner.grant ?? owner.key}>
        <Workspace hideTasks={!signal}>
          <ActivityPage key={owner.key} authority={authority} actor={owner.actor} />
        </Workspace>
      </TaskProvider>
    </ProofScopeContext>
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
