import { Button } from "../components/ui/controls";
import { useSession } from "./SessionProvider";
/** The one logout form: a same-origin POST, so NavigationGuard clears the routine continuation. */
export function LogoutForm({
  id,
  className,
  disabled,
}: {
  id?: string;
  className?: string;
  disabled?: boolean;
}) {
  const snapshot = useSession();
  const csrf =
    snapshot.status === "ready" && snapshot.session.signed_in
      ? snapshot.session.csrf_token
      : "";
  return (
    <form
      id={id}
      className={className}
      action="/logout"
      method="post"
      data-navigation
      data-app-logout
    >
      <input type="hidden" name="csrf_token" value={csrf} />
      <Button type="submit" variant="secondary" disabled={disabled}>
        Log out
      </Button>
    </form>
  );
}
