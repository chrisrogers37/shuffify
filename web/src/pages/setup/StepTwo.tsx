import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Button } from "../../components/ui/controls";
import {
  CopyButton,
  NewTabLink,
  Panel,
  StepPage,
  useSetupSession,
} from "./parts";

const accountOverview = "https://www.spotify.com/account/overview/";

export function StepTwo() {
  const session = useSetupSession(),
    navigate = useNavigate(),
    [done, setDone] = useState(false);
  if (!session) return null;
  const url = session.setup.redirect_url;
  return (
    <StepPage
      step={2}
      eyebrow="Step 2 · Your Spotify app"
      title="Tell Spotify where to send you back"
      lead="Spotify only signs people in to addresses you've approved. Add Raccoon's to your app."
    >
      <Panel title="Add the redirect URL">
        <p>
          In your app on Spotify's dashboard, choose <strong>Settings</strong>,
          then <strong>Edit</strong>, and paste this under{" "}
          <strong>Redirect URIs</strong>. Then save.
        </p>
        {url === null ? (
          <p>Raccoon's redirect URL isn't set up yet.</p>
        ) : (
          <>
            <p className="sh-spotify-setup-value" id="redirect-url">
              {url}
            </p>
            <CopyButton value={url} label="Copy the redirect URL" />
          </>
        )}
        <p>
          If it's missing or not exactly this, Spotify stops on its own page,
          which reads “INVALID_CLIENT: Invalid redirect URI”, and never sends
          you back to Raccoon. Come back here and check it was saved exactly.
        </p>
      </Panel>
      <Panel id="allow-list" title="Allow your Spotify account">
        <p>
          Under <strong>User Management</strong>, add the name and email of the
          Spotify account you'll connect. Your account overview on Spotify
          shows its email.
        </p>
        <NewTabLink href={accountOverview}>Open your account overview</NewTabLink>
        <p>
          An app allows five accounts. Add the one you'll connect in step 4:
          your workspace stays with the first account it connects.
        </p>
      </Panel>
      <label className="sh-check sh-spotify-setup-confirm">
        <input
          type="checkbox"
          checked={done}
          onChange={(event) => setDone(event.currentTarget.checked)}
        />
        <span>I've done both</span>
      </label>
      <div className="sh-spotify-setup-footer">
        <Link className="sh-button-secondary" to="/setup/1">
          Back
        </Link>
        <Button disabled={!done} onClick={() => void navigate("/setup/3")}>
          Continue
        </Button>
      </div>
    </StepPage>
  );
}
