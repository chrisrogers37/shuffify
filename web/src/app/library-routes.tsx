import { AuthGuard } from "../auth/SessionProvider";
import { AppShell } from "../shell/Shell";
import { LibraryEntry } from "../pages/library/LibraryPage";
import { InboxPage } from "../pages/inbox/InboxPage";
export function libraryRoutes() {
  return [
    {
      path: "/library",
      element: (
        <AppShell>
          <AuthGuard>
            <LibraryEntry />
          </AuthGuard>
        </AppShell>
      ),
    },
    {
      path: "/inbox",
      element: (
        <AppShell>
          <AuthGuard>
            <InboxPage />
          </AuthGuard>
        </AppShell>
      ),
    },
  ];
}
