import { useRef, useState } from "react";
import { Link } from "react-router";
import { useAnnouncer } from "../../a11y/Announcer";
import { useServices } from "../../auth/SessionProvider";
import { Button, Field, Input } from "../../components/ui/controls";
import { AppInUseNotice, Notice } from "./notices";
import { Panel, SignedInAs, StepPage, useSetupSession } from "./parts";
import { isClientId, saveClientId } from "./spotify-app";
import type { SaveOutcome } from "./spotify-app";

const formatError =
  "A client ID is 32 characters: the digits 0 to 9 and the letters a to f.";

function Outcome({ outcome }: { outcome: SaveOutcome | null }) {
  switch (outcome?.kind) {
    case "saved":
      return (
        <div
          className="sh-routine-callout sh-routine-callout-success"
          role="status"
        >
          <p>
            <strong>Client ID saved.</strong> Connecting is what checks it.
          </p>
        </div>
      );
    case "in_use":
      return <AppInUseNotice />;
    case "rate_limited":
      return (
        <Notice title="Too many saves in a minute.">
          Wait a minute, then save again.
        </Notice>
      );
    case "unavailable":
      return (
        <Notice title="Raccoon couldn't save the client ID just now.">
          Try again.
        </Notice>
      );
    case "failed":
      return <Notice title="The client ID wasn't saved.">Try again.</Notice>;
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
    const valid = isClientId(candidate);
    mark(!valid);
    return valid;
  };
  const saved =
    outcome?.kind === "saved" || session.setup.spotify_app === "unchecked";
  return (
    <StepPage
      step={3}
      eyebrow="Step 3 · Your Spotify app"
      title="Paste your app's client ID"
      lead="Your app's Settings page on Spotify's dashboard shows it in full."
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
            void saveClientId(services.api, value).then(async (result) => {
              if (result.kind === "saved") await services.session.revalidate();
              if (result.kind === "invalid") mark(true);
              setOutcome(result);
              setSaving(false);
            });
          }}
        >
          <Field
            id="client-id"
            label="Client ID"
            help="Copy only the client ID, never the client secret. Don't open “View client secret”."
            {...(invalid ? { error: formatError } : {})}
          >
            {(props) => (
              <Input
                {...props}
                ref={input}
                className="sh-spotify-setup-client-id"
                value={value}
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
            Save client ID
          </Button>
        </form>
        <SignedInAs />
        <Outcome outcome={outcome} />
      </section>
      <Panel title="If Spotify says “INVALID_CLIENT: Invalid client”">
        <p>
          A client ID can look right and still be wrong. Then Spotify stops on
          its own page, which reads “INVALID_CLIENT: Invalid client”, and
          doesn't send you back to Raccoon. Use your browser's Back button,
          fix the client ID here and save it again.
        </p>
        <p>
          If what you pasted was the client secret, reset the secret in your
          app's settings on Spotify's dashboard, then paste the client ID.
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
