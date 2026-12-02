import { useState } from "react";
import type { ReactNode } from "react";
import { useAnnouncer } from "../../a11y/Announcer";
import type { SessionUser, WorkspaceSetup } from "../../api/contracts";
import { pausedSchedules } from "../../app/setup-routing";
import { LogoutForm } from "../../auth/LogoutForm";
import { useSession } from "../../auth/SessionProvider";
import { Button } from "../../components/ui/controls";

/** The signed-in session's person and setup state, or null while it is being read again. */
export function useSetupSession(): {
  user: SessionUser;
  setup: WorkspaceSetup;
} | null {
  const snapshot = useSession();
  if (snapshot.status !== "ready" || !snapshot.session.signed_in) return null;
  return { user: snapshot.session.user, setup: snapshot.session.setup };
}

const stepNames = ["Create an app", "Redirect URL", "Client ID", "Connect"];

export function StepPage({
  step,
  eyebrow,
  title,
  lead,
  children,
}: {
  step: 1 | 2 | 3 | 4;
  eyebrow: string;
  title: string;
  lead: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="sh-container sh-spotify-setup-page">
      <div className="sh-routine-progress">
        <ol aria-label="Setup steps">
          {stepNames.map((name, index) => (
            <li
              key={name}
              aria-current={index + 1 === step ? "step" : undefined}
            >
              {name}
            </li>
          ))}
        </ol>
      </div>
      <header className="sh-spotify-setup-intro">
        <p className="sh-eyebrow">{eyebrow}</p>
        <h1 tabIndex={-1}>{title}</h1>
        <p className="sh-spotify-setup-lead">{lead}</p>
      </header>
      <PausedBanner />
      {children}
    </div>
  );
}

/** Shown on every setup page while the workspace has schedules waiting on its app. */
export function PausedBanner() {
  const setup = useSetupSession()?.setup;
  const count = setup ? pausedSchedules(setup) : 0;
  if (count === 0) return null;
  return (
    <div
      className="sh-routine-callout sh-routine-callout-warning sh-spotify-setup-banner"
      role="status"
    >
      <p>
        <strong>
          {count === 1 ? "1 schedule is paused" : `${count} schedules are paused`}
        </strong>
      </p>
      <p>They can't run until your app works again.</p>
    </div>
  );
}

export function Panel({
  id,
  title,
  children,
}: {
  id?: string;
  title: string;
  children: ReactNode;
}) {
  return (
    <section id={id} className="sh-surface sh-spotify-setup-panel">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

export function NewTabLink({
  href,
  children,
}: {
  href: string;
  children: ReactNode;
}) {
  return (
    <a
      className="sh-button-secondary"
      href={href}
      target="_blank"
      rel="noopener noreferrer"
    >
      {children} (opens in a new tab)
    </a>
  );
}

/** Copies a value; when the browser refuses, says to copy it by hand. */
export function CopyButton({ value, label }: { value: string; label: string }) {
  const announce = useAnnouncer(),
    [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <div className="sh-spotify-setup-copy">
      <Button
        variant="secondary"
        aria-label={label}
        onClick={() => {
          // A browser without the Clipboard API throws here; that is a refusal too.
          Promise.resolve()
            .then(() => navigator.clipboard.writeText(value))
            .then(
            () => {
              setState("copied");
              announce("Copied", crypto.randomUUID());
            },
            () => setState("failed"),
          );
        }}
      >
        Copy
      </Button>
      {state === "copied" && <p aria-hidden="true">Copied</p>}
      {state === "failed" && (
        <p role="alert">Copying didn't work. Select the text and copy it yourself.</p>
      )}
    </div>
  );
}

/** Whose workspace a save or a connect affects, beside the action. */
export function SignedInAs() {
  const name = useSetupSession()?.user.display_name;
  return (
    <div className="sh-spotify-setup-identity">
      <p>{name ? `Signed in as ${name}.` : "Signed in with Google."} Not you?</p>
      <LogoutForm />
    </div>
  );
}
