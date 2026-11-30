import { Link } from "react-router";
import { CopyButton, NewTabLink, Panel, StepPage } from "./parts";

const dashboard = "https://developer.spotify.com/dashboard";
const suggestedName = "Raccoon";

export function StepOne() {
  return (
    <StepPage
      step={1}
      eyebrow="Step 1 · Your Spotify app"
      title="Create a Spotify app"
      lead="Raccoon works through your own Spotify developer app. It's free and stays private to you."
    >
      <div className="sh-routine-callout sh-routine-callout-warning">
        <p>
          <strong>You need Spotify Premium.</strong> Spotify only lets Premium
          accounts own a developer app, and allows one app per person. If you
          have one you no longer use, delete it in the dashboard first.
        </p>
      </div>
      <Panel title="Create a new app">
        <ol className="sh-spotify-setup-steps">
          <li>
            Open Spotify's dashboard, sign in with your Spotify account and
            choose <strong>Create app</strong>.
          </li>
          <li>
            Name it <strong>{suggestedName}</strong> and give it any
            description. Spotify shows this name each time you connect, and
            lists it on your Spotify account's Apps page.
            <div className="sh-spotify-setup-value-row">
              <p className="sh-spotify-setup-value">{suggestedName}</p>
              <CopyButton value={suggestedName} label="Copy the app name" />
            </div>
          </li>
          <li>
            Under <strong>Which API/SDKs</strong>, tick{" "}
            <strong>Web API</strong>.
          </li>
          <li>
            Agree to Spotify's terms and <strong>Save</strong>.
          </li>
        </ol>
        <NewTabLink href={dashboard}>Open Spotify's dashboard</NewTabLink>
      </Panel>
      <Panel title="Already have a Spotify app?">
        <p>
          If your one app serves something else, Raccoon can use it too. Add
          Raccoon's redirect URL and your account to it in step 2, then paste
          its client ID in step 3. An app takes several redirect URLs, so
          nothing has to be deleted.
        </p>
        <Link className="sh-button-secondary" to="/setup/2">
          I already have a Spotify app
        </Link>
      </Panel>
      <div className="sh-spotify-setup-footer">
        <Link className="sh-button" to="/setup/2">
          Continue
        </Link>
      </div>
    </StepPage>
  );
}
