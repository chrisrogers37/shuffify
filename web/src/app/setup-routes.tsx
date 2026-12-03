import { Outlet } from "react-router";
import { AuthGuard } from "../auth/SessionProvider";
import { ProblemPage } from "../pages/setup/ProblemPage";
import { StepFour } from "../pages/setup/StepFour";
import { StepOne } from "../pages/setup/StepOne";
import { StepThree } from "../pages/setup/StepThree";
import { StepTwo } from "../pages/setup/StepTwo";
import { SetupShell } from "../shell/Shell";
/** One layout route, so the shell stays mounted between steps. /setup itself always redirects. */
export function setupRoutes() {
  return [
    {
      path: "/setup",
      element: (
        <SetupShell>
          <AuthGuard>
            <Outlet />
          </AuthGuard>
        </SetupShell>
      ),
      children: [
        { index: true, element: null },
        { path: "1", element: <StepOne /> },
        { path: "2", element: <StepTwo /> },
        { path: "3", element: <StepThree /> },
        { path: "4", element: <StepFour /> },
        { path: "problem", element: <ProblemPage /> },
        { path: "*", element: null },
      ],
    },
  ];
}
