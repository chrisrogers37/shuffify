import type { ReactNode } from "react";
import { useLocation } from "react-router";
import { Announcer } from "../a11y/Announcer";
import { ConfirmProvider } from "../components/tasks/ConfirmDialog";
import { TaskProvider } from "../components/tasks/TaskPanel";
import { NavigationGuard } from "../navigation/NavigationGuard";
import { SessionProvider } from "../auth/SessionProvider";
import type { Services } from "../auth/SessionProvider";
export function Providers({
  services,
  children,
}: {
  services: Services;
  children: ReactNode;
}) {
  const path = useLocation().pathname.replace(/\/$/u, "").toLowerCase();
  return (
    <Announcer>
      <SessionProvider services={services}>
        <ConfirmProvider>
          <NavigationGuard>
            <TaskProvider respondToEscape={path !== "/activity" && path !== "/routines"}>{children}</TaskProvider>
          </NavigationGuard>
        </ConfirmProvider>
      </SessionProvider>
    </Announcer>
  );
}
