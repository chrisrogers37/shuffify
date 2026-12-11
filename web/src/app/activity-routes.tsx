import { useEffect } from "react";
import { useLocation } from "react-router";
import { AuthGuard, useSession, useServices } from "../auth/SessionProvider";
import { AppShell } from "../shell/Shell";
import { TaskProvider, Workspace } from "../components/tasks/TaskPanel";
import { ActivityPage } from "../pages/activity/ActivityPage";
import { WorkspaceFeedPage } from "../pages/activity/WorkspaceFeedPage";
import { WithdrawalActivity } from "../pages/activity/WithdrawalActivity";
import { activityTarget } from "../pages/activity/feed";

function ActivityRoute() {
  const snapshot = useSession(),
    { session } = useServices(),
    { hash } = useLocation();
  useEffect(() => {
    // A different owner may have signed in while this tab was hidden.
    const refresh = () => {
      if (!document.hidden) void session.refresh();
    };
    const restored = (event: PageTransitionEvent) => {
      if (event.persisted) refresh();
    };
    document.addEventListener("visibilitychange", refresh);
    window.addEventListener("pageshow", restored);
    return () => {
      document.removeEventListener("visibilitychange", refresh);
      window.removeEventListener("pageshow", restored);
    };
  }, [session]);
  if (snapshot.status !== "ready" || !snapshot.session.signed_in) {
    const target = activityTarget(hash);
    const returnTo = target
      ? `/activity#${target.kind}-${target.id}`
      : "/activity";
    return <AuthGuard returnTo={returnTo}>{null}</AuthGuard>;
  }
  const { user, workspace, setup, activity_feed_enabled } = snapshot.session;
  const ownerKey = JSON.stringify([
    user.id,
    workspace.id,
    setup.spotify_connected,
    activity_feed_enabled === true,
  ]);
  if (!activity_feed_enabled && !setup.spotify_connected) {
    return <WithdrawalActivity key={ownerKey} standalone />;
  }
  return (
    <TaskProvider key={ownerKey}>
      <Workspace>
        {activity_feed_enabled ? (
          <WorkspaceFeedPage
            actor={user.id}
            workspaceId={workspace.id}
            connected={setup.spotify_connected}
          />
        ) : (
          <ActivityPage />
        )}
      </Workspace>
    </TaskProvider>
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
