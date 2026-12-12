import { useLocation } from "react-router";
import { AuthGuard } from "../auth/SessionProvider";
import { ProofScopeContext, useProofReadAuthority } from "../auth/useProofReadAuthority";
import { AppShell } from "../shell/Shell";
import { TaskProvider, Workspace } from "../components/tasks/TaskPanel";
import { State } from "../components/ui/States";
import { Button } from "../components/ui/controls";
import { ActivityPage } from "../pages/activity/ActivityPage";
import { WorkspaceFeedPage } from "../pages/activity/WorkspaceFeedPage";
import { WithdrawalActivity } from "../pages/activity/WithdrawalActivity";
import { activityTarget } from "../pages/activity/feed";

function ActivityRoute() {
  const authority = useProofReadAuthority();
  const { session, signal, owner } = authority;
  const { hash } = useLocation();
  if (session && !session.signed_in) {
    const target = activityTarget(hash);
    const returnTo = target ? `/activity#${target.kind}-${target.id}` : "/activity";
    return <AuthGuard returnTo={returnTo}>{null}</AuthGuard>;
  }
  if (session?.signed_in && !session.setup.spotify_connected) {
    if (!session.activity_feed_enabled) return <WithdrawalActivity standalone />;
    return (
      <TaskProvider key={JSON.stringify([session.user.id, session.workspace.id, "disconnected"])}>
        <Workspace><WorkspaceFeedPage actor={session.user.id} workspaceId={session.workspace.id}
          connected={false} authority={authority} /></Workspace>
      </TaskProvider>
    );
  }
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
      <TaskProvider key={owner.key}>
        <Workspace hideTasks={!signal}>
          {session?.signed_in && session.activity_feed_enabled ? (
            <WorkspaceFeedPage key={owner.key} actor={owner.actor} workspaceId={session.workspace.id}
              connected authority={authority} />
          ) : <ActivityPage key={owner.key} authority={authority} actor={owner.actor} />}
        </Workspace>
      </TaskProvider>
    </ProofScopeContext>
  );
}

export function activityRoutes() {
  return [{ path: "/activity", element: <AppShell><ActivityRoute /></AppShell> }];
}
