import { useRef, useState } from "react";
import { Link } from "react-router";
import { useAnnouncer } from "../../a11y/Announcer";
import { useServices } from "../../auth/SessionProvider";
import { Button, Field, Input } from "../../components/ui/controls";
import { Notice } from "./notices";
import { Panel, SignedInAs, StepPage, useSetupSession } from "./parts";
import { isDashboardUrl, saveDashboardUrl } from "./spotify-app";
import type { SaveOutcome } from "./spotify-app";

const formatError =
  "Copy the address of your app's page on Spotify's dashboard. It starts with https://developer.spotify.com/dashboard/.";

function Outcome({ outcome }: { outcome: SaveOutcome | null }) {
  switch (outcome?.kind) {
    case "saved":
      return (
        <div
          className="sh-routine-callout sh-routine-callout-success"
          role="status"
        >
          <p>
            <strong>App saved.</strong> Connecting is what checks it.
          </p>
        </div>
      );
    case "rate_limited":
      return (
        <Notice title="Too many saves in a minute.">
          Wait a minute, then save again.
        </Notice>
      );
    case "unavailable":
      return (
        <Notice title="Raccoon couldn't save the app just now.">
          Try again.
        </Notice>
      );
    case "failed":
      return <Notice title="The app wasn't saved.">Try again.</Notice>;
    default:
      return null;
  }
}

export function StepThree() {
  const session = useSetupSession(),
    services = useServices(),
    announce = useAnnouncer(),
    input = useRef<HTMLInputElement>(null),
    [value, setValue] = useState(""),
    [invalid, setInvalid] = useState(false),
    // Mirrors `invalid` for checks that run after the render they were made in.
    showing = useRef(false),
    [saving, setSaving] = useState(false),
    [outcome, setOutcome] = useState<SaveOutcome | null>(null);
  if (!session) return null;
  const mark = (next: boolean) => {
    if (next && !showing.current)
      announce(formatError, crypto.randomUUID(), "assertive");
    showing.current = next;
    setInvalid(next);
  };
  const check = (candidate: string) => {
    const valid = isDashboardUrl(candidate.trim());
    mark(!valid);
    return valid;
  };
  const saved = outcome?.kind === "saved" || session.setup.spotify_app_pending;
  return (
    <StepPage
      step={3}
      eyebrow="Step 3 · Your Spotify app"
      title="Paste your app's URL"
      lead="Open your app on Spotify's dashboard and copy the address from your browser's address bar."
    >
      <section className="sh-surface sh-spotify-setup-panel">
        <form
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            if (saving) return;
            if (!check(value)) {
              input.current?.focus();
              return;
            }
            setSaving(true);
            setOutcome(null);
            void saveDashboardUrl(services.api, value.trim()).then(async (result) => {
              if (result.kind === "saved") await services.session.revalidate();
              if (result.kind === "invalid") mark(true);
              setOutcome(result);
              setSaving(false);
            });
          }}
        >
          <Field
            id="dashboard-url"
            label="App URL"
            help="Copy the page's address, never the client secret. Don't open “View client secret”."
            {...(invalid ? { error: formatError } : {})}
          >
            {(props) => (
              <Input
                {...props}
                ref={input}
                value={value}
                inputMode="url"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                onPaste={() => {
                  // Checked once the pasted text has landed in the field.
                  window.setTimeout(() => {
                    if (input.current) check(input.current.value);
                  });
                }}
                onChange={(event) => setValue(event.currentTarget.value)}
                onBlur={() => check(value)}
              />
            )}
          </Field>
          <Button type="submit" busy={saving}>
            Save app
          </Button>
        </form>
        <SignedInAs />
        <Outcome outcome={outcome} />
      </section>
      <Panel title="If Spotify says “INVALID_CLIENT: Invalid client”">
        <p>
          An app's URL can look right and still be wrong. Then Spotify stops on
          its own page, which reads “INVALID_CLIENT: Invalid client”, and
          doesn't send you back to Raccoon. Use your browser's Back button,
          fix the URL here and save it again.
        </p>
        <p>
          If what you pasted was the client secret, reset the secret in your
          app's settings on Spotify's dashboard, then paste the app's URL.
        </p>
      </Panel>
      <div className="sh-spotify-setup-footer">
        <Link className="sh-button-secondary" to="/setup/2">
          Back
        </Link>
        {saved && (
          <Link className="sh-button" to="/setup/4">
            Continue
          </Link>
        )}
      </div>
    </StepPage>
  );
}
